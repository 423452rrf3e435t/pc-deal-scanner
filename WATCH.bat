@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
  echo ERROR: Could not change to the project folder: "%~dp0"
  pause
  exit /b 1
)
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0main.py" --watch
) else (
  py -3 "%~dp0main.py" --watch
)
if errorlevel 1 (
  echo ERROR: Watch mode stopped with an error.
  pause
  exit /b 1
)
exit /b 0
