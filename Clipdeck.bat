@echo off
rem Double-click to start Docker, the publisher service and the Clipdeck app.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
pause
