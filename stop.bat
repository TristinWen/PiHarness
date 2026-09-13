@echo off
title PiHarness stop all services
setlocal EnableExtensions
cd /d "%~dp0"
echo Stopping Pi Web, chat proxies, and llama-server...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root=[IO.Path]::GetFullPath($PWD.Path); $failed=$false;" ^
  "$escaped=[regex]::Escape($root); $targets=@(@{Port=30141; Label='Pi Web'; Match=$escaped+'.*pi-web'}, @{Port=18081; Label='llama UI proxy'; Match=$escaped+'.*llama_ui_proxy\.py'}, @{Port=18080; Label='llama-server'; Match=$escaped+'.*llama-server'});" ^
  "foreach($target in $targets){$connections=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $target.Port -State Listen -ErrorAction SilentlyContinue); if(-not $connections){Write-Host ($target.Label+' is not running.'); continue}; foreach($pidValue in @($connections.OwningProcess|Select-Object -Unique)){$process=Get-CimInstance Win32_Process -Filter ('ProcessId='+$pidValue); $identity=($process.ExecutablePath+' '+$process.CommandLine); if(-not $process -or $identity -notmatch $target.Match){Write-Error ('Port '+$target.Port+' belongs to another program; it was not stopped.'); $failed=$true; continue}; Stop-Process -Id $pidValue -Force; Write-Host ($target.Label+' stopped.')}}; if($failed){exit 1}"
if errorlevel 1 (
  echo.
  echo Some ports belonged to other programs and were left untouched.
  pause
  exit /b 1
)
echo All PiHarness services are stopped.
powershell.exe -NoProfile -Command "Start-Sleep -Seconds 2"
exit /b 0
