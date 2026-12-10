#!/usr/bin/env python
"""yt-dlp -> ClipsAI -> Postiz

Stage 1  download : yt-dlp fetches a video            -> downloads/<id>/video.mp4 (+ info.json)
Stage 2  clip     : ClipsAI transcribes + finds clips -> clips/<id>/clip_NN.mp4   (+ manifest.json)
Stage 3  post     : clips are uploaded to Postiz and created as posts (draft by default)

Each stage reads what the previous one wrote, so they can be run on their own:

    python pipeline.py run  <url> [options]      # all three
    python pipeline.py download <url>
    python pipeline.py clip  <video_id> [--vertical] [--max-clips N]
    python pipeline.py post  <video_id> [--mode draft|schedule|now]
    python pipeline.py channels                  # list Postiz channels + their ids
    python pipeline.py queue                     # Shorts waiting to be posted
    python pipeline.py send-due                  # post the ones whose time has come

Configuration comes from pipeline/.env (see .env.example) or the process environment.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS = ROOT / "downloads"
CLIPS = ROOT / "clips"


# --------------------------------------------------------------------------- config
def load_env(path: Path) -> None:
    """Tiny .env loader (no extra dependency). Real environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), val)


load_env(Path(__file__).resolve().parent / ".env")


def env(name: str, default: str | None = None) -> str | None:
    val = os.environ.get(name, default)
    return val if val not in ("", None) else default


def log(msg: str) -> None:
    print(f"[pipeline] {msg}", flush=True)


def _use_safe_text_embedder() -> None:
    """Make the clip finder's sentence model fit small graphics cards.

    The stock embedder loads a 1.4 GB model straight onto the GPU and crashes with
    "CUDA out of memory" on 4 GB laptop cards. This one uses half precision on the GPU
    (about 0.7 GB) and falls back to the processor if the GPU is still too full.
    """
    import gc

    import clipsai.clip.clipfinder as clipfinder
    import torch
    from sentence_transformers import SentenceTransformer

    class SafeTextEmbedder:
        name = "all-roberta-large-v1"

        def embed_sentences(self, sentences: list) -> "torch.Tensor":
            if torch.cuda.is_available():
                model = None
                try:
                    model = SentenceTransformer(self.name, device="cpu").half().to("cuda")
                    return torch.tensor(model.encode(sentences, batch_size=8)).float()
                except torch.cuda.OutOfMemoryError:
                    log("graphics card memory is full, finding clips on the processor (slower) ...")
                finally:
                    del model
                    gc.collect()
                    torch.cuda.empty_cache()
            model = SentenceTransformer(self.name, device="cpu")
            return torch.tensor(model.encode(sentences, batch_size=16))

    clipfinder.TextEmbedder = SafeTextEmbedder


def blur_vertical(src: Path, dst: Path) -> None:
    """Make a 1080x1920 vertical video: the full frame in the middle, a blurred zoomed copy behind it."""
    import subprocess

    vf = (
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "boxblur=luma_radius=40:luma_power=2,eq=brightness=-0.08[bg];"
        "[0:v]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]"
    )
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-filter_complex", vf, "-map", "[v]",
           "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy",
           "-movflags", "+faststart", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"making the vertical version failed: {r.stderr.strip()[-300:]}")


# --------------------------------------------------------------------------- stage 1: yt-dlp
def stage_download(url: str, cookies_from_browser: str | None = None) -> str:
    import yt_dlp

    DOWNLOADS.mkdir(exist_ok=True)
    opts = {
        # Prefer plain H.264 over normal https (fast, cuts cleanly); the huge "Premium"
        # HLS streams are often slow to download, so they are only a last resort.
        "format": ("bv*[height<=1080][vcodec^=avc1][protocol^=http]+ba[ext=m4a]"
                   "/bv*[height<=1080][protocol^=http]+ba/bv*[height<=1080]+ba/b[height<=1080]/b"),
        "merge_output_format": "mp4",
        "outtmpl": str(DOWNLOADS / "%(id)s" / "video.%(ext)s"),
        "noplaylist": True,
        "writeinfojson": True,
        "restrictfilenames": True,
        # YouTube needs a JS runtime for signature/n-challenges; yt-dlp defaults to deno only.
        "js_runtimes": {"deno": {}, "node": {}},
        # Slow or flaky connections: wait longer, retry hard, and never skip a piece
        # (a skipped piece means a video with holes in it).
        "socket_timeout": 60,
        "retries": 15,
        "fragment_retries": 30,
        "skip_unavailable_fragments": False,
        "concurrent_fragment_downloads": 4,
        "noprogress": True,  # progress bars flood non-interactive logs
        "no_warnings": False,
    }
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    vid = info["id"]
    video = DOWNLOADS / vid / "video.mp4"
    if not video.exists():
        raise SystemExit(f"download finished but {video} is missing")
    log(f"downloaded '{info.get('title')}' -> {video}")
    return vid


# --------------------------------------------------------------------------- stage 2: ClipsAI
def _ensure_magic() -> None:
    """ClipsAI imports python-magic only to sniff a file's MIME type, and libmagic does not exist on
    Windows. Instead of installing a third-party DLL bundle (python-magic-bin), fall back to a stdlib shim."""
    try:
        import magic  # noqa: F401

        magic.Magic(mime=True)
        return
    except Exception:
        pass
    import mimetypes
    import types

    class _Magic:
        def __init__(self, mime: bool = False, **_kw):
            pass

        def from_file(self, path: str) -> str:
            return mimetypes.guess_type(path)[0] or "application/octet-stream"

    shim = types.ModuleType("magic")
    shim.Magic = _Magic
    sys.modules["magic"] = shim


def stage_clip(
    video_id: str,
    max_clips: int = 3,
    min_seconds: float = 15.0,
    max_seconds: float = 90.0,
    vertical: bool = False,
    whisper_model: str = "small",
) -> list[dict]:
    _ensure_magic()
    from clipsai import AudioVideoFile, ClipFinder, MediaEditor, Transcriber, VideoFile, resize

    src = (DOWNLOADS / video_id / "video.mp4").resolve()
    if not src.exists():
        raise SystemExit(f"{src} not found - run the download stage first")
    out_dir = CLIPS / video_id
    out_dir.mkdir(parents=True, exist_ok=True)

    info = {}
    info_path = DOWNLOADS / video_id / "video.info.json"
    if info_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8"))
    source_title = info.get("title", video_id)

    # The transcript is saved next to the video, so a retry (or a new clip length range)
    # skips the slow transcription step.
    from clipsai.filesys.json_file import JSONFile
    from clipsai.transcribe.transcription import Transcription

    cache = (DOWNLOADS / video_id / f"transcript.{whisper_model}.json").resolve()
    transcription = None
    if cache.exists():
        try:
            transcription = Transcription(JSONFile(str(cache)))
            log("using saved transcript ...")
        except Exception:
            transcription = None
    if transcription is None:
        log(f"transcribing with whisperx ({whisper_model}) ...")
        transcriber = Transcriber(model_size=whisper_model)
        transcription = transcriber.transcribe(audio_file_path=str(src))
        try:
            transcription.store_as_json_file(str(cache))
        except Exception as e:  # caching is a bonus; never fail the run over it
            log(f"could not save transcript ({e})")
        # Free the speech model before the clip finder loads its own big model;
        # holding both at once can crash PCs with little memory.
        del transcriber
        import gc

        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    log("finding clips ...")
    _use_safe_text_embedder()
    found = ClipFinder().find_clips(transcription=transcription)
    # ClipFinder returns every topic segment; keep the ones that fit a short-form window,
    # longest-first within the window, then restore chronological order.
    usable = [c for c in found if min_seconds <= (c.end_time - c.start_time) <= max_seconds]
    usable.sort(key=lambda c: c.end_time - c.start_time, reverse=True)
    picked = []  # longest first, skipping any that overlap one already picked
    for c in usable:
        if len(picked) >= max_clips:
            break
        if all(c.end_time <= p.start_time or c.start_time >= p.end_time for p in picked):
            picked.append(c)
    chosen = sorted(picked, key=lambda c: c.start_time)
    if not chosen:
        raise SystemExit(
            f"ClipsAI found {len(found)} speech segment(s) but none between {min_seconds:g}s and {max_seconds:g}s. "
            "Use a video with more talking, or widen the clip length range "
            "(lane Settings, or --min-seconds/--max-seconds)"
        )

    # Vertical (YouTube Shorts / Reels / TikTok): with HF_TOKEN, an AI crop that follows the
    # speaker; without it, the whole frame centred on a blurred copy of itself (no token needed).
    token = env("HF_TOKEN")

    editor = MediaEditor()
    full = AudioVideoFile(str(src))
    manifest: list[dict] = []
    for i, clip in enumerate(chosen, 1):
        path = out_dir / f"clip_{i:02d}.mp4"
        log(f"clip {i}/{len(chosen)}: {clip.start_time:.1f}s-{clip.end_time:.1f}s")
        # Re-encode (not stream-copy) so cuts are frame accurate instead of keyframe-snapped.
        trimmed = editor.trim(
            media_file=full,
            start_time=clip.start_time,
            end_time=clip.end_time,
            trimmed_media_file_path=str(path),
            video_codec="libx264",
            audio_codec="aac",
        )
        final = path
        if vertical:
            vpath = out_dir / f"clip_{i:02d}_vertical.mp4"
            done = False
            if token:
                try:
                    crops = resize(video_file_path=str(path), pyannote_auth_token=token, aspect_ratio=(9, 16))
                    editor.resize_video(
                        original_video_file=VideoFile(str(path)),
                        resized_video_file_path=str(vpath),
                        width=crops.crop_width,
                        height=crops.crop_height,
                        segments=crops.to_dict()["segments"],
                    )
                    done = True
                except Exception as e:  # fall back rather than lose the clip
                    log(f"speaker-following crop failed ({str(e)[:120]}), using the blurred layout ...")
            if not done:
                blur_vertical(path, vpath)
            final = vpath
        text = (transcription.text or "")[clip.start_char : clip.end_char].strip()
        manifest.append(
            {
                "file": final.name,
                "start": round(clip.start_time, 2),
                "end": round(clip.end_time, 2),
                "text": text,
                "source_title": source_title,
                "source_url": info.get("webpage_url", ""),
            }
        )
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"wrote {len(manifest)} clips + manifest -> {out_dir}")
    return manifest


# --------------------------------------------------------------------------- stage 3: Postiz
class Postiz:
    """Minimal client for Postiz's public API (https://docs.postiz.com/public-api)."""

    def __init__(self, base_url: str, api_key: str):
        import requests

        self.s = requests.Session()
        self.s.headers["Authorization"] = api_key  # raw key, no "Bearer"
        self.base = base_url.rstrip("/") + "/public/v1"

    def _check(self, r):
        if not r.ok:
            raise SystemExit(f"Postiz {r.request.method} {r.url} -> {r.status_code}: {r.text[:500]}")
        return r.json()

    def integrations(self) -> list[dict]:
        return self._check(self.s.get(f"{self.base}/integrations", timeout=30))

    def upload(self, path: Path) -> dict:
        with path.open("rb") as fh:
            return self._check(
                self.s.post(f"{self.base}/upload", files={"file": (path.name, fh, "video/mp4")}, timeout=600)
            )

    def create_post(self, body: dict) -> dict:
        return self._check(self.s.post(f"{self.base}/posts", json=body, timeout=60))

    def posts_between(self, start: dt.datetime, end: dt.datetime) -> list[dict]:
        params = {"startDate": start.isoformat(), "endDate": end.isoformat()}
        return self._check(self.s.get(f"{self.base}/posts", params=params, timeout=30)).get("posts", [])

    def last_queued(self, channel_ids: list[str]) -> dt.datetime | None:
        """Latest publish time of posts still waiting to go out on these channels."""
        now = dt.datetime.now(dt.timezone.utc)
        try:
            posts = self.posts_between(now - dt.timedelta(days=2), now + dt.timedelta(days=730))
        except (SystemExit, Exception):
            return None
        times = [
            dt.datetime.fromisoformat(p["publishDate"].replace("Z", "+00:00"))
            for p in posts
            if p.get("state") == "QUEUE" and (p.get("integration") or {}).get("id") in channel_ids
        ]
        return max(times) if times else None


def ai_title(item: dict) -> str | None:
    """A catchy Shorts title written by Google's Gemini from the clip's transcript.

    Needs GEMINI_API_KEY in pipeline/.env (free at aistudio.google.com/apikey). Returns
    None when there is no key or the call fails, so the caller falls back to clip_title.
    """
    key = env("GEMINI_API_KEY")
    if not key:
        return None
    import requests

    model = env("GEMINI_MODEL") or "gemini-flash-lite-latest"
    prompt = (
        "Write ONE title for a YouTube Short made from this clip.\n"
        "Rules: under 70 characters; catchy and curiosity-driven but true to the clip; "
        "plain words a viewer understands without context; at most one emoji; "
        "no hashtags, no quotation marks, no 'clip' or 'part' numbering. "
        "Reply with the title only.\n\n"
        f"Original video: {item.get('source_title', '')}\n"
        f"What is said in the clip: {(item.get('text') or '')[:2500]}"
    )
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.9, "maxOutputTokens": 400},
            },
            timeout=30,
        )
        if not r.ok:
            log(f"AI title skipped (Google said {r.status_code}: {r.text[:120]})")
            return None
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        log(f"AI title skipped ({str(e)[:120]})")
        return None
    title = text.strip().splitlines()[0].strip().strip('"\'â€œâ€â€˜â€™*').replace("<", "").replace(">", "")
    title = re.sub(r"\s*#\S+", "", title).strip()
    if not 3 <= len(title) <= 100:
        return None
    log(f"AI title: {title}")
    return title


_FILLER = re.compile(
    r"^(?:(?:so|um+|uh+|and|but|like|okay|ok|yeah|yes|well|oh|alright|right|now|you know|i mean)\b[\s,.!?-]*)+",
    re.IGNORECASE,
)


def clip_title(item: dict, index: int) -> str:
    """A title made from what is said in the clip: its catchiest early sentence.

    Prefers a short question or exclamation from the first few sentences, otherwise
    the first sentence with some substance. Falls back to the source title.
    """
    text = re.sub(r"\s+", " ", item.get("text") or "").strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    cleaned = []
    for s in sentences[:6]:
        s = _FILLER.sub("", s).strip(" ,-")
        if len(s.split()) >= 4:
            cleaned.append(s)
    hook = next((s for s in cleaned[:3] if s[-1] in "?!" and len(s.split()) <= 14), None)
    hook = hook or (cleaned[0] if cleaned else "")
    if not hook:
        return f"{item.get('source_title', 'Clip')} (clip {index + 1})"[:100]
    hook = hook.replace("<", "").replace(">", "")  # YouTube rejects angle brackets in titles
    if len(hook) > 90:
        hook = hook[:90].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."
    elif hook.endswith("."):
        hook = hook[:-1]  # titles read better without a full stop
    return hook[0].upper() + hook[1:]


def default_settings(identifier: str, title: str) -> dict:
    """Per-channel settings Postiz validates. Override/extend via POSTIZ_SETTINGS_FILE."""
    settings: dict = {"__type": identifier}
    if identifier.startswith("youtube"):
        settings.update(title=title[:100], type=env("POSTIZ_YT_VISIBILITY", "private"), tags=[])
    return settings


def clip_caption(item: dict, template: str) -> str:
    snippet = re.sub(r"\s+", " ", item["text"]).strip()
    if len(snippet) > 180:
        snippet = snippet[:177].rsplit(" ", 1)[0] + "..."
    return template.format(snippet=snippet, source_title=item["source_title"], source_url=item["source_url"]).strip()


def _client() -> Postiz:
    key, base = env("POSTIZ_API_KEY"), env("POSTIZ_URL", "http://localhost:4007/api")
    if not key:
        raise SystemExit("POSTIZ_API_KEY is not set (Postiz > Settings > Developers > Public API)")
    return Postiz(base, key)


def _overrides() -> dict:
    sf = env("POSTIZ_SETTINGS_FILE")
    return json.loads(Path(sf).read_text(encoding="utf-8")) if sf else {}


def _publish(client: Postiz, channels: dict, cids: list[str], clip_path: Path, title: str, caption: str,
             mode: str, when: dt.datetime, visibility: str | None = None) -> dict:
    """Upload one clip and create one post (draft / schedule / now) on the given channels."""
    log(f"uploading {clip_path.name} ({clip_path.stat().st_size / 1e6:.1f} MB) ...")
    media = client.upload(clip_path)
    overrides = _overrides()
    posts = []
    for cid in cids:
        ident = channels[cid]["identifier"]
        settings = default_settings(ident, title)
        if visibility and ident.startswith("youtube"):
            settings["type"] = visibility
        settings.update(overrides.get(ident, {}))
        posts.append(
            {
                "integration": {"id": cid},
                "value": [{"content": caption, "image": [{"id": media["id"], "path": media["path"]}]}],
                "settings": settings,
            }
        )
    body = {
        "type": mode,
        "shortLink": False,
        "date": when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "tags": [],
        "posts": posts,
    }
    res = client.create_post(body)
    log(f"{mode} created for {len(cids)} channel(s), date {body['date']}: {json.dumps(res)[:200]}")
    return res


# --------------------------------------------------------------------------- queue
# Scheduled Shorts wait here, not in the publisher: the publisher fires every missed post at
# once when a sleeping laptop wakes up. Clipdeck's server calls send_due() every minute and
# hands over one Short per channel at a time, at least QUEUE_GAP_MINUTES apart.
QUEUE_FILE = ROOT / "data" / "queue.json"
QUEUE_GAP_MINUTES = float(os.environ.get("QUEUE_GAP_MINUTES") or 30)


def _utc(s: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


@contextlib.contextmanager
def queue_lock(timeout: float = 60):
    QUEUE_FILE.parent.mkdir(exist_ok=True)
    lock = QUEUE_FILE.with_suffix(".lock")
    t = time.time()
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 120:  # left behind by a crash
                    lock.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.time() - t > timeout:
                raise SystemExit("the post queue is busy; try again")
            time.sleep(0.2)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def load_queue() -> list[dict]:
    try:
        return json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


def save_queue(q: list[dict]) -> None:
    keep_after = _now() - dt.timedelta(days=30)  # forget old sent ones
    q = [e for e in q if e["state"] != "posted" or _utc(e.get("posted_at") or e["due"]) > keep_after]
    tmp = QUEUE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(q, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(QUEUE_FILE)


_FRIENDLY = [
    (re.compile(r"refresh|reconnect|invalid_grant|expired|unauthori[sz]ed|401", re.I),
     "the channel needs reconnecting: open Manage channels, click the channel, then Reconnect"),
    (re.compile(r"quota", re.I), "YouTube's daily upload limit was reached; click Retry after 1 pm (Pakistan time)"),
    (re.compile(r"disabled", re.I), "the channel is turned off in the publisher"),
    (re.compile(r"no longer connected", re.I), "the channel is no longer connected in the publisher"),
]


def friendly_error(text: str | None) -> str:
    text = (text or "unknown error").strip()
    for rx, msg in _FRIENDLY:
        if rx.search(text):
            return msg
    return text[:300]


def check_handed_over() -> None:
    """Ask the publisher what became of Shorts handed to it: live on YouTube, or failed (and why)."""
    q = load_queue()
    pending = [e for e in q if e["state"] == "posted" and e.get("postiz_id") and not e.get("confirmed")
               and _now() - _utc(e["posted_at"]) < dt.timedelta(days=2)]
    if not pending:
        return
    import requests

    try:
        start = min(_utc(e["posted_at"]) for e in pending) - dt.timedelta(days=1)
        posts = {p["id"]: p for p in _client().posts_between(start, _now() + dt.timedelta(days=1))}
    except (requests.RequestException, SystemExit, ValueError):
        return
    updates = {}
    for e in pending:
        post = posts.get(e["postiz_id"])
        if post and post.get("state") == "PUBLISHED":
            updates[e["id"]] = ("live", post.get("releaseURL"))
        elif post and post.get("state") == "ERROR":
            updates[e["id"]] = ("error", post.get("error"))
    if not updates:
        return
    with queue_lock():
        q = load_queue()
        for e in q:
            u = updates.get(e["id"])
            if not u or e["state"] != "posted":
                continue
            if u[0] == "live":
                e["confirmed"], e["url"] = True, u[1]
                log(f"live on YouTube: {e['title']} {u[1] or ''}")
            else:
                e["state"], e["error"] = "error", friendly_error(u[1])
                log(f"the publisher could not post '{e['title']}': {u[1]}")
        save_queue(q)


def retry_failed(channel_id: str) -> int:
    """Put a channel's failed Shorts back in the queue, to go out from now (30 minutes apart)."""
    with queue_lock():
        q = load_queue()
        n = 0
        for e in q:
            if e["channel_id"] == channel_id and e["state"] == "error":
                e.update(state="waiting", due=_now().isoformat(), attempts=0, error=None)
                for k in ("posted_at", "postiz_id", "confirmed", "started", "url"):
                    e.pop(k, None)
                n += 1
        if n:
            save_queue(q)
    return n


def queue_summary(channel_id: str) -> dict:
    q = [e for e in load_queue() if e["channel_id"] == channel_id]
    waiting = sorted((e for e in q if e["state"] in ("waiting", "posting")), key=lambda e: e["due"])
    failed = [e for e in q if e["state"] == "error"]
    return {
        "waiting": len(waiting),
        "next": waiting[0]["due"] if waiting else None,
        "next_title": waiting[0]["title"] if waiting else None,
        "failed": len(failed),
        "last_error": failed[-1].get("error") if failed else None,
    }


def send_due(gap_minutes: float = QUEUE_GAP_MINUTES) -> str:
    """Post Shorts whose time has come, one per channel, at least gap_minutes apart.

    Returns "idle" (nothing due), "sent", "failed", "waiting" (due but held by the gap) or "offline".
    """
    check_handed_over()
    now = _now()
    gap = dt.timedelta(minutes=gap_minutes)
    picks: list[dict] = []
    with queue_lock():
        q = load_queue()
        changed = False
        for e in q:  # a crash mid-post: try again
            if e["state"] == "posting" and now - _utc(e.get("started", e["due"])) > dt.timedelta(minutes=20):
                e["state"], changed = "waiting", True
        due = sorted((e for e in q if e["state"] == "waiting" and _utc(e["due"]) <= now), key=lambda e: e["due"])
        seen: set[str] = set()
        for e in due:
            ch = e["channel_id"]
            if ch in seen:
                continue
            seen.add(ch)
            if any(x["state"] == "posting" and x["channel_id"] == ch for x in q):
                continue
            last = max((_utc(x["posted_at"]) for x in q if x["channel_id"] == ch and x.get("posted_at")), default=None)
            if last and now - last < gap:
                continue
            e["state"], e["started"], changed = "posting", now.isoformat(), True
            picks.append(dict(e))
        if changed:
            save_queue(q)
    if not due:
        return "idle"
    if not picks:
        return "waiting"

    import requests

    result = "sent"
    try:
        client = _client()
        channels = {c["id"]: c for c in client.integrations()}
    except (requests.ConnectionError, requests.Timeout, SystemExit) as err:
        log(f"publisher not reachable yet, will retry: {str(err)[:150]}")
        outcome = {e["id"]: ("waiting", None, None) for e in picks}
        result = "offline"
    else:
        outcome = {}
        for e in picks:
            try:
                ch = channels.get(e["channel_id"])
                if not ch:
                    raise SystemExit("channel is no longer connected in the publisher")
                if ch.get("disabled"):
                    raise SystemExit("channel is disabled in the publisher")
                clip_path = CLIPS / e["video_id"] / e["file"]
                if not clip_path.exists():
                    raise SystemExit(f"clip file is gone: clips\\{e['video_id']}\\{e['file']}")
                res = _publish(client, channels, [e["channel_id"]], clip_path, e["title"], e["caption"],
                               "schedule", _now(), e.get("visibility"))
                pid = res[0].get("postId") if isinstance(res, list) and res and isinstance(res[0], dict) else None
                log(f"handed to the publisher: {e['title']}")
                outcome[e["id"]] = ("posted", None, pid)
            except (requests.ConnectionError, requests.Timeout) as err:
                log(f"publisher dropped the connection, will retry: {str(err)[:150]}")
                outcome[e["id"]] = ("waiting", None, None)
                result = "offline"
            except (Exception, SystemExit) as err:  # noqa: BLE001
                log(f"could not post '{e['title']}': {str(err)[:300]}")
                outcome[e["id"]] = ("retry", friendly_error(str(err)), None)
        if result == "sent" and not any(v[0] == "posted" for v in outcome.values()):
            result = "failed"

    with queue_lock():
        q = load_queue()
        for e in q:
            if e["id"] not in outcome:
                continue
            state, err, pid = outcome[e["id"]]
            if state == "posted":
                e["state"], e["posted_at"], e["error"], e["postiz_id"] = "posted", _now().isoformat(), None, pid
            elif state == "retry":
                e["attempts"] = e.get("attempts", 0) + 1
                e["error"] = err
                e["state"] = "error" if e["attempts"] >= 3 else "waiting"
                if e["state"] == "waiting":  # try again a little later
                    e["due"] = (_now() + dt.timedelta(minutes=10)).isoformat()
            else:
                e["state"] = "waiting"
        save_queue(q)
    return result


def stage_post(
    video_id: str,
    channel_ids: list[str],
    mode: str = "draft",
    start: str | None = None,
    interval_hours: float = 24.0,
    caption_template: str = "{snippet}",
) -> None:
    out_dir = CLIPS / video_id
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"{manifest_path} not found - run the clip stage first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    client = _client()
    channels = {c["id"]: c for c in client.integrations()}
    wanted = channel_ids or [x for x in (env("POSTIZ_CHANNEL_IDS", "") or "").split(",") if x.strip()]
    if not wanted:
        raise SystemExit("no channels chosen; run `pipeline.py channels` and pass --channels or set POSTIZ_CHANNEL_IDS")
    unknown = [c for c in wanted if c not in channels]
    if unknown:
        raise SystemExit(f"unknown channel id(s): {unknown}")
    disabled = [c for c in wanted if channels[c].get("disabled")]
    if disabled:
        raise SystemExit(f"channel(s) disabled in Postiz: {disabled}")

    t0 = _utc(start) if start else _now()
    if mode == "schedule" and not start:
        # Line up after Shorts already waiting on these channels instead of overlapping them.
        waiting = [_utc(e["due"]) for e in load_queue()
                   if e["channel_id"] in wanted and e["state"] in ("waiting", "posting")]
        last = max(waiting + [t for t in [client.last_queued(wanted)] if t], default=None)
        if last and last + dt.timedelta(hours=interval_hours) > t0:
            t0 = last + dt.timedelta(hours=interval_hours)
            log(f"channel already has Shorts waiting until {last.isoformat()}; new ones start {t0.isoformat()}")

    entries = []
    for i, item in enumerate(manifest):
        clip_path = out_dir / item["file"]
        caption = clip_caption(item, caption_template)
        if item["file"].endswith("_vertical.mp4") and "#shorts" not in caption.lower():
            caption = f"{caption}\n\n#Shorts"
        title = ai_title(item) or clip_title(item, i)
        if mode == "schedule":
            when = t0 + dt.timedelta(hours=interval_hours * i)
            for cid in wanted:
                entries.append({
                    "id": uuid.uuid4().hex[:12], "video_id": video_id, "file": item["file"], "channel_id": cid,
                    "title": title, "caption": caption, "visibility": env("POSTIZ_YT_VISIBILITY") or None,
                    "due": when.isoformat(), "state": "waiting", "created": _now().isoformat(),
                })
            log(f"queued: {title} -> {when.astimezone().strftime('%a %d %b %H:%M')}")
        else:
            _publish(client, channels, wanted, clip_path, title, caption, mode, _now())
    if entries:
        with queue_lock():
            q = load_queue()
            q.extend(entries)
            save_queue(q)
        log(f"{len(entries)} Shorts queued; Clipdeck posts each one at its time (keep Clipdeck running)")


# --------------------------------------------------------------------------- CLI
def main() -> None:
    p = argparse.ArgumentParser(description="yt-dlp -> ClipsAI -> Postiz")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_clip_args(sp):
        sp.add_argument("--max-clips", type=int, default=3)
        sp.add_argument("--min-seconds", type=float, default=15)
        sp.add_argument("--max-seconds", type=float, default=90)
        sp.add_argument("--vertical", action="store_true", help="9:16 face-tracking crop (needs HF_TOKEN)")
        sp.add_argument("--whisper-model", default="small", help="tiny|base|small|medium|large-v2 ...")

    def add_post_args(sp):
        sp.add_argument("--channels", default="", help="comma-separated Postiz channel ids")
        sp.add_argument("--mode", choices=["draft", "schedule", "now"], default="draft")
        sp.add_argument("--start", help="ISO time of first scheduled post (mode=schedule), default now")
        sp.add_argument("--interval-hours", type=float, default=24)
        sp.add_argument("--caption", default="{snippet}", help="template: {snippet} {source_title} {source_url}")

    sd = sub.add_parser("download"); sd.add_argument("url"); sd.add_argument("--cookies-from-browser")
    sc = sub.add_parser("clip"); sc.add_argument("video_id"); add_clip_args(sc)
    sp_ = sub.add_parser("post"); sp_.add_argument("video_id"); add_post_args(sp_)
    sr = sub.add_parser("run"); sr.add_argument("url"); sr.add_argument("--cookies-from-browser")
    add_clip_args(sr); add_post_args(sr)
    sub.add_parser("channels")
    sub.add_parser("send-due", help="post queued Shorts whose time has come (Clipdeck does this every minute)")
    sub.add_parser("queue", help="list queued Shorts")

    a = p.parse_args()
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]

    if a.cmd == "channels":
        key = env("POSTIZ_API_KEY")
        if not key:
            raise SystemExit("POSTIZ_API_KEY is not set")
        for c in Postiz(env("POSTIZ_URL", "http://localhost:4007/api"), key).integrations():
            print(f"{c['id']}  {c['identifier']:<14} {c.get('name')}{'  (disabled)' if c.get('disabled') else ''}")
        return

    if a.cmd == "send-due":
        print(send_due())
        return
    if a.cmd == "queue":
        for e in sorted(load_queue(), key=lambda e: e["due"]):
            print(f"{e['state']:<8} {_utc(e['due']).astimezone():%a %d %b %H:%M}  {e['channel_id']}  {e['title']}")
        return

    if a.cmd in ("download", "run"):
        vid = stage_download(a.url, a.cookies_from_browser)
    else:
        vid = a.video_id
    if a.cmd in ("clip", "run"):
        stage_clip(vid, a.max_clips, a.min_seconds, a.max_seconds, a.vertical, a.whisper_model)
    if a.cmd in ("post", "run"):
        stage_post(vid, split(a.channels), a.mode, a.start, a.interval_hours, a.caption)
    if a.cmd == "download":
        print(vid)


if __name__ == "__main__":
    sys.exit(main())
