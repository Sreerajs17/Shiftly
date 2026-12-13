@echo off
rem Adds real MongoDB and Kafka. Asks before downloading anything.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run START.bat once first, then run this again. & pause & exit /b 1)
.venv\Scripts\python.exe scripts\install_services.py
pause
