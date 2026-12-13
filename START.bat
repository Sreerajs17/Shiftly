@echo off
rem Double-click this file: installs Node.js and Python if missing, then runs the app
cd /d "%~dp0"
set NEW=
where npm >nul 2>nul && goto python
winget install -e --id OpenJS.NodeJS.LTS
set NEW=1
:python
py -3 --version >nul 2>nul && goto installed
python --version >nul 2>nul && goto installed
winget install -e --id Python.Python.3.13
set NEW=1
:installed
if not defined NEW goto run
echo.
echo Installed. Close this window, then double-click START.bat again.
pause
exit /b
:run
call run.bat
pause
