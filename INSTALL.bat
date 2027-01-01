@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
  echo ERROR: Could not change to the project folder: "%~dp0"
  pause
  exit /b 1
)
py -3 --version >nul 2>&1
if errorlevel 1 (
  echo ERROR: Python 3.11 or newer was not found. Install Python and enable "Add Python to PATH".
  echo Download: https://www.python.org/downloads/
  pause
  exit /b 1
)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo ERROR: Python 3.11 or newer is required.
  pause
  exit /b 1
)
py -3 -m venv "%~dp0.venv"
if errorlevel 1 (
  echo ERROR: Could not create the local Python environment.
  echo Check that Python 3.11+ and the venv module are installed.
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
  echo ERROR: Could not prepare pip in the local environment.
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
  echo ERROR: Dependency installation failed. Check your internet connection and pip setup.
  pause
  exit /b 1
)
if not exist "%~dp0output" mkdir "%~dp0output"
if not exist "%~dp0data" mkdir "%~dp0data"
if errorlevel 1 (
  echo ERROR: Could not create the output and data folders.
  pause
  exit /b 1
)
echo Installation completed successfully in "%~dp0".
pause
