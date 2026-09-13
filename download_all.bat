@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo QwenHarness complete downloader
echo.
echo   download_all.bat             Download FreeToken + llama.cpp resources
echo   download_all.bat freetoken   Download FreeToken + GPT-OSS-20B only
echo   download_all.bat llama       Download llama.cpp + Qwen3.5-9B only
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\download_all.ps1" -Target "%~1"
set "exit_code=%errorlevel%"

echo.
if "%exit_code%"=="0" (
  echo All requested downloads are complete and verified.
) else (
  echo Download stopped with error %exit_code%.
  echo Run this BAT again to resume incomplete files.
)
pause
exit /b %exit_code%
