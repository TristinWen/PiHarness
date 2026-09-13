@echo off
REM Pi Agent Session Auto-Cleanup for Windows
REM This script resolves the project root from its own location.

echo ========================================
echo Pi Agent Session Auto-Cleanup
echo ========================================
echo.

REM Run Python cleanup script
py.exe -3.11 "%~dp0clean_sessions_auto.py"

echo.
echo ========================================
echo Cleanup complete!
echo ========================================
pause
