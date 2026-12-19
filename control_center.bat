@echo off
setlocal
cd /d "%~dp0"
py.exe -3.11 -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo Python 3.11 with Tcl/Tk is required. Use deploy.cmd or repair Python.
    pause
    exit /b 1
)
start "" pyw.exe -3.11 "%~dp0scripts\control_center.py"
