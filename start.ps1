# One-click start: Docker engine -> publisher stack -> Clipdeck API/UI on http://localhost:8800
# -Auto: used by the sign-in shortcut (autostart.ps1): no browser tab, keeps going even if Docker is slow.
param([switch]$Auto)
$root = $PSScriptRoot

# Already running (for example started at sign-in)? Just open it.
try {
    Invoke-WebRequest "http://127.0.0.1:8800/api/state" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop | Out-Null
    Write-Host "Clipdeck is already running (minimized in the taskbar). Opening it in your browser."
    if (-not $Auto) { Start-Process "http://localhost:8800" }
    exit 0
} catch { }
$env:PATH += ";$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"
$env:TEMP = "$root\.cache\tmp"; $env:TMP = $env:TEMP; $env:HF_HOME = "$root\.cache\hf"
New-Item -ItemType Directory -Force "$root\.cache\tmp" | Out-Null

# Run through cmd so Docker's "engine not running" message is not treated as a PowerShell error.
function Test-Docker { cmd /c "docker info >nul 2>&1"; return ($LASTEXITCODE -eq 0) }

if (-not (Test-Docker)) {
    Write-Host "Starting Docker Desktop (this can take a minute or two)..."
    Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
    $up = $false
    for ($i = 0; $i -lt 60 -and -not $up; $i++) { Start-Sleep 3; $up = Test-Docker }
    if (-not $up -and -not $Auto) { Write-Host "Docker did not start. Open Docker Desktop manually, wait for 'Engine running', then run this again." -ForegroundColor Red; exit 1 }
    if (-not $up) { Write-Host "Docker is slow to start; Clipdeck starts anyway and keeps retrying." -ForegroundColor Yellow }
}

Write-Host "Starting the publisher..."
Push-Location "$root\postiz"
cmd /c "docker compose up -d 2>&1"
Pop-Location

# The publisher can start before its workflow service is ready and then keep answering 502.
# Wait for it; if it still is not answering, restart it once (that fixes it every time).
function Wait-Publisher([int]$seconds) {
    for ($t = 0; $t -lt $seconds; $t += 5) {
        try { Invoke-WebRequest "http://localhost:4007/api/public/v1/integrations" -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop | Out-Null; return $true }
        catch { if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 401) { return $true } }
        Start-Sleep 5
    }
    return $false
}
Write-Host "Waiting for the publisher..."
if (-not (Wait-Publisher 90)) {
    Write-Host "Restarting the publisher once..."
    cmd /c "docker restart postiz 2>&1" | Out-Null
    if (-not (Wait-Publisher 150)) { Write-Host "The publisher is still not answering. Clipdeck will start anyway; it will say 'Publisher offline' until it is up." -ForegroundColor Yellow }
}

Write-Host "Starting Clipdeck on http://localhost:8800 (close this window or press Ctrl+C to stop the app)"
if (-not $Auto) { Start-Job { Start-Sleep 4; Start-Process "http://localhost:8800" } | Out-Null }
# --no-access-log: the open Clipdeck page asks for its status every few seconds; don't print each request.
& "$root\.venv\Scripts\python.exe" -m uvicorn app:app --app-dir "$root\server" --host 127.0.0.1 --port 8800 --no-access-log
