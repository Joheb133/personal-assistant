@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m brain.desktop --worker --workspace
if errorlevel 1 pause
