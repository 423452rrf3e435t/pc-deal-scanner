@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
  echo ERROR: Could not change to the project folder: "%~dp0"
  pause
  exit /b 1
)
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
) else (
  py -3 "%~dp0main.py"
)
set "SCAN_EXIT=%ERRORLEVEL%"
echo.
if exist "%~dp0output\latest.html" (
  echo Report: "%~dp0output\latest.html"
  start "" "%~dp0output\latest.html"
) else (
  echo ERROR: The scan did not create output\latest.html.
  if not "%SCAN_EXIT%"=="0" echo Scanner exited with code %SCAN_EXIT%.
)
pause
exit /b %SCAN_EXIT%
