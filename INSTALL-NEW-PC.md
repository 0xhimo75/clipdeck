# Installing Clipdeck on another Windows PC

Plan about an hour, mostly waiting for downloads. You need admin rights on the PC once (for Docker and WSL).

## What the PC needs

| | Minimum | Notes |
|---|---|---|
| Windows | 10 or 11, 64-bit | |
| RAM | 16 GB recommended | The publisher runs several services in Docker; 8 GB will struggle. |
| Free disk | about 30 GB | Python tools ~5.5 GB, Docker ~13 GB, download cache ~5.5 GB (deletable later), plus your videos. |
| GPU | NVIDIA with 4 GB+ recommended | Without one it still works on the CPU, just much slower. Pick `tiny` or `base` transcription quality. |
| Internet | yes | ~10 GB of downloads the first time. |

## Step 1. Turn on WSL (needed by Docker)

1. Start menu -> type **PowerShell** -> right-click -> **Run as administrator**.
2. Run:
   ```powershell
   wsl --install
   ```
3. **Restart the PC** when it finishes.

If Docker later says "Virtual Machine Platform is not enabled" or "virtualization is disabled", virtualization is off in the
BIOS/UEFI. Search "enable virtualization" plus the laptop model; it is usually a single switch (Intel VT-x / AMD SVM).

## Step 2. Install Docker Desktop

1. Download it from https://www.docker.com/products/docker-desktop/ (Windows, AMD64) and run the installer. Keep "Use WSL 2" ticked.
2. Open Docker Desktop. Signing in is **optional**; you can skip it.
3. Wait until the bottom-left shows **Engine running**.
4. Optional, if C: is small: Docker Desktop -> Settings -> Resources -> Advanced -> **Disk image location** -> pick a folder on another drive.

## Step 3. Get Clipdeck

Either:
- **With Git:** open PowerShell in the folder where you want it (for example `D:\`) and run
  `git clone https://github.com/0xhimo75/clipdeck`
- **Without Git:** on https://github.com/0xhimo75/clipdeck click **Code -> Download ZIP**, then extract it (for example to `D:\clipdeck`).

Avoid putting it in OneDrive, Desktop or Documents if those sync to the cloud; the folder gets large.

## Step 4. Run the installer

Open PowerShell (normal, not admin), go to the folder, and run:

```powershell
cd D:\clipdeck
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallPrereqs
```

- The first run installs **Python 3.12, Git, ffmpeg and Node.js** if they are missing (click Yes on the prompts).
  It then tells you to **close the window and open a new one**. Do that, `cd` back to the folder, and run the same command again.
- The second run downloads the three tools at the tested versions, builds the Python environment (about 3 GB), creates the
  settings files, and finishes with a self-test. Every line should say **OK**.

## Step 5. Start it

Double-click **`Clipdeck.bat`** in the folder. The first start pulls the publisher's Docker images (several GB), so give it
5 to 10 minutes; later starts take about a minute. Your browser opens http://localhost:8800.

Keep the black window open while using Clipdeck. Closing it stops the app (Docker keeps running in the background).

## Step 6. Create the publisher account and API key

1. Open http://localhost:4007/auth and **create an account** (email + password; it stays on this PC).
2. Only the first account can sign up; after that, sign-up is closed and the page offers "Login instead".
3. In the publisher: **Settings -> Agents / Dev -> API Key**, copy it.
4. Open `pipeline\.env` in Notepad and paste it after `POSTIZ_API_KEY=`. Save.
5. Refresh http://localhost:8800. The top-left pill should say **Publisher · 0 channels**.

## Step 7. Connect channels and make lanes

Follow **`SETUP-YOUTUBE.md`** from section 1. Each person should use **their own Google Cloud project and credentials**
(it is free). Sharing one person's client secret works technically, but then both setups depend on one Google account.

## Moving your existing setup instead of starting fresh

Copying the whole project folder to another PC is **not** enough on its own: the `.venv` folder only works at the exact
same path, and the publisher's accounts live inside Docker. On the new PC, run steps 1 to 6 and reconnect channels.
Your lanes can be copied: bring `data\lanes.json` across (channel IDs will differ, so re-pick the channel on each lane).
