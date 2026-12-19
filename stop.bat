@echo off
title PiHarness stop all services
setlocal EnableExtensions
cd /d "%~dp0"
echo Stopping Pi Web, chat proxies, and llama-server...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\service.ps1" -Stop
if errorlevel 1 (
  echo.
  echo Some ports belonged to other programs and were left untouched.
  pause
  exit /b 1
)
echo All PiHarness services are stopped.
powershell.exe -NoProfile -Command "Start-Sleep -Seconds 2"
exit /b 0
