# Connect your YouTube channels (do this once)

Everything here runs on your own computer. No AI service is involved at any point.

## 0. Start everything

Double-click `Clipdeck.bat` (or run `.\start.ps1`). Wait about two minutes the first time. Your browser opens
http://localhost:8800. The top-left pill should say **Publisher** (not "offline").
Leave the black window open while you work; closing it stops the app.

## 1. Google credentials (about 10 minutes)

Use the Google account that owns your channels. Open each link in order.

1. https://console.cloud.google.com/projectcreate  -> name `clipdeck` -> **Create**.
2. https://console.cloud.google.com/apis/library/youtube.googleapis.com -> check `clipdeck` is selected at the top -> **Enable**.
3. https://console.cloud.google.com/auth/overview -> **Get started**:
   - App name `clipdeck`, your email.
   - Audience: **External**.
   - Contact email: yours. Accept the terms -> **Create**.
4. https://console.cloud.google.com/auth/audience -> **Test users** -> **Add users** -> add the Google email of **every account that owns a channel** -> Save.
5. https://console.cloud.google.com/auth/scopes -> **Add or remove scopes** -> search `youtube.upload` -> tick it -> **Update** -> **Save**.
6. https://console.cloud.google.com/auth/clients -> **Create client**:
   - Application type: **Web application**, name `clipdeck`.
   - **Authorized redirect URIs** -> add exactly: `http://localhost:4007/integrations/social/youtube`
   - **Create**. Copy the **Client ID** and **Client secret**.
7. Open `postiz\.env` in Notepad. Paste the values after the equals signs, no spaces or quotes:
   ```
   YOUTUBE_CLIENT_ID=...
   YOUTUBE_CLIENT_SECRET=...
   ```
   Save. Then in PowerShell:
   ```powershell
   cd postiz
   docker compose up -d
   ```
8. **Stop channels disconnecting every week:** https://console.cloud.google.com/auth/audience -> **Publish app** (set to *In production*).
   Google shows an "unverified app" warning when you sign in; that is normal for your own accounts.

## 2. Connect each channel

1. In Clipdeck click **Manage channels** (top right). First visit: log in to the publisher with the account you created.
2. **Add channel** -> **YouTube** -> in Google's sign-in click **Use another account** if the right one isn't listed -> sign in -> if Google says the app isn't verified: **Advanced** -> **Go to clipdeck (unsafe)** (it's your own app) -> **pick the channel you want** (brand channels are listed separately) -> tick **every** permission box -> **Continue**.
3. Repeat for each channel. Back in Clipdeck the pill shows how many are connected.

## 3. Make a lane and run a safe test

1. Clipdeck -> **+ Add channel lane** -> name it, pick the channel, leave mode on **draft** and visibility on **private** -> Save.
2. Paste a link to a video you own or that is Creative Commons -> **Run lane**.
3. Download -> Find clips -> Queue posts should all turn green. The clips show under **Clips**.
4. Open **Manage channels**: the clips are waiting as drafts. Publish one from there and confirm it appears (private) in YouTube Studio.
5. Only after that works, set a lane to **schedule** or **now**. A "now" lane asks you to confirm before every run.

## Limits you will hit

- Google can keep uploads from a new, unaudited project **private** (search "YouTube API Services audit"). If a Short shows as private in YouTube Studio, flip it to public there. (On the first install they went out public.)
- **Daily upload limit** per Google Cloud project, shared by every channel connected through it. Google's pages disagree on the size (somewhere between about 6 and 100 uploads a day). 2 channels at one Short every 8 hours = 6 a day, which fits either way. The limit resets at midnight US Pacific time (1 pm in Pakistan).
- Unverified-app tokens can still expire; if a channel shows "disconnected", just reconnect it.
- Only post content you own or have permission to use. Re-uploading other people's videos can get your channels struck.

## Optional: vertical 9:16 clips (Shorts, Reels, TikTok)

1. Make a free account at https://huggingface.co, create a **read** token at https://huggingface.co/settings/tokens.
2. Accept the model terms on the `pyannote/segmentation-3.0` and `pyannote/speaker-diarization-3.1` pages.
3. Put the token in `pipeline\.env` as `HF_TOKEN=...`, then tick **vertical** on a lane. The first run downloads models.

## Optional: Instagram and TikTok

Each needs its own developer app (Meta for Instagram, TikTok for Developers) with credentials in `postiz\.env`.
The variable names are in the publisher's documentation: https://docs.postiz.com/providers

## Safety housekeeping

- **Rotate the publisher API key** (it was shared in a chat earlier): publisher Settings -> Agents / Dev -> regenerate,
  then paste the new key into `pipeline\.env` as `POSTIZ_API_KEY`.
- Never commit `.env` files. They are git-ignored; keep it that way.
- To back up your accounts and channel logins, copy the `D:\DockerWSL` folder while Docker Desktop is closed.

## If something breaks

| Symptom | Fix |
|---|---|
| Pill says "Publisher offline" | Wait two minutes after start. If still offline: open Docker Desktop, then run `cd postiz; docker compose up -d` again. |
| `start.ps1` says Docker did not start | Open Docker Desktop manually, wait for "Engine running", run it again. |
| A lane shows an error | Click **Log** on that lane to see the raw output. |
| Out of GPU memory | Edit the lane and set transcription quality to `small` or `base`. |
| Download fails | The downloader needs updating: `.\.venv\Scripts\python.exe -m pip install -U .\repos\yt-dlp` after `git -C repos/yt-dlp pull`. |
