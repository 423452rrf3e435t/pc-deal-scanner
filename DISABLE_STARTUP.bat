@echo off
setlocal
schtasks /Delete /TN "PC Deal Scanner Watch" /F
if errorlevel 1 (
  echo ERROR: The PC Deal Scanner startup task could not be removed.
  pause
  exit /b 1
)
echo Automatic startup has been disabled.
pause
