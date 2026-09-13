@echo off
title QwenHarness Pi Web installer
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo Installing the Pi Web beta package into the current project-local Pi Agent...
echo This uses the npm China mirror first and falls back to the official registry.
echo Pi Web listens on 127.0.0.1:31415 and does not load another AI model.
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_pi_web.ps1"
set "exit_code=%errorlevel%"
echo.
if "%exit_code%"=="0" (
  echo PI_WEB_READY - Run start.bat and choose Pi Agent Web UI.
) else (
  echo Pi Web installation failed with error %exit_code%.
  echo Run this BAT again to retry; npm will reuse its cache.
)
pause
exit /b %exit_code%
