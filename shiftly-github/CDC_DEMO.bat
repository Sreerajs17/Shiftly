@echo off
rem Run this while the app is open and a manager is signed in.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\cdc_demo.py
pause
