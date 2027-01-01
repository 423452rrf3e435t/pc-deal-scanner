@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
  echo ERROR: Could not change to the project folder: "%~dp0"
  pause
  exit /b 1
)
if not exist "%~dp0data" mkdir "%~dp0data"
if errorlevel 1 (
  echo ERROR: Could not create the data folder.
  pause
  exit /b 1
)
type nul > "%~dp0data\stop.request"
if errorlevel 1 (
  echo ERROR: Could not request a graceful stop.
  pause
  exit /b 1
)
echo Stop requested. Watch mode exits after the current scan or sleep interval.
pause
