@echo off
rem Promilia Maps Tracker - portable exe build (pip install pyinstaller)
rem --uac-admin: asks for admin rights on start (the game runs as admin, so reading needs it)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name PromiliaTracker --icon assets\tracker.ico ^
  --add-data "assets\tracker.ico;assets" ^
  --exclude-module matplotlib --exclude-module PIL --exclude-module pandas ^
  tracker.py
if errorlevel 1 goto :end
rem SHA-256 for the GitHub release (the updater checks it; GitHub also shows it per asset)
powershell -NoProfile -Command "$h=(Get-FileHash 'dist\PromiliaTracker.exe' -Algorithm SHA256).Hash.ToLower(); Set-Content -Path 'dist\PromiliaTracker.exe.sha256' -Value ($h+'  PromiliaTracker.exe') -NoNewline -Encoding ascii; Write-Host ('SHA-256: '+$h)"
echo.
echo Done: dist\PromiliaTracker.exe  +  dist\PromiliaTracker.exe.sha256
echo Upload BOTH files to a new GitHub release (tag = v + VER in tracker.py).
:end
pause