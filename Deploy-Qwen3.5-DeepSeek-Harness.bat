@echo off
setlocal
chcp 65001 >nul
title Qwen3.5 Vision Local Deployment
cd /d "%~dp0"

rem Prefer self-contained resources copied or installed below this repository.
if exist "%~dp0.local\llama.cpp\llama-server.exe" (
  set "LLAMA_SERVER_EXE=%~dp0.local\llama.cpp\llama-server.exe"
)
if exist "%~dp0.local\open-webui-venv\Scripts\python.exe" (
  set "OPEN_WEBUI_PYTHON=%~dp0.local\open-webui-venv\Scripts\python.exe"
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-Qwen3.5-DeepSeek-Harness.ps1"
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" (
  echo.
  echo Deployment failed. See .local\logs for details.
  pause
)
exit /b %RESULT%
