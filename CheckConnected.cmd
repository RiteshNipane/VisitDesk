@echo off
cd /d "%~dp0"
python check_connected.py
if errorlevel 1 echo One or more checks need attention. See the output above.
pause
