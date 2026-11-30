@echo off
REM Creates the project virtual environment and installs pinned packages.
REM Uses the Python 3.13 launcher; nothing is installed globally.
cd /d "%~dp0.."
where py >nul 2>nul
if %errorlevel%==0 (
  py -3.13 -m venv .venv
) else (
  python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo Could not create the virtual environment. Install Python 3.13 from python.org.
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
echo.
echo Setup complete.
exit /b 0
