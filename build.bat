@echo off
rem Promilia Maps Tracker - portable exe build (pip install pyinstaller)
rem --uac-admin: asks for admin rights on start (the game runs as admin, so reading needs it)
cd /d "%~dp0"
rem Shared files (gui.py, diag.py, updater.py, relay.py) must match promilia-tracker-common (2026-11-27)
if exist "..\promilia-tracker-sync.py" (python "..\promilia-tracker-sync.py" --check || (echo Shared files differ - run promilia-tracker-sync.py first. & pause & exit /b 1))
python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name PromiliaTracker_memory --icon assets\tracker.ico ^
  --add-data "assets\tracker.ico;assets" ^
  --add-data "assets\PretendardVariable.ttf;assets" --add-data "assets\OFL.txt;assets" ^
  --exclude-module matplotlib --exclude-module PIL --exclude-module pandas ^
  tracker.py
if errorlevel 1 goto :end
rem SHA-256 for the GitHub release (the updater checks it; GitHub also shows it per asset)
powershell -NoProfile -Command "$h=(Get-FileHash 'dist\PromiliaTracker_memory.exe' -Algorithm SHA256).Hash.ToLower(); Set-Content -Path 'dist\PromiliaTracker_memory.exe.sha256' -Value ($h+'  PromiliaTracker_memory.exe') -NoNewline -Encoding ascii; Write-Host ('SHA-256: '+$h)"
echo.
echo Done: dist\PromiliaTracker_memory.exe  +  dist\PromiliaTracker_memory.exe.sha256
echo Upload BOTH files to a new GitHub release (tag = v + VER in tracker.py, repo azprguide/promilia-tracker-memory).
:end
pause