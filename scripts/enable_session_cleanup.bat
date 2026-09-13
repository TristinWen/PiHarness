@echo off
REM Enable session cleanup on Pi Agent launch
REM Add this line to your Pi Agent startup script or batch file:
REM call "D:/Softwares/QwenHarness/scripts/enable_session_cleanup.bat"

echo ========================================
REM This script runs automatically on Pi Agent launch
echo Session cleanup enabled!
echo ========================================
echo.
echo Pi Agent will automatically clean old sessions on startup.
echo.
echo To enable automatic cleanup, add this to your startup:
echo   call "D:/Softwares/QwenHarness/scripts/enable_session_cleanup.bat"
echo.
echo Or manually run:
echo   "D:/Softwares/QwenHarness/scripts/clean_sessions_auto.bat"
echo ========================================
pause
