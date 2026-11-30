@echo off
REM ==============================================================
REM  GENERATOR - AI Nursery Rhyme Studio  (double-click to start)
REM ==============================================================
cd /d "%~dp0"
title GENERATOR - AI Nursery Rhyme Studio
if not exist ".venv\Scripts\python.exe" (
  echo First start: setting up GENERATOR...
  call "%~dp0scripts\setup.bat"
  if errorlevel 1 (
    echo Setup failed. See the messages above.
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m app.main %*
if errorlevel 1 pause
