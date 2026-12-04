# One-click start: Docker engine -> Postiz stack -> Clipdeck API/UI on http://localhost:8800
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$env:PATH += ";$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"
$env:TEMP = "$root\.cache\tmp"; $env:TMP = $env:TEMP; $env:HF_HOME = "$root\.cache\hf"
New-Item -ItemType Directory -Force "$root\.cache\tmp" | Out-Null

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Starting Docker Desktop..."
    Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
    for ($i = 0; $i -lt 60; $i++) { Start-Sleep 3; docker info *> $null; if ($LASTEXITCODE -eq 0) { break } }
    if ($LASTEXITCODE -ne 0) { throw "Docker did not start. Open Docker Desktop manually and re-run." }
}

Write-Host "Starting Postiz..."
Push-Location "$root\postiz"
docker compose up -d
# One of its services can exit if it starts before its database is ready; a second pass starts anything that stopped.
Start-Sleep 25; docker compose up -d
Pop-Location

Write-Host "Starting Clipdeck on http://localhost:8800 (Ctrl+C to stop)"
Start-Job { Start-Sleep 4; Start-Process "http://localhost:8800" } | Out-Null
& "$root\.venv\Scripts\python.exe" -m uvicorn app:app --app-dir "$root\server" --host 127.0.0.1 --port 8800
