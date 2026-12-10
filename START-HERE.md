# Start here

Clipdeck runs entirely on your own computer. It is plain software with no AI assistant in the loop and no subscription.
Paste a video link into a channel's lane: it downloads the video, cuts clips with an AI model that runs locally on your
GPU, and queues them to that channel.

## The guides

| Guide | Use it when |
|---|---|
| **START-HERE.md** (this file) | Daily use, checklists, the basics |
| **SETUP-YOUTUBE.md** | Connecting your YouTube channels (once per channel) |
| **INSTALL-NEW-PC.md** | Putting Clipdeck on another computer |
| **TROUBLESHOOTING.md** | Something is broken |
| **ARCHITECTURE.md** | Handing the project to a developer or an AI assistant |

They read best on GitHub: https://github.com/0xhimo75/clipdeck. Click a file name to see it formatted.

## Clips without posting (works right away)

You do not need a connected channel to make clips. Click **+ Add channel lane** and leave Channel on
**"None: clips only (no posting)"**. Then paste a link and click **Run lane**. Clips appear under **Clips**, and the files
are saved in `clips\<video id>\` in the project folder. Upload them yourself, or add a channel to the lane later.

Clipping works best on **talking** videos (podcasts, interviews, commentary, vlogs). It finds clips by where the topic
changes in the speech, so music videos, cartoons and silent gameplay give few or no clips.

## Every day

1. **Start:** double-click `Clipdeck.bat`. The browser opens http://localhost:8800 after about a minute.
2. **Check the pill** at the top left. It should say **Publisher · N channels**. If it says offline, wait a minute and refresh.
3. **Run:** paste a video link into a lane and click **Run lane**. Or fill several lanes and click **Run all lanes**.
4. **Watch:** the nodes light up in order: Video link -> Download -> Find clips -> Queue posts -> Channel.
5. **Review:** **Clips** previews the cuts, and **Log** shows details if a lane turns red.
6. **Approve:** in draft mode, click **Manage channels**, then open each draft, check it, and publish or schedule it.
7. **Stop:** close the black window. To free the memory Docker uses, also quit Docker Desktop from the tray icon.

## Checklist before your first real upload

- [ ] Google credentials created and pasted into `postiz\.env` (SETUP-YOUTUBE.md, section 1).
- [ ] Consent screen set to **In production**, so channels do not disconnect every week.
- [ ] Each channel connected under Manage channels.
- [ ] One lane per channel, starting in **draft** mode with **private** visibility.
- [ ] One full test: run a lane, publish one draft, and see it in YouTube Studio.
- [ ] Publisher API key **regenerated** (Settings -> Agents / Dev) and pasted into `pipeline\.env`. The old key was shared in a chat.
- [ ] Only after the test works: switch lanes to **schedule**.

## Lane settings in plain words

| Setting | What it does | Good default |
|---|---|---|
| Clips | How many clips to cut from one video | 3 |
| Min / max seconds | Clip length range | 15 to 60 for Shorts |
| Transcription quality | Bigger is more accurate, slower, and uses more GPU memory | `small` (`medium` may run out of memory on a 4 GB GPU) |
| Vertical | Crops clips to 9:16 for Shorts, Reels and TikTok. Needs a HuggingFace token | off until set up |
| Mode | `draft` waits for you; `schedule` spaces posts out (Clipdeck holds them and posts each one at its time); `now` posts immediately | `draft` |
| Interval hours | Gap between scheduled posts | 24 |
| Visibility | YouTube private, unlisted or public | `private` |
| Caption | Text for the post. `{snippet}` = the start of the clip's transcript (up to 180 characters), `{source_title}` = original video title, `{source_url}` = original link | `{snippet}` |

## Rules of the road (protect your channels)

- **Copyright:** only clip videos you own, Creative Commons videos, or videos you have permission to use.
  Re-uploading other people's content can bring strikes and get channels removed.
- **Monetisation:** YouTube's "reused content" policy can refuse monetisation for channels that mostly repost others'
  clips without adding commentary, editing or other original value.
- **Limits:** about 6 YouTube uploads a day in total on the free API quota. Uploads stay private until Google audits your
  API project, so switch them to public in YouTube Studio.

## Useful commands (PowerShell, inside the project folder)

```powershell
.\start.ps1                              # same as double-clicking Clipdeck.bat
docker ps -a                             # are all 7 publisher services "Up"?
cd postiz; docker compose up -d; cd ..   # (re)start the publisher services
docker restart postiz                    # publisher stuck on "offline" or 502
docker compose -f postiz\docker-compose.yml stop   # stop the publisher, keeping all data
```

Command-line use without the UI (same engine):

```powershell
.\.venv\Scripts\python.exe pipeline\pipeline.py channels                   # list connected channel IDs
.\.venv\Scripts\python.exe pipeline\pipeline.py run "<video link>" --channels <id> --max-clips 3
```

## Backups

- **Lanes:** copy `data\lanes.json` somewhere safe.
- **Secrets:** keep a private copy of `pipeline\.env` and `postiz\.env`, for example in a password manager. Never post them online.
- **Publisher accounts and channels:** quit Docker Desktop, then copy the Docker disk image folder (`D:\DockerWSL` on this PC).
- **Code:** it is on GitHub, so it is already backed up.

## Never delete

- `D:\DockerWSL`: your publisher account, connected channels and scheduled posts.
- `.venv`: the installed tools. Deleting it means running `setup.ps1` again.
- `pipeline\.env` and `postiz\.env`: your keys.

Safe to delete when you need space: `downloads\`, `clips\` (after posting) and `.cache\pip`.

## Getting help

1. Check **TROUBLESHOOTING.md**.
2. Click **Log** on the red lane and read the last lines; the error is usually stated there.
3. To get help from a developer or any AI assistant, give them **ARCHITECTURE.md** and the log text. Remove keys first.


## Scheduled Shorts on a laptop

- **Schedule** mode keeps the Shorts in Clipdeck's own queue (`data\queue.json`). The lane shows "N Shorts waiting · next ...".
- Clipdeck checks every minute and hands each Short to the publisher when its time comes.
- **Laptop asleep or off when a Short was due?** When you open it again, the first missed Short goes out straight away, then one every 30 minutes per channel, then the normal schedule continues. Nothing is lost.
- A new video's Shorts line up after the ones already waiting on that channel.
- **Start at sign-in:** `autostart.ps1` puts a shortcut in Windows' Startup folder. Clipdeck then starts by itself as a minimized window in the taskbar. Don't close that window (closing it stops posting).
  - Turn on: `powershell -ExecutionPolicy Bypass -File .\autostart.ps1`
  - Turn off: `powershell -ExecutionPolicy Bypass -File .\autostart.ps1 -Off`
- If the publisher stays offline for 2 minutes, Clipdeck starts Docker Desktop (or the publisher's containers) again by itself.
- See the queue from PowerShell: `.venv\Scripts\python.exe pipeline\pipeline.py queue`
