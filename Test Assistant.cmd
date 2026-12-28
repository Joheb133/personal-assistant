@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m scripts.simulate %*
if "%~1"=="" pause
