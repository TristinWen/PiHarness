@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0deploy.cmd" --no-pause
if errorlevel 1 (
  pause
  exit /b 1
)
for /f "usebackq delims=" %%U in (`powershell.exe -NoProfile -Command "$m=@(Select-String -LiteralPath '%~dp0.local\logs\deepseek-harness.log' -Pattern 'http://127\.0\.0\.1:3080/\?token=\S+' -AllMatches); if($m.Count){$m[-1].Matches.Value}"`) do set "HARNESS_URL=%%U"
if defined HARNESS_URL (start "" "%HARNESS_URL%") else (start "" "http://127.0.0.1:3080")
echo Harness is running. This window can be closed.
