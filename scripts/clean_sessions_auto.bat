@echo off
py.exe -3.11 "%~dp0clean_sessions_auto.py" %*
if errorlevel 1 echo Session operation failed.
pause
