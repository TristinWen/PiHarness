@echo off
setlocal
chcp 65001 >nul
title Qwen3.5 Vision Local Deployment
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-Qwen3.5-DeepSeek-Harness.ps1"
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" (
  echo.
  echo Deployment failed. See .local\logs for details.
  pause
)
exit /b %RESULT%
