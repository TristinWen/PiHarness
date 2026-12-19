@echo off
setlocal
cd /d "%~dp0"
py.exe -3.11 scripts\doctor.py %*
set "status=%errorlevel%"
pause
exit /b %status%
