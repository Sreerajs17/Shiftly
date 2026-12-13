@echo off
rem Build the web app and serve it on http://localhost:8000
rem Use "run.bat phone" to also allow phones on the same Wi-Fi
setlocal
cd /d "%~dp0"
where npm >nul 2>nul || (echo Node.js is missing. Run: winget install OpenJS.NodeJS.LTS  then restart VS Code. & exit /b 1)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv 2>nul
if not exist .venv\Scripts\python.exe python -m venv .venv
if not exist .venv\Scripts\python.exe (echo Python is missing. Run: winget install Python.Python.3.13  then restart VS Code. & exit /b 1)
.venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info < (3, 10))" || (echo Python 3.10 or newer is needed. Delete the .venv folder after installing it. & exit /b 1)
.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt || exit /b 1
rem Some Windows machines block SQLAlchemy's compiled files: use its plain-Python build there
.venv\Scripts\python.exe -c "import sqlalchemy" >nul 2>nul && goto web
echo Switching to the plain-Python build of SQLAlchemy
.venv\Scripts\python.exe -m pip download -q sqlalchemy --no-deps --only-binary=:all: --platform any -d .wheels || exit /b 1
for %%f in (.wheels\*.whl) do .venv\Scripts\python.exe -m pip install -q --force-reinstall --no-deps "%%f" || exit /b 1
.venv\Scripts\python.exe -c "import sqlalchemy" || exit /b 1
:web
pushd web
call npm install --silent || exit /b 1
call npm run build || exit /b 1
popd
rem Tools for the code and security checks. The app still works if this fails.
.venv\Scripts\python.exe -m pip install -q -r backend\requirements-dev.txt || echo Could not install the check tools.
rem Fresh demo data on every start. Delete the next line to keep your changes.
set RESET_DEMO=1
rem Starts MongoDB and Kafka if installed, then the app, then opens the browser
.venv\Scripts\python.exe scripts\start.py %1
