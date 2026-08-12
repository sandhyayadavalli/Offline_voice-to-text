@echo off
rem UTF-8 console, otherwise device names like "Intel(R)" print as garbage
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" recorder_app.py
pause
