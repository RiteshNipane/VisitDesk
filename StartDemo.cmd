@echo off
cd /d "%~dp0"
echo VisitDesk will be available at http://127.0.0.1:5050
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" check_connected.py web
) else (
  python check_connected.py web
)
if errorlevel 1 pause
