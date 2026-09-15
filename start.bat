@echo off
REM Pi's fullscreen TUI needs an accurate viewport height.  Legacy ConHost on
REM Windows 10 can report stale dimensions and shrink the editor behind the
REM embedded "Working" status.  Prefer Windows Terminal when it is available.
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
title PiHarness model launcher
setlocal EnableExtensions
cd /d "%~dp0"
py.exe -3.11 --version >nul 2>&1
if errorlevel 1 call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 goto failed

REM The main launcher cleans old Pi sessions before showing its selectors.
py.exe -3.11 "%~dp0scripts\launch.py"

if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo ERROR: Launcher failed.
pause
exit /b 1
