"""Local API behind the Clipdeck UI.

Runs pipeline.py stages (download -> clip -> post) as background jobs, one lane = one Postiz channel.
Binds to 127.0.0.1 only. Nothing here talks to the internet except through pipeline.py (yt-dlp, Postiz).

Start:  python -m uvicorn app:app --app-dir server --host 127.0.0.1 --port 8800
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import pipeline as pl  # noqa: E402  (loads pipeline/.env; heavy libs are imported lazily inside its stages)

PIPELINE = ROOT / "pipeline" / "pipeline.py"
DATA = ROOT / "data"
LOGS = DATA / "logs"
UI_DIR = ROOT / "ui" / "app"
PORT = 8800
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}", "localhost", "127.0.0.1"}
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{4,40}$")
CLIP_FILE = re.compile(r"^clip_\d{2}(_vertical)?\.mp4$")

DATA.mkdir(exist_ok=True)
LOGS.mkdir(exist_ok=True)
lock = threading.RLock()
gpu = threading.Lock()  # transcription is GPU/VRAM heavy (4 GB card): one clip stage at a time

STAGES = ["src", "dl", "clip", "post", "ch"]


# --------------------------------------------------------------------------- persistence
def _load(name: str, default):
    p = DATA / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(name: str, obj) -> None:
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA / name)


lanes: list[dict] = _load("lanes.json", [])
jobs: list[dict] = _load("jobs.json", [])
procs: dict[str, subprocess.Popen] = {}
for j in jobs:  # a restart killed whatever was running
    if j["status"] in ("queued", "running"):
        j["status"], j["error"] = "error", "Server restarted while this job was running"
        for s in j["stages"].values():
            if s["state"] in ("working", "queued"):
                s["state"] = "error"
_save("jobs.json", jobs)


def save_jobs() -> None:
    with lock:
        del jobs[:-200]  # keep history bounded
        _save("jobs.json", jobs)


# --------------------------------------------------------------------------- models
class LaneIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    channel_id: str = Field(default="", max_length=80)  # "" = clips only: download and cut, no posting
    max_clips: int = Field(3, ge=1, le=10)
    min_seconds: int = Field(15, ge=5, le=120)
    max_seconds: int = Field(60, ge=10, le=180)
    vertical: bool = False
    mode: Literal["draft", "schedule", "now"] = "draft"
    visibility: Literal["private", "unlisted", "public"] = "private"
    interval_hours: float = Field(24, ge=0.5, le=168)
    caption: str = Field("{snippet}", max_length=500)
    whisper_model: Literal["tiny", "base", "small", "medium"] = "small"


class RunIn(BaseModel):
    url: str = Field(max_length=500)
    confirm_live: bool = False


# --------------------------------------------------------------------------- postiz
_ch_cache: dict = {"t": 0.0, "data": [], "error": None}


def channels(force: bool = False) -> tuple[list[dict], str | None]:
    with lock:
        if not force and time.time() - _ch_cache["t"] < 8:
            return _ch_cache["data"], _ch_cache["error"]
    key = pl.env("POSTIZ_API_KEY")
    try:
        if not key:
            raise RuntimeError("POSTIZ_API_KEY is not set in pipeline/.env")
        raw = pl.Postiz(pl.env("POSTIZ_URL", "http://localhost:4007/api"), key).integrations()
        data = [
            {"id": c["id"], "identifier": c["identifier"], "name": c.get("name") or c["identifier"],
             "picture": c.get("picture"), "disabled": bool(c.get("disabled"))}
            for c in raw
        ]
        err = None
    except BaseException as e:  # Postiz.SystemExit on HTTP errors, connection errors when Docker is down
        msg = str(e) or e.__class__.__name__
        if "Max retries" in msg or "HTTPConnection" in msg or "10061" in msg:
            msg = "It is not answering yet. It may still be starting."
        data, err = [], scrub(msg[:300])
    with lock:
        _ch_cache.update(t=time.time(), data=data, error=err)
    return data, err


# --------------------------------------------------------------------------- jobs
def new_job(lane: dict, url: str) -> dict:
    return {
        "id": uuid.uuid4().hex[:10], "lane_id": lane["id"], "url": url, "status": "queued",
        "stages": {s: {"state": "pending", "msg": ""} for s in STAGES},
        "video_id": None, "clips": [], "error": None, "created": time.time(), "finished": None,
    }


_SCRUB = [
    (re.compile(r"yt[-_]?dlp", re.I), "downloader"),
    (re.compile(r"clips\s?ai", re.I), "clip engine"),
    (re.compile(r"postiz", re.I), "publisher"),
    (re.compile(r"whisper\s?x|whisper", re.I), "transcriber"),
    (re.compile(r"pyannote", re.I), "speaker model"),
]


_NOISE = re.compile(r"Warning|warnings\.warn|^\s|^\[nltk_data\]|To support symlinks|Model was trained with|"
                    r"Detected language|No language specified|It can be re-enabled|See https://|"
                    r"Lightning automatically upgraded|Bad things might happen|import pynvml|>>> ")
# Windows exit codes for crashes that print nothing, so the lane can say what happened.
_CRASH = {3221225477: "it crashed (memory access error)", 3221225725: "it crashed (stack overflow)",
          3221226505: "it crashed (internal error)", 3221225495: "the PC ran out of memory"}


def scrub(text: str | None) -> str | None:
    """Neutral wording for anything shown in the UI, so upstream tool names never reach the screen."""
    if not text:
        return text
    for rx, repl in _SCRUB:
        text = rx.sub(repl, text)
    return text


def set_stage(job: dict, key: str, state: str, msg: str | None = None) -> None:
    with lock:
        job["stages"][key]["state"] = state
        if msg is not None:
            job["stages"][key]["msg"] = scrub(msg)


def run_stage(job: dict, key: str, args: list[str], extra_env: dict | None = None) -> list[str]:
    """Run one pipeline.py subcommand; stream its '[pipeline] ...' lines into the stage message."""
    import os

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", **(extra_env or {})}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        [sys.executable, str(PIPELINE), *args], cwd=str(ROOT), env=env, text=True, encoding="utf-8",
        errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags,
    )
    procs[job["id"]] = proc
    out: list[str] = []
    with open(LOGS / f"{job['id']}.log", "a", encoding="utf-8") as lg:
        lg.write(f"\n$ pipeline.py {args[0]} ...\n")
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.rstrip()
            lg.write(line + "\n")
            lg.flush()
            if line:
                out.append(line)
            if line.startswith("[pipeline]"):
                set_stage(job, key, "working", line[10:].strip()[:70])
    rc = proc.wait()
    procs.pop(job["id"], None)
    if job["status"] == "cancelled":
        raise RuntimeError("cancelled")
    if rc != 0:
        # Skip library warnings and indented traceback lines so the real reason (usually the last line) is shown.
        tail = [l for l in out if not l.startswith("[pipeline]") and not _NOISE.search(l)]
        last_step = next((l for l in reversed(out) if l.startswith("[pipeline]")), "")
        if tail and out and out[-1] in tail[-2:]:
            raise RuntimeError(" | ".join(tail[-2:])[:400])
        # The process died without printing an error (a native crash or being killed).
        why = _CRASH.get(rc & 0xFFFFFFFF, f"it stopped unexpectedly (exit code {rc})")
        step = last_step[10:].strip(" .") if last_step else args[0]
        raise RuntimeError(f"While {step}, {why}. Click Run again; if it repeats, open Log.")
    return out


def execute(job: dict, lane: dict) -> None:
    key = "src"
    try:
        with lock:
            job["status"] = "running"
        set_stage(job, "src", "done", "Link received")

        key = "dl"
        set_stage(job, "dl", "working", "Starting")
        out = run_stage(job, "dl", ["download", job["url"]])
        vid = out[-1].strip()
        if not VIDEO_ID.match(vid):
            raise RuntimeError(f"could not read video id from download output: {vid[:80]}")
        job["video_id"] = vid
        set_stage(job, "dl", "done", "video ready")

        key = "clip"
        set_stage(job, "clip", "queued", "Waiting for GPU")
        with gpu:
            if job["status"] == "cancelled":
                raise RuntimeError("cancelled")
            set_stage(job, "clip", "working", "Starting")
            args = ["clip", vid, "--max-clips", str(lane["max_clips"]), "--min-seconds", str(lane["min_seconds"]),
                    "--max-seconds", str(lane["max_seconds"]), "--whisper-model", lane["whisper_model"]]
            if lane["vertical"]:
                args.append("--vertical")
            run_stage(job, "clip", args)
        manifest = json.loads((ROOT / "clips" / vid / "manifest.json").read_text(encoding="utf-8"))
        job["clips"] = [{"file": m["file"], "start": m["start"], "end": m["end"], "text": m["text"][:200]} for m in manifest]
        set_stage(job, "clip", "done", f"{len(manifest)} clips cut")

        if not lane["channel_id"]:  # clips-only lane: stop after cutting
            set_stage(job, "post", "done", "Skipped (clips only)")
            set_stage(job, "ch", "done", f"Saved in clips\\{vid}")
            with lock:
                job["status"] = "done"
            return

        key = "post"
        set_stage(job, "post", "working", "Starting")
        run_stage(
            job, "post",
            ["post", vid, "--channels", lane["channel_id"], "--mode", lane["mode"],
             "--interval-hours", str(lane["interval_hours"]), "--caption", lane["caption"]],
            {"POSTIZ_YT_VISIBILITY": lane["visibility"]},
        )
        label = {"draft": "queued as drafts", "schedule": "queued", "now": "published"}[lane["mode"]]
        set_stage(job, "post", "done", f"{len(manifest)} {label}")
        set_stage(job, "ch", "done", {"draft": "Draft saved", "schedule": "Scheduled", "now": "Posted"}[lane["mode"]])
        with lock:
            job["status"] = "done"
    except BaseException as e:  # noqa: BLE001 - surface everything to the UI instead of dying silently
        with lock:
            if job["status"] != "cancelled":
                job["status"], job["error"] = "error", scrub((str(e) or e.__class__.__name__)[:400])
            set_stage(job, key, "error" if job["status"] == "error" else "pending")
    finally:
        with lock:
            job["finished"] = time.time()
        save_jobs()


# --------------------------------------------------------------------------- app
app = FastAPI(title="Clipdeck API", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    # Local-only service: refuse DNS-rebinding (foreign Host) and cross-site writes (non-JSON POSTs skip CORS preflight).
    if request.headers.get("host", "") not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "bad host"}, status_code=403)
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and "application/json" not in request.headers.get("content-type", ""):
        return JSONResponse({"detail": "content-type must be application/json"}, status_code=415)
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def find_lane(lane_id: str) -> dict:
    for ln in lanes:
        if ln["id"] == lane_id:
            return ln
    raise HTTPException(404, "lane not found")


def lane_view(ln: dict, chans: dict[str, dict]) -> dict:
    ch = chans.get(ln["channel_id"])
    mine = [j for j in jobs if j["lane_id"] == ln["id"]]
    return {**ln, "channel": ch, "job": mine[-1] if mine else None,
            "queue": pl.queue_summary(ln["channel_id"]) if ln["channel_id"] else None,
            "totals": {"jobs": len(mine), "clips": sum(len(j["clips"]) for j in mine if j["status"] == "done")}}


@app.get("/api/state")
def state():
    chs, err = channels()
    cmap = {c["id"]: c for c in chs}
    with lock:
        return {"lanes": [lane_view(l, cmap) for l in lanes], "channels": chs, "publisher_error": err,
                "running": sum(1 for j in jobs if j["status"] in ("queued", "running"))}


def check_lane(body: LaneIn) -> None:
    if body.channel_id:
        chs, _ = channels(force=True)
        if body.channel_id not in {c["id"] for c in chs}:
            raise HTTPException(400, "unknown channel")
    if body.min_seconds >= body.max_seconds:
        raise HTTPException(400, "min seconds must be below max seconds")


@app.post("/api/lanes")
def add_lane(body: LaneIn):
    check_lane(body)
    with lock:
        ln = {"id": uuid.uuid4().hex[:8], **body.model_dump()}
        lanes.append(ln)
        _save("lanes.json", lanes)
    return ln


@app.put("/api/lanes/{lane_id}")
def edit_lane(lane_id: str, body: LaneIn):
    check_lane(body)
    with lock:
        ln = find_lane(lane_id)
        ln.update(body.model_dump())
        _save("lanes.json", lanes)
    return ln


@app.delete("/api/lanes/{lane_id}")
def delete_lane(lane_id: str):
    with lock:
        ln = find_lane(lane_id)
        if any(j["lane_id"] == lane_id and j["status"] in ("queued", "running") for j in jobs):
            raise HTTPException(409, "lane is running")
        lanes.remove(ln)
        _save("lanes.json", lanes)
    return {"ok": True}


@app.post("/api/lanes/{lane_id}/run")
def run_lane(lane_id: str, body: RunIn):
    ln = find_lane(lane_id)
    u = urlparse(body.url.strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise HTTPException(400, "enter a full http(s) video link")
    if ln["channel_id"] and ln["mode"] == "now" and not body.confirm_live:
        raise HTTPException(400, "this lane posts live; confirm_live is required")
    with lock:
        if any(j["lane_id"] == lane_id and j["status"] in ("queued", "running") for j in jobs):
            raise HTTPException(409, "lane is already running")
        job = new_job(ln, body.url.strip())
        jobs.append(job)
        save_jobs()
    threading.Thread(target=execute, args=(job, dict(ln)), daemon=True).start()
    return {"job_id": job["id"]}


@app.post("/api/lanes/{lane_id}/retry")
def retry_lane(lane_id: str):
    ln = find_lane(lane_id)
    if not ln["channel_id"]:
        raise HTTPException(400, "this lane does not post")
    return {"requeued": pl.retry_failed(ln["channel_id"])}


@app.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str):
    with lock:
        job = next((j for j in jobs if j["id"] == job_id), None)
        if not job:
            raise HTTPException(404, "job not found")
        if job["status"] not in ("queued", "running"):
            return {"ok": True}
        job["status"] = "cancelled"
        job["error"] = "Cancelled"
    p = procs.get(job_id)
    if p:
        p.terminate()
    return {"ok": True}


@app.get("/api/jobs/{job_id}/log")
def job_log(job_id: str):
    if not re.fullmatch(r"[0-9a-f]{10}", job_id):
        raise HTTPException(400, "bad id")
    p = LOGS / f"{job_id}.log"
    return {"log": scrub(p.read_text(encoding="utf-8", errors="replace")[-6000:]) if p.exists() else ""}


@app.get("/api/clips/{video_id}/{name}")
def clip_file(video_id: str, name: str):
    if not VIDEO_ID.match(video_id) or not CLIP_FILE.match(name):
        raise HTTPException(400, "bad path")
    p = ROOT / "clips" / video_id / name
    if not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, media_type="video/mp4")



# --------------------------------------------------------------------------- queue sender
# Every minute: post queued Shorts whose time has come (pipeline.send_due spaces catch-up posts
# 30 minutes apart). After a laptop sleeps or restarts this picks up where it left off. If the
# publisher stays unreachable, start Docker Desktop / the publisher containers again.
_LAD = Path(os.environ.get("LOCALAPPDATA", ""))
DOCKER = _LAD / "Programs" / "DockerDesktop" / "resources" / "bin" / "docker.exe"
DOCKER_APP = _LAD / "Programs" / "DockerDesktop" / "Docker Desktop.exe"
sender: dict = {"last": None, "offline_since": None, "kicked": 0.0}
SENDER_LOG = LOGS / "sender.log"


def _slog(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(f"[queue] {msg}", flush=True)
    try:
        with SENDER_LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        if SENDER_LOG.stat().st_size > 512_000:
            SENDER_LOG.write_text(SENDER_LOG.read_text(encoding="utf-8", errors="replace")[-200_000:], encoding="utf-8")
    except OSError:
        pass


def _docker(*args: str, timeout: int = 60) -> bool:
    exe = str(DOCKER) if DOCKER.exists() else "docker"
    try:
        r = subprocess.run([exe, *args], capture_output=True, timeout=timeout, cwd=str(ROOT / "postiz"),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _revive_publisher() -> None:
    if time.time() - sender["kicked"] < 600:
        return
    sender["kicked"] = time.time()
    if not _docker("info", timeout=30):
        if DOCKER_APP.exists():
            _slog("Docker is not running; starting Docker Desktop")
            subprocess.Popen([str(DOCKER_APP)])
    else:
        _slog("publisher not answering; starting its containers")
        _docker("compose", "up", "-d", timeout=300)


def sender_loop() -> None:
    time.sleep(10)
    while True:
        try:
            res = pl.send_due()
        except BaseException as e:  # noqa: BLE001 - never let the loop die
            res = "error"
            _slog(f"send failed: {str(e)[:300]}")
        if res in ("sent", "offline") or res != sender["last"]:
            _slog(f"check: {res}")
        sender["last"] = res
        if res == "offline":
            sender["offline_since"] = sender["offline_since"] or time.time()
            if time.time() - sender["offline_since"] > 120:
                _revive_publisher()
        else:
            sender["offline_since"] = None
        time.sleep(60)


threading.Thread(target=sender_loop, name="queue-sender", daemon=True).start()

app.mount("/", StaticFiles(directory=str(UI_DIR), html=True), name="ui")
