@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m brain.model_settings --open
if errorlevel 1 pause
