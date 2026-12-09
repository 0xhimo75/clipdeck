# One-time installer for a new Windows PC.  Run from the project folder:
#     powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Add -InstallPrereqs to let it install Python, Git, ffmpeg and Node through winget (you will get admin prompts).
param([switch]$InstallPrereqs)

$root = $PSScriptRoot
Set-Location $root
$ErrorActionPreference = "Continue"
function Say($m)  { Write-Host "`n== $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "   OK   $m" -ForegroundColor Green }
function Warn($m) { Write-Host "   WARN $m" -ForegroundColor Yellow }
function Bad($m)  { Write-Host "   FAIL $m" -ForegroundColor Red }
function Has($c)  { return [bool](Get-Command $c -ErrorAction SilentlyContinue) }

# Keep downloads and temp files inside the project folder (the C: drive is often small).
if (-not $env:PIP_CACHE_DIR) { $env:PIP_CACHE_DIR = "$root\.cache\pip" }
New-Item -ItemType Directory -Force "$root\.cache\tmp", $env:PIP_CACHE_DIR | Out-Null
$env:TEMP = "$root\.cache\tmp"; $env:TMP = $env:TEMP

# ---------------------------------------------------------------- 1. prerequisites
Say "1/5  Checking what is installed"
$py312 = $false
if (Has "py") { cmd /c "py -3.12 --version >nul 2>&1"; $py312 = ($LASTEXITCODE -eq 0) }
$need = @()
if ($py312)           { Ok "Python 3.12" }       else { Bad "Python 3.12 missing"; $need += @{n="Python 3.12"; id="Python.Python.3.12"} }
if (Has "git")        { Ok "Git" }               else { Bad "Git missing";         $need += @{n="Git"; id="Git.Git"} }
if (Has "ffmpeg")     { Ok "ffmpeg" }            else { Bad "ffmpeg missing";      $need += @{n="ffmpeg"; id="Gyan.FFmpeg"} }
if (Has "node")       { Ok "Node.js" }           else { Bad "Node.js missing";     $need += @{n="Node.js"; id="OpenJS.NodeJS.LTS"} }
if (Has "nvidia-smi") { Ok "NVIDIA GPU driver found" } else { Warn "No NVIDIA GPU driver found. It will still work on the CPU, but slowly; use the 'tiny' or 'base' transcription quality." }
$dockerExe = "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
if ((Has "docker") -or (Test-Path $dockerExe)) { Ok "Docker Desktop" } else { Warn "Docker Desktop not found. It is needed for the publisher. See INSTALL-NEW-PC.md, step 2." }

if ($need.Count -gt 0) {
    if ($InstallPrereqs -and (Has "winget")) {
        foreach ($p in $need) { Say "Installing $($p.n)"; winget install --id $p.id -e --accept-package-agreements --accept-source-agreements }
        Write-Host "`nInstalled. CLOSE this window, open a NEW PowerShell window, and run setup.ps1 again so the new programs are found." -ForegroundColor Yellow
        exit 0
    }
    Write-Host "`nInstall the missing items, then run this script again. Easiest: run it with -InstallPrereqs, or paste these one by one:" -ForegroundColor Yellow
    foreach ($p in $need) { Write-Host "    winget install --id $($p.id) -e" }
    exit 1
}

# ---------------------------------------------------------------- 2. the three tools, at the tested versions
Say "2/5  Getting the three tools at the tested versions"
# (The publisher runs from its Docker image, so its source code is not needed here.)
# Exact commits that were security-reviewed (whisperX = tag v3.2.0). Only that one commit is downloaded.
$repos = @(
    @{dir="yt-dlp";   url="https://github.com/yt-dlp/yt-dlp";   sha="da452a569fb3d04091468d920f9b9e68512e0373"},
    @{dir="clipsai";  url="https://github.com/ClipsAI/clipsai"; sha="8e73c8adc112c745b84ec240f11a91457bfd3141"},
    @{dir="whisperx"; url="https://github.com/m-bain/whisperX"; sha="7307306a9d8dd0d261e588cc933322454f853853"}
)
New-Item -ItemType Directory -Force "$root\repos" | Out-Null
foreach ($r in $repos) {
    $d = "$root\repos\$($r.dir)"
    if (-not (Test-Path "$d\.git")) { git init --quiet $d; git -C $d remote add origin $r.url }
    if ((git -C $d rev-parse HEAD 2>$null) -ne $r.sha) {
        git -C $d fetch --quiet --depth 1 origin $r.sha
        git -C $d checkout --quiet --force FETCH_HEAD
    }
    if ((git -C $d rev-parse HEAD 2>$null) -eq $r.sha) { Ok "$($r.dir) at $($r.sha.Substring(0,7)) (verified)" }
    else { Bad "$($r.dir): could not get commit $($r.sha.Substring(0,7)). Check the internet connection and run again."; exit 1 }
}

# ---------------------------------------------------------------- 3. python environment
Say "3/5  Building the Python environment (large download the first time, about 3 GB)"
if (-not (Test-Path "$root\.venv\Scripts\python.exe")) { py -3.12 -m venv "$root\.venv" }
$py = "$root\.venv\Scripts\python.exe"
& $py -m pip install --quiet --upgrade pip
# --no-deps: install the frozen list exactly. It contains two known, harmless version mismatches (av, tokenizers under
# faster-whisper) that the working setup has always had; letting pip re-resolve would refuse them.
& $py -m pip install --no-deps -r "$root\pipeline\requirements.lock.txt" --extra-index-url https://download.pytorch.org/whl/cu121
if ($LASTEXITCODE -ne 0) { Bad "Installing the dependency list failed (see the messages above)."; exit 1 }
& $py -m pip install --no-deps "$root\repos\yt-dlp" "$root\repos\clipsai"
if ($LASTEXITCODE -ne 0) { Bad "Installing the downloader / clip finder failed (see the messages above)."; exit 1 }
# whisperX's setup.py needs pkg_resources, which the newest setuptools removed, so build it with the pinned one.
& $py -m pip install --no-deps --no-build-isolation "$root\repos\whisperx"
if ($LASTEXITCODE -ne 0) { Bad "Installing the transcriber failed (see the messages above)."; exit 1 }
Ok "Python environment ready"

# ---------------------------------------------------------------- 4. settings files
Say "4/5  Creating settings files"
foreach ($f in @("pipeline\.env", "postiz\.env")) {
    if (-not (Test-Path "$root\$f")) { Copy-Item "$root\$f.example" "$root\$f"; Ok "created $f" } else { Ok "$f already exists, left as is" }
}
New-Item -ItemType Directory -Force "$root\data", "$root\downloads", "$root\clips" | Out-Null

# ---------------------------------------------------------------- 5. self-test
Say "5/5  Self-test"
# Load the tools the same way the app does (pipeline.py swaps in a stand-in for libmagic, which Windows lacks).
$test = "import sys; sys.path.insert(0, r'$root\pipeline'); import pipeline; pipeline._ensure_magic(); import yt_dlp, clipsai, whisperx, torch, fastapi, uvicorn; print('imports ok; GPU available:', torch.cuda.is_available())"
& $py -I -W ignore -c $test
if ($LASTEXITCODE -eq 0) { Ok "All tools load" } else { Bad "A tool failed to load; read the error above."; exit 1 }
& $py "$root\pipeline\pipeline.py" --help *> $null
if ($LASTEXITCODE -eq 0) { Ok "Pipeline script runs" } else { Bad "Pipeline script failed to start."; exit 1 }

Write-Host "`nDone. Next: open INSTALL-NEW-PC.md and continue at step 3 (start the app and connect channels)." -ForegroundColor Green
