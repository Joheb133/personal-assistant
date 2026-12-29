@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m brain.desktop --worker
if errorlevel 1 pause
