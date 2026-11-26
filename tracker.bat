@echo off
rem 프로밀리아 가이드 위치 트래커 ? 관리자 권한으로 다시 실행(게임이 관리자 권한이라 일반 권한으로는 메모리를 읽을 수 없음)
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'" & exit /b)
cd /d "%~dp0"
python tracker.py
pause
