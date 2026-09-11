@echo off
title qwenharness one-click deployment
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 (
  echo.
  echo ERROR: One-click deployment failed. Check .local\logs for details.
  pause
  exit /b 1
)

echo Opening QwenHarness Agent and llama.cpp chat UI...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$url='http://127.0.0.1:3080'; $log=Join-Path $PWD '.local\logs\deepseek-harness.log';" ^
  "if(Test-Path -LiteralPath $log){$hits=@(Select-String -LiteralPath $log -Pattern 'http://127\.0\.0\.1:3080/\?token=\S+' -AllMatches); if($hits.Count){$url=$hits[-1].Matches[-1].Value}};" ^
  "Start-Process $url; Start-Process 'http://127.0.0.1:18081/'"
if errorlevel 1 (
  echo WARNING: Services are running, but the browser could not be opened.
  pause
  exit /b 1
)
echo Harness and llama.cpp chat UI are running.
exit /b 0
