@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m scripts.practice
if errorlevel 1 pause
