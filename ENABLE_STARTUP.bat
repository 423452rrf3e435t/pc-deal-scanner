@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
  echo ERROR: Could not change to the project folder: "%~dp0"
  pause
  exit /b 1
)
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo ERROR: Run INSTALL.bat before enabling automatic startup.
  pause
  exit /b 1
)
schtasks /Create /SC ONLOGON /TN "PC Deal Scanner Watch" /TR "\"%~dp0WATCH.bat\"" /F /RL LIMITED
if errorlevel 1 (
  echo ERROR: Could not register the current-user startup task.
  echo No administrator rights should be needed; verify Task Scheduler is available.
  pause
  exit /b 1
)
echo Watch mode will start at your next Windows sign-in.
echo Use DISABLE_STARTUP.bat to remove this optional task.
pause
