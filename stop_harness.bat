@echo off
setlocal EnableExtensions
powershell.exe -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort 3080 -State Listen -ErrorAction SilentlyContinue; if(-not $c){Write-Host 'Harness is not running.'; exit 0}; $p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$c.OwningProcess); if($p.CommandLine -notmatch 'QwenHarness.*dsh'){Write-Error 'Port 3080 belongs to another program.'; exit 1}; Stop-Process -Id $p.ProcessId -Force; Write-Host 'Harness stopped.'"
if errorlevel 1 pause
