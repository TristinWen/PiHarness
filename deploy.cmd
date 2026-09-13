@echo off
title qwenharness one-click deployment
setlocal EnableExtensions
cd /d "%~dp0"

py.exe -3.11 --version >nul 2>&1
if errorlevel 1 goto install_python
goto run_restore

:install_python
echo Python 3.11 is missing. Installing it with winget...
where.exe winget.exe >nul 2>&1
if errorlevel 1 goto no_winget
winget.exe install --id Python.Python.3.11 --exact --accept-package-agreements --accept-source-agreements --silent
if errorlevel 1 goto python_failed
py.exe -3.11 --version >nul 2>&1
if errorlevel 1 goto python_failed

:run_restore
echo Deploying QwenHarness local model runtime...
py.exe -3.11 "%~dp0restore.py"
if errorlevel 1 goto restore_failed
echo.
echo Deployment completed successfully.
if /i not "%~1"=="--no-pause" pause
exit /b 0

:no_winget
echo ERROR: winget is unavailable. Install Python 3.11 x64 with Python Launcher first.
goto failed

:python_failed
echo ERROR: Python 3.11 installation failed.
goto failed

:restore_failed
echo ERROR: Deployment failed. Check .local\logs for details.

:failed
if /i not "%~1"=="--no-pause" pause
exit /b 1
