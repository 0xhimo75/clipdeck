# Troubleshooting

Start here when something is not working. Most problems are fixed by **restarting in order**: close the Clipdeck window,
quit Docker Desktop (tray icon -> Quit), wait 10 seconds, then double-click `Clipdeck.bat`.

## Where to look

| What | Where |
|---|---|
| Why a lane failed | Click **Log** on that lane in Clipdeck |
| Full job logs | `data\logs\<job id>.log` |
| Scheduled Shorts (sent, waiting, failed) | `data\logs\sender.log`, or PowerShell: `.venv\Scripts\python.exe pipeline\pipeline.py queue` |
| App window messages | The black Clipdeck window |
| Publisher service logs | PowerShell: `docker logs postiz --tail 50` |
| Which services are running | PowerShell: `docker ps -a` (all 7 should say "Up") |

## Starting up

| Problem | Fix |
|---|---|
| `Clipdeck.bat` flashes and closes | Run `powershell -ExecutionPolicy Bypass -File .\start.ps1` in PowerShell to see the error. |
| "Docker did not start" | Open Docker Desktop yourself, wait for **Engine running**, run `Clipdeck.bat` again. |
| Docker: "Virtual Machine Platform is not enabled" / "WSL" errors | Admin PowerShell: `wsl --install`, then restart the PC. |
| Docker: "virtualization is disabled" | Turn on Intel VT-x / AMD SVM in the BIOS/UEFI. |
| Browser shows "This site can't be reached" on :8800 | The black window is closed or crashed. Start `Clipdeck.bat` again. |
| "Address already in use" / port 8800 busy | Another Clipdeck window is already open. Close the extra one. |
| Pill says **Publisher offline** | Wait two minutes after starting. Still offline: `cd postiz; docker compose up -d`, wait a minute, refresh. Still offline: `docker restart postiz`, wait a minute. |
| `docker ps -a` shows `temporal` "Exited" | `cd postiz; docker compose up -d` (it restarts itself now, but this forces it). |
| C: drive full | Docker images live in its disk image; move it in Docker Desktop -> Settings -> Resources -> Advanced. Delete `.cache\pip` in the project to free ~5 GB. |

## Running a lane

| Problem | Fix |
|---|---|
| Download fails, "Sign in to confirm you're not a bot" or "Requested format is not available" | YouTube changed something; update the downloader (below). |
| Download fails, mentions "JavaScript runtime" | Node.js is missing or not on PATH. `winget install --id OpenJS.NodeJS.LTS -e`, reopen the window. |
| "ffmpeg not found" | `winget install --id Gyan.FFmpeg -e`, reopen the window. |
| Download sits on "Starting" for many minutes | Slow connection to YouTube's video servers. It now waits and retries on its own; give it time. If it fails, click Run again: it picks up where it stopped. |
| Find clips: "CUDA out of memory" | Usually handled on its own now: it switches to the processor and says so (slower, still works). If it still fails, edit the lane, set transcription quality to `base`, and close games or other GPU apps. |
| Find clips: "it crashed (memory access error)" or "the PC ran out of memory" | The PC is short on memory. Close Chrome tabs and other big apps, then click Run again. The transcript is saved, so the retry skips the slow part. |
| Find clips is very slow | No NVIDIA GPU, so it runs on the CPU. Use `tiny` or `base`. |
| Find clips: "found N speech segment(s) but none between ..." | The video has little talking (music, cartoons, gameplay), or its talking sections are shorter or longer than the lane's range. Use a talking-heavy video, or widen Shortest/Longest clip in lane Settings (for example 5 to 120). |
| Clips start or end mid-sentence | Known limitation: the clip finder cuts at topic changes, not perfectly at sentence boundaries. Trim in an editor if needed. |
| Vertical (9:16) fails with "401" / "gated repo" | HF_TOKEN missing or wrong, or the model terms were not accepted (see SETUP-YOUTUBE.md, Optional: vertical). |
| Queue posts: "no channels" / "unknown channel" | The lane's channel was disconnected or removed. Edit the lane and pick the channel again. |
| Queue posts: 401 / "Unauthorized" | The API key in `pipeline\.env` is wrong or was regenerated. Paste the current key (publisher Settings -> Agents / Dev). |
| Post shows "Could not publish after several attempts"; `docker logs postiz` says "Blocked IP" or "ECONNREFUSED 127.0.0.1:4007" | The publisher must read its own clips back from `localhost:4007`. `postiz\docker-compose.yml` handles this (`DISABLE_SSRF_PROTECTION` plus the `command:` line that adds port 4007 inside). If you replaced that file, restore it from the repo and run `docker compose up -d` in `postiz`. Then open the failed post and post it again. |
| Titles are plain sentences instead of catchy AI titles | Open the lane's Log and look for "AI title skipped": the reason follows. Usually `GEMINI_API_KEY` in `pipeline\.env` is empty or wrong (make a new free key at https://aistudio.google.com/apikey), or the free daily limit ran out (it resets the next day). Posting carries on with plain titles meanwhile. |
| Lane stuck on "Waiting for GPU" | Another lane is clipping; they queue one at a time on purpose. |

### Updating the downloader

YouTube changes often, and the downloader needs updates every few weeks. In PowerShell in the project folder:

```powershell
git -C repos\yt-dlp fetch --depth 1 origin master
git -C repos\yt-dlp checkout --force FETCH_HEAD
.\.venv\Scripts\python.exe -m pip install --upgrade ".\repos\yt-dlp[default]"
```

Only this component should be updated this way. Leave the others at their tested versions.

## Google and YouTube

| Problem | Fix |
|---|---|
| Google says **"Missing required parameter: client_id"** (Error 400: invalid_request) | `postiz\.env` has no Google Client ID yet, or the publisher was not restarted after saving it. Fill in both values (SETUP-YOUTUBE.md, section 1), save, then `cd postiz; docker compose up -d`. |
| Google says **redirect_uri_mismatch** | The redirect URI in Google Cloud must be exactly `http://localhost:4007/integrations/social/youtube` (http, not https; no trailing slash). |
| Google says **access_denied** / "has not completed the Google verification process" | That Google account is not a **Test user**. Add it at console.cloud.google.com/auth/audience. |
| "Google hasn't verified this app" | Normal for your own app. Click **Advanced -> Go to clipdeck (unsafe)**. |
| Adding YouTube in the publisher does nothing / errors | `postiz\.env` is missing the client ID/secret, or you did not run `cd postiz; docker compose up -d` after saving it. |
| Wrong channel got connected | In Google's chooser, brand channels are listed separately. Remove the channel in the publisher and add it again, choosing carefully. |
| Channels disconnect about once a week | The consent screen is still in Testing. Set it to **In production** (SETUP-YOUTUBE.md, step 8), then reconnect. |
| Uploads are always **private** | Unaudited API projects can only upload private videos. Make them public in YouTube Studio, or apply for the YouTube API audit. |
| "quotaExceeded" | Daily API limit reached (about 6 uploads). Wait until the next day (resets at midnight Pacific time) or request more quota in Google Cloud. |

## Scheduled Shorts

| Problem | Fix |
|---|---|
| Shorts did not go out while the laptop was asleep | Expected: nothing can post while it sleeps. When it wakes, the first missed Short goes out within a minute or two, then one every 30 minutes. |
| Lane says "N Shorts waiting · next ... (posting soon)" for a long time | Clipdeck is waiting for the publisher. Check the pill says **Publisher · 1 channel**; Clipdeck restarts Docker on its own after 2 minutes. Look in `data\logs\sender.log`. |
| Lane says "1 failed: ..." | The message says why. Most common: "the channel needs reconnecting". Open **Manage channels**, click the channel, **Reconnect**, sign in again. Then click **Retry failed** on the lane: the failed Shorts go out again, 30 minutes apart. While the Google app is in *Testing* mode this happens every 7 days; publishing the app (SETUP-YOUTUBE.md step 8) stops it. |
| Change the catch-up gap | Add `QUEUE_GAP_MINUTES=45` (any number) to `pipeline\.env` and restart Clipdeck. |
| Clipdeck does not start at sign-in | Run `powershell -ExecutionPolicy Bypass -File .\autostart.ps1` once. Check Task Manager > Startup apps does not have it disabled. |

