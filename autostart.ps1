# Start Clipdeck by itself when you sign in to Windows (a minimized window in the taskbar).
# Queued Shorts then go out after a restart without you opening anything.
#   Turn on:   powershell -ExecutionPolicy Bypass -File autostart.ps1
#   Turn off:  powershell -ExecutionPolicy Bypass -File autostart.ps1 -Off
param([switch]$Off)
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "Clipdeck.lnk"
if ($Off) {
    Remove-Item $lnk -ErrorAction SilentlyContinue
    Write-Host "Clipdeck will no longer start at sign-in."
    exit 0
}
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = (Get-Command powershell.exe).Source
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\start.ps1`" -Auto"
$s.WorkingDirectory = $PSScriptRoot
$s.WindowStyle = 7   # minimized
$s.Description = "Start Clipdeck (posts queued Shorts)"
$s.Save()
Write-Host "Clipdeck will start at sign-in (minimized in the taskbar). Turn off: autostart.ps1 -Off"
