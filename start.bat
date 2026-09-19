@echo off
REM Prefer Windows Terminal for Pi's regular TUI and native mouse selection.
if defined WT_SESSION goto run_launcher
if /i "%~1"=="--terminal-host" goto run_launcher
where.exe wt.exe >nul 2>&1
if not errorlevel 1 (
    REM Append a dot so the quoted directory does not end in a backslash;
    REM Windows Terminal otherwise treats the closing quote as escaped.
    start "" wt.exe -w 0 new-tab --title PiHarness --startingDirectory "%~dp0." cmd.exe /d /k call "%~sf0" --terminal-host
    exit /b 0
)

:run_launcher
title PiHarness Bonsai launcher
setlocal EnableExtensions
cd /d "%~dp0"
py.exe -3.11 --version >nul 2>&1
if errorlevel 1 call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 goto failed

REM Choose a GGUF model, optional matching vision projector, and one of four interfaces.
py.exe -3.11 "%~dp0scripts\launch.py"

if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo ERROR: Launcher failed.
pause
exit /b 1
