@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -B -m tools.connect_opencode
pause
