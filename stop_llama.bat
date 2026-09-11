@echo off
setlocal EnableExtensions
chcp 65001 >nul
title QwenHarness llama-server stopper

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$connections = @(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue);" ^
  "if ($connections.Count -eq 0) { Write-Host 'llama-server is not running.'; exit 0 };" ^
  "$processIds = @($connections | Select-Object -ExpandProperty OwningProcess -Unique);" ^
  "$processes = @($processIds | ForEach-Object { Get-CimInstance Win32_Process -Filter ('ProcessId=' + $_) });" ^
  "$foreign = @($processes | Where-Object { -not $_ -or $_.Name -ne 'llama-server.exe' -or $_.ExecutablePath -notlike '*\QwenHarness\*' });" ^
  "if ($foreign.Count -gt 0) { Write-Error 'Port 18080 is owned by another program. Refusing to stop it.'; exit 1 };" ^
  "$processes | ForEach-Object { Stop-Process -Id $_.ProcessId -Force };" ^
  "Write-Host 'QwenHarness llama-server stopped.'"

if errorlevel 1 pause
endlocal
