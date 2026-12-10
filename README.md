# Clipdeck

A local control panel for running several video channels from one screen. Paste a link into a channel's lane and Clipdeck
downloads the video, cuts it into clips with AI, and queues them to that channel as drafts, scheduled posts or live posts.
Every channel gets its own lane with its own settings, shown as a node map with animated data flow between stages.

Runs entirely on your own machine and listens on 127.0.0.1 only. Built and tested on Windows 11 with an NVIDIA GPU (4 GB).

**Status:** the download and clip stages are tested end to end. Publishing to a live connected channel has not been tested
yet. Treat this as a working prototype.

```
 video link -> download -> AI clip finder -> clips + manifest -> publisher queue -> your channels
```

## Layout

| Path | What |
|---|---|
| `server/app.py` | Local API: runs jobs, one per lane, and serves the UI |
| `ui/app/index.html` | The interface |
| `ui/prototype/` | Design mock-ups |
| `pipeline/pipeline.py` | The three stages, each also runnable from the command line |
| `postiz/` | Docker compose file for the publisher service (see `THIRD_PARTY.md`) |
| `start.ps1`, `Clipdeck.bat` | Start Docker, the publisher service and the app |
| `setup.ps1` | One-time installer for a new PC |
| `START-HERE.md` | Daily use, checklists, backups |
| `SETUP-YOUTUBE.md` | Connecting YouTube channels |
| `INSTALL-NEW-PC.md` | Installing on another computer |
| `TROUBLESHOOTING.md` | Fixes for common problems |
| `ARCHITECTURE.md` | Technical briefing for maintainers |
| `THIRD_PARTY.md` | Credits, licences and pinned versions of the underlying components |

## Daily use

Double-click `Clipdeck.bat`, or run:

```powershell
cd <path-to-this-folder>
.\start.ps1        # starts Docker (if needed), the publisher, and the app at http://localhost:8800
```

First time? Follow `SETUP-YOUTUBE.md` to connect your channels.

Each **lane** is one channel with its own settings. Paste a video link and press Run lane. Lanes run in parallel, but clip
finding is queued one at a time because of the GPU. `Clips` previews the result, `Log` shows the raw output, `Stop` cancels.
Lanes are saved in `data/lanes.json`.

## Setup

1. Install Docker Desktop, then run `powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallPrereqs`
   (full walkthrough: `INSTALL-NEW-PC.md`). It installs the components at their tested versions and creates the settings files.
2. Start with `Clipdeck.bat`, open http://localhost:4007/auth and create the first account.
   Registration is then closed in the compose file; reopen it only if you need a second account.
3. Create an API key in the publisher's settings (Agents / Dev) and put it in `pipeline/.env`.
4. Connect your channels (below), then add one lane per channel in Clipdeck.

### Connecting YouTube channels

Publishing to YouTube goes through YouTube's official API, so it needs your own Google credentials. About 10 minutes:

1. https://console.cloud.google.com: create a project and enable **YouTube Data API v3**.
2. **OAuth consent screen**: External, with an app name and your email. Add the scope
   `https://www.googleapis.com/auth/youtube.upload`. Add each Google account that owns a channel as a **Test user**.
3. **Credentials > Create credentials > OAuth client ID > Web application**. Add this exact redirect URI:
   `http://localhost:4007/integrations/social/youtube`
4. Put the client ID and secret in `postiz/.env`, then `cd postiz; docker compose up -d`.
5. In the publisher, Add channel > YouTube, sign in, and pick the right channel in Google's account chooser. Repeat per channel.

YouTube limits worth knowing (check the current docs):
- **7-day token expiry in Testing mode.** Channels disconnect weekly until the consent screen is set to **In production**.
- **Private-only uploads.** API projects that have not passed YouTube's compliance audit can only upload as private.
- **Daily quota.** About 10,000 units per project per day and roughly 1,600 per upload, so around 6 uploads a day in total.

## Command line

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py pipeline\pipeline.py run "https://www.youtube.com/watch?v=..." --max-clips 3
& $py pipeline\pipeline.py run "<url>" --vertical --mode schedule --start 2026-12-01T15:00:00Z --interval-hours 24
& $py pipeline\pipeline.py download "<url>"     # prints the video id
& $py pipeline\pipeline.py clip <id>
& $py pipeline\pipeline.py post <id> --mode draft
```

`--mode draft` (default) creates drafts so nothing goes public until you approve it. `schedule` and `now` publish for real.
YouTube posts default to `private` (`POSTIZ_YT_VISIBILITY`). Some platforms need extra settings; put them in a JSON file and
point `POSTIZ_SETTINGS_FILE` at it.

## Things to know

- **Copyright.** Downloading and re-posting videos you do not own or have a licence for can get your accounts struck. Use your
  own content, Creative Commons material, or clear permission.
- The clip finder splits by topic shift. It does not rank clips by virality, so check drafts before approving them.
- `--vertical` (9:16 crops) needs a HuggingFace token and downloads models on first use.
- GPU: tested on an RTX 3050 Ti (4 GB). The `small` transcription model is the safe default; `medium` may run out of VRAM.

## Privacy

Clipdeck runs entirely on your own computer and sends nothing to its authors. See [PRIVACY.md](PRIVACY.md).

## License

Copyright (c) 2026 0xhimo75. Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE).

Clipdeck is **source-available**: the code is public and free to use, study, modify and share for personal, hobby,
research and other noncommercial purposes. You may not sell it, resell it, host it as a paid service, or use it as part of
a commercial product or business. (It is not "open source" in the strict OSI sense, because that definition does not allow
restricting commercial use.) For commercial use, contact the author through the GitHub profile
[0xhimo75](https://github.com/0xhimo75) to arrange a separate licence.

The components Clipdeck runs are separate projects with their own licences; see `THIRD_PARTY.md`.
