# How Clipdeck works (for whoever maintains it next)

This is the technical briefing. If you hand the project to a developer or an AI assistant, give them this file first.

## Pieces

```
Browser (ui/app/index.html)  --polls /api/state every 1s-->  server/app.py (FastAPI, 127.0.0.1:8800)
                                                                   |
                                         spawns, one stage at a time per job
                                                                   v
                                                   pipeline/pipeline.py <stage> ...
                     download: yt-dlp (Python API)  ->  downloads/<video id>/video.mp4
                     clip:     ClipsAI + whisperX    ->  clips/<video id>/clip_NN.mp4 + manifest.json
                     post:     Postiz public API     ->  /public/v1/upload, then /public/v1/posts
                                                                   |
                                                                   v
                                    Postiz (Docker, localhost:4007) -> YouTube / Instagram / TikTok APIs
```

- **`pipeline/pipeline.py`**: the engine. CLI subcommands `run`, `download`, `clip`, `post`, `channels`. Loads `pipeline/.env`
  itself. Progress lines start with `[pipeline]`; `download` prints the video id as its last stdout line. Usable without the UI.
- **`server/app.py`**: local API and job runner. Starts pipeline stages as subprocesses, streams their output into
  `data/logs/<job>.log`, and copies `[pipeline]` lines into the stage message shown on screen.
  - One job per lane at a time.
  - A global lock serializes the clip stage, because the GPU has only 4 GB.
  - Lanes are stored in `data/lanes.json`; job history (capped at 200) in `data/jobs.json`.
  - `scrub()` replaces upstream tool names in anything shown in the UI.
- **`ui/app/index.html`**: single-file UI with no build step. Built with a small DOM helper `h()`. It never uses `innerHTML`
  with data, to avoid script injection. Draws one row of nodes per lane, with SVG "fibre" wires animated with stroke-dashoffset.
- **`postiz/docker-compose.yml`**: Postiz, its Postgres and Redis, and Temporal (with its own Postgres and Elasticsearch).
  - Ports are bound to 127.0.0.1 only.
  - Only the first account can register (`DISABLE_REGISTRATION=true`).
  - The Temporal services have `restart: unless-stopped`, because they can exit if they start before their database.
- **`start.ps1`**: starts Docker Desktop if needed, then `docker compose up -d`. It waits for the Postiz API and restarts the
  `postiz` container once if it is stuck on 502 (it can boot before Temporal is ready). Finally it runs uvicorn in the foreground.
- **`setup.ps1`**: installer for a new PC. Clones the upstream tools at pinned commits into `repos/`, creates `.venv`
  (Python 3.12), installs `pipeline/requirements.lock.txt`, then installs yt-dlp, ClipsAI and whisperX from the clones with
  `--no-deps`, and self-tests.

## API (server/app.py)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/state` | lanes with latest job, connected channels, `publisher_error` |
| POST | `/api/lanes` | create lane (`LaneIn`: name, channel_id, max_clips 1-10, min/max seconds, vertical, mode draft/schedule/now, visibility, interval_hours, caption, whisper_model) |
| PUT / DELETE | `/api/lanes/{id}` | edit / remove (409 while running) |
| POST | `/api/lanes/{id}/run` | `{url, confirm_live}`; a lane in mode `now` requires `confirm_live: true` |
| POST | `/api/jobs/{id}/cancel` | kills the running stage |
| GET | `/api/jobs/{id}/log` | last 6000 chars, scrubbed |
| GET | `/api/clips/{video_id}/{name}` | serves a clip for preview; both parts regex-validated |

Security guards:
- Host header allow-list (`localhost`/`127.0.0.1`, with or without `:8800`) against DNS rebinding.
- Writes must send `Content-Type: application/json`.
- Responses carry `Cache-Control: no-store`.
- The server binds to 127.0.0.1.

## Settings (`pipeline/.env`)

| Variable | Meaning |
|---|---|
| `POSTIZ_URL` | `http://localhost:4007/api` |
| `POSTIZ_API_KEY` | Postiz Settings -> Agents / Dev. Sent as the raw `Authorization` header (no "Bearer") |
| `POSTIZ_YT_VISIBILITY` | default YouTube visibility; the UI sets it per lane |
| `POSTIZ_CHANNEL_IDS` | CLI default channels (the UI passes channels per lane) |
| `POSTIZ_SETTINGS_FILE` | JSON with extra per-platform post settings (TikTok and Instagram need some) |
| `HF_TOKEN` | HuggingFace token, only for `--vertical` (pyannote speaker models) |

`postiz/.env` holds `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET` (and the other platforms' app credentials if added).

## Version pins that matter (Python 3.12)

ClipsAI is unmaintained and only works with these:
- torch 2.2.2+cu121
- numpy below 2
- pyannote.audio 3.1.1
- transformers 4.44.2
- sentence-transformers 3.0.1
- whisperX v3.2.0, installed from the GitHub tag and **not** from PyPI (the PyPI 3.1.1 upload was not the maintainer's)
- faster-whisper 1.0.0
- ctranslate2 4.4.0

`pip check` reports a few harmless complaints (av, tokenizers). There is no `libmagic` on Windows, so pipeline.py patches in a
standard-library MIME shim.

yt-dlp needs a JavaScript runtime for YouTube; pipeline.py sets `js_runtimes` to deno or node (Node.js is what is installed).

## Known gaps

- **The `post` stage has not been run against a live connected channel.** Test it in `draft` mode first. The request format
  follows the Postiz public API: upload, then create posts with per-platform `settings`.
- `--vertical` has not been tested; it needs `HF_TOKEN` and the accepted pyannote terms.
- ClipsAI picks clips by topic shift (TextTiling), not by "virality", and its boundaries are approximate.
- Only YouTube's OAuth is wired up in `postiz/.env.example`. Instagram and TikTok need their own developer apps.

## Data that must not be lost

| Data | Where |
|---|---|
| Postiz accounts, connected channels, scheduled posts | Docker's disk image (`D:\DockerWSL` on the original PC) |
| Lanes | `data/lanes.json` |
| Secrets | `pipeline/.env`, `postiz/.env`. These are git-ignored and must never be committed. |
