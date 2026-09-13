@echo off
title QwenHarness Pi Agent installer
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo Installing Pi Agent into .local\pi ...
echo The installer shows npm progress, tries the China mirror first, and falls back to npmjs.org.
echo It does not install pi-web and does not change your global PATH.
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_pi.ps1"
set "exit_code=%errorlevel%"
echo.
if "%exit_code%"=="0" (
  echo PI_AGENT_READY - Run start.bat and choose Pi Agent.
) else (
  echo Pi installation failed with error %exit_code%.
  echo Run this BAT again to resume/retry.
)
pause
exit /b %exit_code%
