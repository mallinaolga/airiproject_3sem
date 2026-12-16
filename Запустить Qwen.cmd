@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -B run_qwen.py
set "rc=%errorlevel%"
pause
exit /b %rc%
