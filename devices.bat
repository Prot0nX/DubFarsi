@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe dubber.py --list-devices
pause
