@echo off
title qwenharness launcher
setlocal EnableExtensions
cd /d "%~dp0"
echo Starting qwenharness services. Please wait...
call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 (
  echo.
  echo ERROR: qwenharness could not be started.
  pause
  exit /b 1
)
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$log=Join-Path $PWD '.local\logs\deepseek-harness.log'; $url='http://127.0.0.1:3080'; if(Test-Path -LiteralPath $log){$hits=@(Select-String -LiteralPath $log -Pattern 'http://127\.0\.0\.1:3080/\?token=\S+' -AllMatches); if($hits.Count){$url=$hits[-1].Matches[-1].Value}}; Write-Host ('Opening: '+$url); Start-Process $url"
if errorlevel 1 (
  echo ERROR: The browser could not be opened.
  echo Open the URL shown in .local\logs\deepseek-harness.log manually.
  pause
  exit /b 1
)
echo Harness is running and the browser launch request was sent.
echo This window will close in 5 seconds.
powershell.exe -NoProfile -Command "Start-Sleep -Seconds 5"
exit /b 0
