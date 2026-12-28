@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m scripts.mic_check --wake --seconds 12
pause
