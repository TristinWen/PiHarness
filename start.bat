@echo off
title qwenharness model launcher
setlocal EnableExtensions
cd /d "%~dp0"
py.exe -3.11 --version >nul 2>&1
if errorlevel 1 call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 goto failed

REM Run Pi Agent with automatic session cleanup
py.exe -3.11 "%~dp0scripts\launch_with_cleanup.py"

if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo ERROR: Launcher failed.
pause
exit /b 1
