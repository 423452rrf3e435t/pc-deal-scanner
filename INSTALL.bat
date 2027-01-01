@echo off
cd /d "%~dp0"
py -3 -m pip install --upgrade pip
py -3 -m pip install -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Check that Python 3.11+ is installed and on PATH.
  pause
  exit /b 1
)
if not exist output mkdir output
if not exist data mkdir data
echo Installation complete.
pause
