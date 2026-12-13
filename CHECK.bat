@echo off
rem Automated tests, code review and security scans. Results go to the reports folder.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run START.bat once first, then run this again. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt -r backend\requirements-dev.txt
.venv\Scripts\python.exe scripts\check.py
pause
