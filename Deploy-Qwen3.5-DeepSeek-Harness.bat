@echo off
setlocal EnableExtensions
chcp 65001 >nul
title Qwen3.5 9B Heretic Vision + DeepSeek Harness

set "ROOT=D:\softwares\Qwen3VL-Local-Agent"
set "DOWNLOADS=%ROOT%\downloads"
set "RUNTIME=%ROOT%\runtime"
set "LLAMA=%RUNTIME%\llama.cpp"
set "NODE=%RUNTIME%\node-v24.20.0-win-x64"
set "HARNESS=%ROOT%\harness"
set "DSH_HOME=%ROOT%\harness-home"
set "MODELS=%ROOT%\models\source"
set "WORKSPACE=%ROOT%\workspace"
set "LOGS=%ROOT%\logs"
set "MODEL=%MODELS%\Qwen3.5-9B-heretic-Q4_K_M.gguf"
set "MMPROJ=%MODELS%\mmproj-Qwen3.5-9B-heretic-Q8_0.gguf"
set "MODEL_URL=https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true"
set "MMPROJ_URL=https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true"

for %%D in ("%ROOT%" "%DOWNLOADS%" "%RUNTIME%" "%LLAMA%" "%HARNESS%" "%DSH_HOME%" "%MODELS%" "%WORKSPACE%" "%LOGS%") do if not exist "%%~D" mkdir "%%~D"

echo [1/6] Downloading portable runtimes...
call :download "https://github.com/ggml-org/llama.cpp/releases/download/b10516/llama-b10516-bin-win-cuda-12.4-x64.zip" "%DOWNLOADS%\llama-cuda.zip"
if errorlevel 1 goto :failed
call :download "https://github.com/ggml-org/llama.cpp/releases/download/b10516/cudart-llama-bin-win-cuda-12.4-x64.zip" "%DOWNLOADS%\llama-cudart.zip"
if errorlevel 1 goto :failed
call :download "https://nodejs.org/dist/v24.20.0/node-v24.20.0-win-x64.zip" "%DOWNLOADS%\node.zip"
if errorlevel 1 goto :failed

echo [2/6] Extracting runtimes...
if not exist "%LLAMA%\llama-server.exe" powershell.exe -NoProfile -Command "Expand-Archive -LiteralPath '%DOWNLOADS%\llama-cuda.zip' -DestinationPath '%LLAMA%' -Force; Expand-Archive -LiteralPath '%DOWNLOADS%\llama-cudart.zip' -DestinationPath '%LLAMA%' -Force"
if not exist "%NODE%\node.exe" powershell.exe -NoProfile -Command "Expand-Archive -LiteralPath '%DOWNLOADS%\node.zip' -DestinationPath '%RUNTIME%' -Force"
if not exist "%LLAMA%\llama-server.exe" goto :failed
if not exist "%NODE%\node.exe" goto :failed

echo [3/6] Model download option
echo   [1] Download the recommended model automatically (default, resumable)
echo   [2] Skip download and use files downloaded manually
set "MODEL_DOWNLOAD_CHOICE=1"
set /p "MODEL_DOWNLOAD_CHOICE=Choose [1]: "
if not "%MODEL_DOWNLOAD_CHOICE%"=="2" (
  echo Downloading Qwen3.5 9B Heretic Q4_K_M...
  call :download_exact "%MODEL_URL%" "%MODEL%" 5629109088
  if errorlevel 1 goto :failed
  echo Downloading the Q8_0 vision projector...
  call :download_exact "%MMPROJ_URL%" "%MMPROJ%" 624229696
  if errorlevel 1 goto :failed
)
if not exist "%MODEL%" goto :models_missing
if not exist "%MMPROJ%" goto :models_missing

echo [4/6] Installing DeepSeek Harness...
set "PATH=%NODE%;%HARNESS%\node_modules\.bin;%PATH%"
if not exist "%HARNESS%\node_modules\.bin\dsh.cmd" call "%NODE%\npm.cmd" install --prefix "%HARNESS%" @deepseek-ai/dsh@latest
if not exist "%HARNESS%\node_modules\.bin\dsh.cmd" goto :failed

set "LONG_PRESET=%DSH_HOME%\.agent-presets\long-local"
xcopy /E /I /Y "%HARNESS%\node_modules\@deepseek-ai\dsh-agent-presets\presets\minimal" "%LONG_PRESET%" >nul
powershell.exe -NoProfile -Command "$p='%LONG_PRESET%\agent.cordis.yml'; $s=Get-Content -LiteralPath $p -Raw; $s=$s.Replace('text: You are a helpful software engineer assistant.','text: You are a careful local software-engineering agent. Work in small, verifiable steps. Never invent personal data, credentials, paths, output, or success. After a failed action, analyze the result and change approach; never retry the same or a semantically equivalent failed action more than once. After two related failures, gather new evidence, use a safer alternative, or ask one precise question. Prefer workspace-local changes over machine-wide or user-global settings. Never guess Git identity. Use PowerShell for all file operations. To replace an entire existing file, use Set-Content with a here-string; do not use create or exact whole-file string replacement. Read files back once to verify changes. Avoid polling unchanged state. Preserve a concise checkpoint during long tasks and verify results before reporting completion.'); $s=[regex]::Replace($s,'(?s)\r?\n# The bare local filesystem.*$',''); Set-Content -LiteralPath $p -Value $s -Encoding utf8"
>"%LONG_PRESET%\preset.yml" echo name: Local Long-Task Mode
>>"%LONG_PRESET%\preset.yml" echo description: Low prompt overhead with automatic history compaction for long-running tasks on local models.
>>"%LONG_PRESET%\preset.yml" echo order: 1
findstr /C:"id: compaction-basic" "%LONG_PRESET%\agent.cordis.yml" >nul
if errorlevel 1 (
  >>"%LONG_PRESET%\agent.cordis.yml" echo.
  >>"%LONG_PRESET%\agent.cordis.yml" echo - id: compaction
  >>"%LONG_PRESET%\agent.cordis.yml" echo   name: cordis:group
  >>"%LONG_PRESET%\agent.cordis.yml" echo   group: true
  >>"%LONG_PRESET%\agent.cordis.yml" echo   isolate:
  >>"%LONG_PRESET%\agent.cordis.yml" echo     compaction: true
  >>"%LONG_PRESET%\agent.cordis.yml" echo     toolResultPruner: true
  >>"%LONG_PRESET%\agent.cordis.yml" echo   config:
  >>"%LONG_PRESET%\agent.cordis.yml" echo     - id: compaction-basic
  >>"%LONG_PRESET%\agent.cordis.yml" echo       name: '@deepseek-ai/dsh-compaction-basic'
  >>"%LONG_PRESET%\agent.cordis.yml" echo       config:
  >>"%LONG_PRESET%\agent.cordis.yml" echo         auto: true
  >>"%LONG_PRESET%\agent.cordis.yml" echo         thresholdRatio: 0.75
  >>"%LONG_PRESET%\agent.cordis.yml" echo         retainTokens: 2048
  >>"%LONG_PRESET%\agent.cordis.yml" echo         maxTokens: 1024
  >>"%LONG_PRESET%\agent.cordis.yml" echo         compactionRetries: 1
  >>"%LONG_PRESET%\agent.cordis.yml" echo         maxOverflowRetries: 2
  >>"%LONG_PRESET%\agent.cordis.yml" echo     - id: command-compact
  >>"%LONG_PRESET%\agent.cordis.yml" echo       name: '@deepseek-ai/dsh-command-compact'
  >>"%LONG_PRESET%\agent.cordis.yml" echo     - id: tool-result-pruner
  >>"%LONG_PRESET%\agent.cordis.yml" echo       name: '@deepseek-ai/dsh-compaction-tool-result-pruner'
  >>"%LONG_PRESET%\agent.cordis.yml" echo       config:
  >>"%LONG_PRESET%\agent.cordis.yml" echo         thresholdChars: 4096
  >>"%LONG_PRESET%\agent.cordis.yml" echo         headChars: 2048
  >>"%LONG_PRESET%\agent.cordis.yml" echo         tailChars: 512
)

echo [5/6] Writing optimized multimodal configuration...
>"%DSH_HOME%\settings.yaml" echo agent-default-model:
>>"%DSH_HOME%\settings.yaml" echo   provider: local-vision
>>"%DSH_HOME%\settings.yaml" echo   model: qwen3.5-9b-heretic-vision
>>"%DSH_HOME%\settings.yaml" echo.
>>"%DSH_HOME%\settings.yaml" echo agent-presets:
>>"%DSH_HOME%\settings.yaml" echo   default: long-local
>>"%DSH_HOME%\settings.yaml" echo.
>>"%DSH_HOME%\settings.yaml" echo llm-pi-ai:
>>"%DSH_HOME%\settings.yaml" echo   providers:
>>"%DSH_HOME%\settings.yaml" echo     local-vision:
>>"%DSH_HOME%\settings.yaml" echo       displayName: Local Qwen3.5 Heretic Vision
>>"%DSH_HOME%\settings.yaml" echo       apiKeyEnv: LOCAL_LLM_API_KEY
>>"%DSH_HOME%\settings.yaml" echo       api: openai-completions
>>"%DSH_HOME%\settings.yaml" echo       baseURL: http://127.0.0.1:8080/v1
>>"%DSH_HOME%\settings.yaml" echo       defaultInput: [text, image]
>>"%DSH_HOME%\settings.yaml" echo       streamIdleTimeoutMs: 300000
>>"%DSH_HOME%\settings.yaml" echo       models:
>>"%DSH_HOME%\settings.yaml" echo         - id: qwen3.5-9b-heretic-vision
>>"%DSH_HOME%\settings.yaml" echo           name: Qwen3.5 9B Heretic Vision Q4_K_M
>>"%DSH_HOME%\settings.yaml" echo           contextWindow: 8192
>>"%DSH_HOME%\settings.yaml" echo           maxTokens: 2048
>>"%DSH_HOME%\settings.yaml" echo           input: [text, image]

echo [6/6] Starting local model and DeepSeek Harness...
set "LOCAL_LLM_API_KEY=local-only"
set "LLAMA_ARG_CHAT_TEMPLATE_KWARGS={"enable_thinking":false}"
powershell.exe -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath '%LLAMA%\llama-server.exe' -ArgumentList @('-m','%MODEL%','--mmproj','%MMPROJ%','--alias','qwen3.5-9b-heretic-vision','--host','127.0.0.1','--port','8080','--ctx-size','8192','--parallel','1','--n-gpu-layers','99','--cache-type-k','q8_0','--cache-type-v','q8_0','--flash-attn','on','--image-min-tokens','1024','--temp','0.6','--top-p','0.95','--top-k','20','--min-p','0.0','--jinja','--reasoning-format','deepseek') -WorkingDirectory '%ROOT%' -WindowStyle Hidden -RedirectStandardOutput '%LOGS%\llama-server.log' -RedirectStandardError '%LOGS%\llama-server-error.log' }"
powershell.exe -NoProfile -Command "$ready=$false; for($i=0;$i -lt 180;$i++){try{Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 2|Out-Null;$ready=$true;break}catch{Start-Sleep -Seconds 1}}; if(-not $ready){exit 1}"
if errorlevel 1 goto :failed

cd /d "%WORKSPACE%"
if not exist "%LOGS%\deepseek-harness.log" type nul >"%LOGS%\deepseek-harness.log"
powershell.exe -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 3080 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath '%HARNESS%\node_modules\.bin\dsh.cmd' -ArgumentList 'web' -WorkingDirectory '%WORKSPACE%' -WindowStyle Hidden -RedirectStandardOutput '%LOGS%\deepseek-harness.log' -RedirectStandardError '%LOGS%\deepseek-harness-error.log' }"

echo.
echo Deployment completed. DeepSeek Harness will open its authenticated page automatically.
echo Workspace: %WORKSPACE%
echo Logs:      %LOGS%
echo.
exit /b 0

:download
if exist "%~2" exit /b 0
curl.exe --ssl-no-revoke --http1.1 -L --fail --retry 10 --retry-all-errors --retry-delay 3 -C - -o "%~2" "%~1"
exit /b %errorlevel%

:download_exact
set "DL_URL=%~1"
set "DL_FILE=%~2"
set "DL_SIZE=%~3"
:download_exact_retry
for /f %%S in ('powershell.exe -NoProfile -Command "if(Test-Path -LiteralPath '%DL_FILE%'){(Get-Item -LiteralPath '%DL_FILE%').Length}else{0}"') do set "CURRENT_SIZE=%%S"
if "%CURRENT_SIZE%"=="%DL_SIZE%" exit /b 0
curl.exe --ssl-no-revoke --http1.1 -L --fail --retry 10 --retry-all-errors --retry-delay 3 -C - -o "%DL_FILE%" "%DL_URL%"
if errorlevel 1 goto :download_exact_retry
goto :download_exact_retry

:failed
echo.
echo Deployment failed. Review files under: %LOGS%
exit /b 1

:models_missing
echo.
echo Required model files were not found.
echo Place both files in: %MODELS%
echo   Qwen3.5-9B-heretic-Q4_K_M.gguf
echo   mmproj-Qwen3.5-9B-heretic-Q8_0.gguf
echo Download URLs are documented in README.md.
exit /b 1
