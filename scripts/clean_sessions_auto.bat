@echo off
REM Pi Agent Session Auto-Cleanup for Windows
REM 自动清理旧会话批处理文件

echo ========================================
echo Pi Agent Session Auto-Cleanup
echo ========================================
echo.

REM Run Python cleanup script
python "D:/Softwares/QwenHarness/scripts/clean_sessions_auto.py"

echo.
echo ========================================
echo Cleanup complete!
echo ========================================
pause
