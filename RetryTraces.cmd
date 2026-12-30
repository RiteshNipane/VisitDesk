@echo off
cd /d "%~dp0"
echo Select the host in your LangSmith browser address bar.
echo 1. smith.langchain.com
echo 2. apac.smith.langchain.com
echo 3. eu.smith.langchain.com
echo 4. aws.smith.langchain.com
echo 5. azure.smith.langchain.com
choice /C 12345 /N /M "Host number: "
set "choice_id=%errorlevel%"
if "%choice_id%"=="1" python check_connected.py traces --region us
if "%choice_id%"=="2" python check_connected.py traces --region apac
if "%choice_id%"=="3" python check_connected.py traces --region eu
if "%choice_id%"=="4" python check_connected.py traces --region aws
if "%choice_id%"=="5" python check_connected.py traces --region azure
pause
