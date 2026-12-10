@echo off
rem Double-click to start Docker, the publisher service and the Clipdeck app.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
rem Keep the window open only if something went wrong, so the message can be read.
if errorlevel 1 pause
