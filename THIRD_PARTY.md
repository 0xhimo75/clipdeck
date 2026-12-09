# Third-party components

Clipdeck is licensed under the PolyForm Noncommercial License 1.0.0 (see `LICENSE`). It orchestrates the open-source projects below, which keep their own, different licences.
They are not included in this repository; you install them separately.

| Component | Role | Licence | Source |
|---|---|---|---|
| yt-dlp | Downloader | Unlicense (public domain) | https://github.com/yt-dlp/yt-dlp |
| ClipsAI | Clip finder and cutter | MIT, Copyright (c) 2023 Clips AI, Inc. | https://github.com/ClipsAI/clipsai |
| whisperX | Transcription used by the clip finder | BSD 2-Clause, Copyright (c) 2024 Max Bain | https://github.com/m-bain/whisperX |
| Postiz | Publisher (runs in Docker, used unmodified) | AGPL-3.0 | https://github.com/gitroomhq/postiz-app |

Postiz is run as its own service through `postiz/docker-compose.yml` and is not modified or redistributed here.

## Install

`setup.ps1` does all of this automatically. The manual equivalent, cloning the components at the commits this project was
tested with (the Postiz clone is only for reading its source; Postiz itself runs from its Docker image):

```powershell
git clone https://github.com/yt-dlp/yt-dlp repos/yt-dlp;            git -C repos/yt-dlp checkout da452a5
git clone https://github.com/ClipsAI/clipsai repos/clipsai;         git -C repos/clipsai checkout 8e73c8a
git clone https://github.com/gitroomhq/postiz-app repos/postiz-app; git -C repos/postiz-app checkout 6086870
git clone https://github.com/m-bain/whisperX repos/whisperx;        git -C repos/whisperx checkout v3.2.0
py -3.12 -m venv .venv
```

Install into `.venv` from those clones using the versions in `pipeline/requirements.lock.txt` (torch is the `+cu121` build
from PyTorch's index; whisperX is installed with `--no-deps`). The lock file is a snapshot of one working machine, so expect
to adjust it for yours.

Notes:
- ClipsAI is unmaintained (last commit Jan 2024) and only works with the pinned dependency versions. Its `setup.py` omits
  whisperX, which is why that is installed explicitly.
- Install whisperX from the official GitHub tag, not PyPI: the `whisperx==3.1.1` on PyPI was uploaded by an unrelated third
  party and later yanked.
- `libmagic` is missing on Windows, so the pipeline substitutes a stdlib MIME shim rather than installing a DLL bundle.

## Security review (static, 2026-11-28)

No malicious code found in any component (yt-dlp `da452a5`, ClipsAI `8e73c8a`, Postiz `6086870`, whisperX `v3.2.0` `7307306`).
whisperX ships one binary, the VAD checkpoint `whisperx/assets/pytorch_model.bin`; its SHA256 matches the hash pinned in
whisperX's own loader. No install hooks beyond `prisma generate` (Postiz). ClipsAI has no network code; its only `eval()` is
guarded by a 5-name allow-list.

Limits of this review: it does not cover transitive dependencies pulled at install time, the Docker images, or AI models.
