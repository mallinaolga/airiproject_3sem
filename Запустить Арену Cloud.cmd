@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -B run_arena.py --cloud-queue
if errorlevel 1 pause
