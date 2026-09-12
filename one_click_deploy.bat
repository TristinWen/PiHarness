@echo off
title qwenharness one-click deployment
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 (
  echo.
  echo ERROR: One-click deployment failed. Check .local\logs for details.
  pause
  exit /b 1
)

echo.
echo Deployment complete. Choose a model; press Enter at the launch menu for the default OpenCode Agent Web UI.
py.exe -3.11 "%~dp0scripts\launch.py"
if errorlevel 1 pause
exit /b %errorlevel%
