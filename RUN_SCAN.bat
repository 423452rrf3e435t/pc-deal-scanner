@echo off
cd /d "%~dp0"
py -3 main.py
echo.
echo Report: output\latest.html
start "" "%~dp0output\latest.html"
pause
