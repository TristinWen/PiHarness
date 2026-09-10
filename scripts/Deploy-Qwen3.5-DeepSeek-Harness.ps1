[CmdletBinding()]
param([switch]$SkipModelDownload, [switch]$InstallOnly)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$local = Join-Path $repo '.local'
$downloads = Join-Path $local 'downloads'
$llamaLocal = Join-Path $local 'llama.cpp'
$webuiVenv = Join-Path $local 'open-webui-venv'
$nodeLocal = Join-Path $local 'node-v24.20.0-win-x64'
$harness = Join-Path $local 'harness'
$dshHome = Join-Path $local 'harness-home'
$models = Join-Path $repo 'models\source'
$workspace = Join-Path $repo 'workspace'
$logs = Join-Path $local 'logs'
$data = Join-Path $local 'open-webui-data'
$model = Join-Path $models 'Qwen3.5-9B-heretic-Q4_K_M.gguf'
$mmproj = Join-Path $models 'mmproj-Qwen3.5-9B-heretic-Q8_0.gguf'
$llamaPort = 18080
$webuiPort = 3000
$harnessPort = 3080
@($local,$downloads,$llamaLocal,$harness,$dshHome,$models,$workspace,$logs,$data) | ForEach-Object { New-Item -ItemType Directory -Force -Path $_ | Out-Null }

function Test-CudaLlama([string]$exe) {
    if (-not $exe -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    return [bool](Get-ChildItem -LiteralPath (Split-Path -Parent $exe) -Filter '*cuda*.dll' -File -ErrorAction SilentlyContinue)
}
function Find-CudaLlama {
    $items = [Collections.Generic.List[string]]::new()
    if ($env:LLAMA_SERVER_EXE) { $items.Add($env:LLAMA_SERVER_EXE) }
    $cmd = Get-Command llama-server.exe -ErrorAction SilentlyContinue
    if ($cmd) { $items.Add($cmd.Source) }
    $items.Add((Join-Path $llamaLocal 'llama-server.exe'))
    Get-ChildItem -LiteralPath $llamaLocal -Filter llama-server.exe -File -Recurse -Depth 2 -ErrorAction SilentlyContinue |
        ForEach-Object { $items.Add($_.FullName) }
    foreach ($item in ($items | Select-Object -Unique)) { if (Test-CudaLlama $item) { return (Resolve-Path -LiteralPath $item).Path } }
}
function Install-CudaLlama {
    Write-Host 'No reusable CUDA llama.cpp found; installing under .local...' -ForegroundColor Yellow
    $releases = Invoke-RestMethod 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10' -Headers @{'User-Agent'='qwen-local-deploy'}
    $release = $releases | Where-Object { $_.assets.name -match '^llama-b.+-bin-win-cuda-12\.4-x64\.zip$' } | Select-Object -First 1
    $assets = @($release.assets | Where-Object { $_.name -match '^llama-b.+-bin-win-cuda-12\.4-x64\.zip$' -or $_.name -eq 'cudart-llama-bin-win-cuda-12.4-x64.zip' })
    if ($assets.Count -lt 2) { throw 'Compatible llama.cpp CUDA 12.4 assets were not found.' }
    foreach ($asset in $assets) { $zip=Join-Path $downloads $asset.name; Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing; Expand-Archive $zip $llamaLocal -Force }
    $exe = Join-Path $llamaLocal 'llama-server.exe'
    if (-not (Test-CudaLlama $exe)) { throw 'Installed llama.cpp has no CUDA backend.' }
    return $exe
}
function Test-OpenWebUI([string]$python) {
    if (-not $python -or -not (Test-Path -LiteralPath $python -PathType Leaf)) { return $false }
    & $python -c 'import open_webui' 2>$null
    return $LASTEXITCODE -eq 0
}
function Find-OpenWebUI {
    $items = [Collections.Generic.List[string]]::new()
    if ($env:OPEN_WEBUI_PYTHON) { $items.Add($env:OPEN_WEBUI_PYTHON) }
    foreach ($name in @('open-webui.exe','open-webui')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    $items.Add((Join-Path $webuiVenv 'Scripts\python.exe'))
    foreach ($item in ($items | Select-Object -Unique)) { if (Test-OpenWebUI $item) { return (Resolve-Path -LiteralPath $item).Path } }
}
function Install-OpenWebUI {
    Write-Host 'No reusable non-Docker Open WebUI found; installing under .local...' -ForegroundColor Yellow
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if (-not $py) { throw 'Install 64-bit Python 3.11 first.' }
    & $py.Source -3.11 -m venv $webuiVenv
    $python = Join-Path $webuiVenv 'Scripts\python.exe'
    & $python -m pip install --upgrade pip open-webui
    if ($LASTEXITCODE -or -not (Test-OpenWebUI $python)) { throw 'Open WebUI installation failed.' }
    return $python
}
function Find-OrInstallNode {
    $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $major = [int]((& $cmd.Source --version).TrimStart('v').Split('.')[0])
        if ($major -ge 20) { return $cmd.Source }
    }
    $exe = Join-Path $nodeLocal 'node.exe'
    if (Test-Path $exe) { return $exe }
    Write-Host 'No suitable Node.js found; installing a portable copy under .local...' -ForegroundColor Yellow
    $zip = Join-Path $downloads 'node.zip'
    Invoke-WebRequest 'https://nodejs.org/dist/v24.20.0/node-v24.20.0-win-x64.zip' -OutFile $zip -UseBasicParsing
    Expand-Archive $zip $local -Force
    if (-not (Test-Path $exe)) { throw 'Portable Node.js installation failed.' }
    return $exe
}

if (-not (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue)) { throw 'NVIDIA driver not detected; GPU acceleration is unavailable.' }
& nvidia-smi.exe --query-gpu=name,memory.total,driver_version --format=csv,noheader
$llamaExe = Find-CudaLlama
if (-not $llamaExe) { $llamaExe = Install-CudaLlama }
$webuiPython = Find-OpenWebUI
if (-not $webuiPython) { $webuiPython = Install-OpenWebUI }
$nodeExe = Find-OrInstallNode
$npm = Join-Path (Split-Path -Parent $nodeExe) 'npm.cmd'
$dsh = Join-Path $harness 'node_modules\.bin\dsh.cmd'
if (-not (Test-Path $dsh)) { & $npm install --prefix $harness '@deepseek-ai/dsh@latest'; if ($LASTEXITCODE) { throw 'DeepSeek Harness installation failed.' } }
$preset = Join-Path $dshHome '.agent-presets\local-efficient'
$standardPreset = Join-Path $harness 'node_modules\@deepseek-ai\dsh-agent-presets\presets\standard'
New-Item -ItemType Directory -Force -Path $preset | Out-Null
Copy-Item (Join-Path $standardPreset '*') $preset -Recurse -Force
$agentConfig = Join-Path $preset 'agent.cordis.yml'
$agentText = Get-Content -LiteralPath $agentConfig -Raw
$agentText = $agentText.Replace(
    'You are a coding agent powered by the {{model}} model. Your working directory is {{cwd}}.',
    'You are a concise local coding agent powered by {{model}}. Your working directory is {{cwd}}. Keep prompts and tool output small. Never read binary formats such as ODS, XLSX, DOCX, PDF, images, or executables with text or CSV commands. Inspect file type and size first, then use a format-aware parser and return only the requested fields. Limit shell output to the smallest useful excerpt and summarize large results.'
)
$agentText = $agentText.Replace('thresholdChars: 8192','thresholdChars: 4096').Replace('headChars: 4096','headChars: 2048').Replace('tailChars: 1024','tailChars: 512')
Set-Content -LiteralPath $agentConfig -Value $agentText -Encoding utf8
@('name: Local Efficient Mode','description: Full local agent with compact prompts, binary-safe file handling, and aggressive tool-result pruning.','order: 1') | Set-Content -LiteralPath (Join-Path $preset 'preset.yml') -Encoding utf8
Write-Host "llama.cpp: $llamaExe" -ForegroundColor Green
Write-Host "Open WebUI: $webuiPython" -ForegroundColor Green
Write-Host "DeepSeek Harness: $dsh" -ForegroundColor Green

if ((-not (Test-Path $model) -or -not (Test-Path $mmproj)) -and -not $SkipModelDownload) {
    $answer = Read-Host 'Models missing. Download the recommended files now? [Y/n]'
    if ($answer -notmatch '^[Nn]') {
        & curl.exe --ssl-no-revoke --http1.1 -L --fail --retry 10 --retry-all-errors --retry-delay 3 -C - -o $model 'https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true'
        if ($LASTEXITCODE) { throw 'Model download failed.' }
        & curl.exe --ssl-no-revoke --http1.1 -L --fail --retry 10 --retry-all-errors --retry-delay 3 -C - -o $mmproj 'https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true'
        if ($LASTEXITCODE) { throw 'Vision projector download failed.' }
    }
}
if (-not (Test-Path $model) -or -not (Test-Path $mmproj)) { throw "Place the model and mmproj in $models" }
@{llamaServer=$llamaExe;openWebuiLauncher=$webuiPython;node=$nodeExe;deepSeekHarness=$dsh;repositoryRoot=$repo} | ConvertTo-Json | Set-Content (Join-Path $local 'detected-runtime.json') -Encoding utf8
if ($InstallOnly) { exit 0 }

if (-not (Get-NetTCPConnection -LocalPort $llamaPort -State Listen -ErrorAction SilentlyContinue)) {
    $serverArgs=@('-m',$model,'--mmproj',$mmproj,'--alias','qwen3.5-9b-heretic-vision','--host','127.0.0.1','--port',"$llamaPort",'--ctx-size','24576','--parallel','1','--n-gpu-layers','99','--cache-type-k','q4_0','--cache-type-v','q4_0','--flash-attn','on','--image-min-tokens','1024','--jinja','--reasoning','off')
    Start-Process $llamaExe -ArgumentList $serverArgs -WorkingDirectory $repo -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'llama-server.log') -RedirectStandardError (Join-Path $logs 'llama-server-error.log')
}
$ready=$false
for($i=0;$i -lt 120;$i++){try{Invoke-RestMethod "http://127.0.0.1:$llamaPort/health" -TimeoutSec 2|Out-Null;$ready=$true;break}catch{Start-Sleep 1}}
if(-not $ready){throw "llama-server failed to start; check $logs"}
$secret=Join-Path $local '.webui_secret_key'
if(-not(Test-Path $secret)){
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $hex = ($bytes | ForEach-Object { $_.ToString('x2') }) -join ''
    [IO.File]::WriteAllText($secret,$hex)
}
$env:WEBUI_SECRET_KEY=Get-Content -Raw $secret
$env:DATA_DIR=$data
$env:OPENAI_API_BASE_URL="http://127.0.0.1:$llamaPort/v1"
$env:OPENAI_API_KEY='local-only'
$env:ENABLE_OLLAMA_API='false'
$env:RAG_EMBEDDING_ENGINE='openai'
$env:RAG_EMBEDDING_MODEL='disabled-for-chat-only'
$env:RAG_EMBEDDING_MODEL_AUTO_UPDATE='false'
if(-not(Get-NetTCPConnection -LocalPort $webuiPort -State Listen -ErrorAction SilentlyContinue)){
    $webuiArgs = if ([IO.Path]::GetFileName($webuiPython) -ieq 'python.exe') { @((Join-Path $PSScriptRoot 'Start-OpenWebUI.py'),'serve','--host','127.0.0.1','--port',"$webuiPort") } else { @('serve','--host','127.0.0.1','--port',"$webuiPort") }
    Start-Process $webuiPython -ArgumentList $webuiArgs -WorkingDirectory $repo -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'open-webui.log') -RedirectStandardError (Join-Path $logs 'open-webui-error.log')
}
$settings = @"
agent-default-model:
  provider: local-vision
  model: qwen3.5-9b-heretic-vision
agent-presets:
  default: local-efficient
llm-pi-ai:
  providers:
    local-vision:
      displayName: Local Qwen3.5 Heretic Vision
      apiKeyEnv: LOCAL_LLM_API_KEY
      api: openai-completions
      baseURL: http://127.0.0.1:$llamaPort/v1
      defaultInput: [text, image]
      models:
        - id: qwen3.5-9b-heretic-vision
          contextWindow: 24576
          maxTokens: 2048
          input: [text, image]
"@
Set-Content -LiteralPath (Join-Path $dshHome 'settings.yaml') -Value $settings -Encoding utf8
$env:DSH_HOME=$dshHome
$env:LOCAL_LLM_API_KEY='local-only'
if(-not(Get-NetTCPConnection -LocalPort $harnessPort -State Listen -ErrorAction SilentlyContinue)){Start-Process $dsh -ArgumentList 'web' -WorkingDirectory $workspace -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'deepseek-harness.log') -RedirectStandardError (Join-Path $logs 'deepseek-harness-error.log')}
Write-Host "Ready: http://127.0.0.1:$webuiPort" -ForegroundColor Green
Write-Host "Harness: http://127.0.0.1:$harnessPort" -ForegroundColor Green
Write-Host "Models: $models"
Write-Host "Logs: $logs"
