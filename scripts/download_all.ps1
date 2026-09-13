[CmdletBinding()]
param(
    [ValidateSet('', 'all', 'freetoken', 'llama')]
    [string] $Target = '',
    [switch] $ListOnly
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)

$Root = Split-Path -Parent $PSScriptRoot
$Mode = if ([string]::IsNullOrWhiteSpace($Target)) { 'all' } else { $Target.ToLowerInvariant() }
$Downloads = Join-Path $Root '.local\downloads'
$FtDownloads = Join-Path $Downloads 'freetoken'
$LlamaDownloads = Join-Path $Downloads 'llama.cpp'
$OpenCodeDownloads = Join-Path $Downloads 'opencode'
$NodeDownloads = Join-Path $Downloads 'node'
$FtModel = Join-Path $Root 'models\freetoken\gpt-oss-20b'
$LlamaModel = Join-Path $Root 'models\source'

$null = New-Item -ItemType Directory -Force -Path $FtDownloads, $LlamaDownloads, $OpenCodeDownloads, $NodeDownloads, $FtModel, $LlamaModel

function Get-RemoteLength([string] $Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -Method Head -MaximumRedirection 10 -TimeoutSec 45 -UseBasicParsing
        $value = $response.Headers['Content-Length']
        if ($value -is [array]) { $value = $value[-1] }
        return [int64]$value
    } catch {
        Write-Host '  Size probe unavailable; curl will verify the transfer.' -ForegroundColor Yellow
        return 0
    }
}

function Get-FriendlySize([int64] $Bytes) {
    if ($Bytes -ge 1GB) { return ('{0:N2} GiB' -f ($Bytes / 1GB)) }
    if ($Bytes -ge 1MB) { return ('{0:N1} MiB' -f ($Bytes / 1MB)) }
    return ('{0:N0} KiB' -f ($Bytes / 1KB))
}

function Receive-File([string] $Url, [string] $Destination) {
    $name = Split-Path -Leaf $Destination
    $expected = Get-RemoteLength $Url
    $existing = if (Test-Path -LiteralPath $Destination) { (Get-Item -LiteralPath $Destination).Length } else { 0 }

    Write-Host ''
    Write-Host "[$name]" -ForegroundColor Cyan
    if ($expected -gt 0) { Write-Host "  Total: $(Get-FriendlySize $expected)" }

    if ($expected -gt 0 -and $existing -eq $expected) {
        Write-Host '  Already complete; skipped.' -ForegroundColor Green
        return
    }
    if ($expected -gt 0 -and $existing -gt $expected) {
        $backup = "$Destination.oversize.$(Get-Date -Format yyyyMMdd-HHmmss)"
        Move-Item -LiteralPath $Destination -Destination $backup
        Write-Host "  Existing oversized file preserved as: $backup" -ForegroundColor Yellow
        $existing = 0
    }
    if ($existing -gt 0) { Write-Host "  Resuming at: $(Get-FriendlySize $existing)" }

    & curl.exe -L --fail --retry 999 --retry-all-errors --retry-delay 3 `
        --speed-limit 1024 --speed-time 30 --continue-at - `
        --output $Destination $Url
    if ($LASTEXITCODE -ne 0) { throw "curl failed for $name (exit $LASTEXITCODE)" }

    $actual = (Get-Item -LiteralPath $Destination).Length
    if ($expected -gt 0 -and $actual -ne $expected) {
        throw "$name is incomplete: received $actual bytes, expected $expected bytes"
    }
    Write-Host "  Complete: $(Get-FriendlySize $actual)" -ForegroundColor Green
}

function Add-Download([Collections.Generic.List[object]] $List, [string] $Url, [string] $Path) {
    $List.Add([pscustomobject]@{ Url = $Url; Path = $Path })
}

$jobs = [Collections.Generic.List[object]]::new()

# Shared agent prerequisites.
Add-Download $jobs 'https://github.com/anomalyco/opencode/releases/download/v1.18.30/opencode-windows-x64.zip' (Join-Path $OpenCodeDownloads 'opencode-windows-x64.zip')
Add-Download $jobs 'https://nodejs.org/dist/v24.20.0/node-v24.20.0-win-x64.zip' (Join-Path $NodeDownloads 'node-v24.20.0-win-x64.zip')

if ($Mode -in @('all', 'freetoken')) {
    Add-Download $jobs 'https://github.com/FlashML-org/FreeToken-Web/releases/download/beta/FreeToken-Setup-win-x64.exe' (Join-Path $FtDownloads 'FreeToken-Setup-win-x64.exe')
    Add-Download $jobs 'https://github.com/FlashML-org/FreeToken-Web/releases/download/beta/freetoken-0.1.2%2Bg141c31a8d-cp312-cp312-win_amd64.whl' (Join-Path $FtDownloads 'freetoken-0.1.2+g141c31a8d-cp312-cp312-win_amd64.whl')
    Add-Download $jobs 'https://github.com/FlashML-org/FreeToken-Web/releases/download/beta/freetoken_kernel_cache-0.1.2%2Bcu130.g141c31a8d-py3-none-win_amd64.whl' (Join-Path $FtDownloads 'freetoken_kernel_cache-0.1.2+cu130.g141c31a8d-py3-none-win_amd64.whl')

    $ftFiles = @(
        'config.json', 'generation_config.json',
        'model-00000-of-00002.safetensors', 'model-00001-of-00002.safetensors', 'model-00002-of-00002.safetensors',
        'model.safetensors.index.json', 'tokenizer.json', 'tokenizer_config.json',
        'chat_template.jinja', 'special_tokens_map.json', 'LICENSE', 'README.md'
    )
    foreach ($file in $ftFiles) {
        Add-Download $jobs "https://huggingface.co/openai/gpt-oss-20b/resolve/main/$file`?download=true" (Join-Path $FtModel $file)
    }
}

if ($Mode -in @('all', 'llama')) {
    Add-Download $jobs 'https://github.com/ggml-org/llama.cpp/releases/download/b10894/llama-b10894-bin-win-cuda-12.4-x64.zip' (Join-Path $LlamaDownloads 'llama-b10894-bin-win-cuda-12.4-x64.zip')
    Add-Download $jobs 'https://github.com/ggml-org/llama.cpp/releases/download/b10894/cudart-llama-bin-win-cuda-12.4-x64.zip' (Join-Path $LlamaDownloads 'cudart-llama-bin-win-cuda-12.4-x64.zip')
    Add-Download $jobs 'https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true' (Join-Path $LlamaModel 'Qwen3.5-9B-heretic-Q4_K_M.gguf')
    Add-Download $jobs 'https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true' (Join-Path $LlamaModel 'mmproj-Qwen3.5-9B-heretic-Q8_0.gguf')
}

Write-Host "Download set: $Mode"
Write-Host "Repository: $Root"
Write-Host "Files: $($jobs.Count)"
if ($ListOnly) {
    foreach ($job in $jobs) { Write-Host ("  {0}" -f $job.Path) }
    exit 0
}
foreach ($job in $jobs) { Receive-File $job.Url $job.Path }

Write-Host ''
Write-Host 'DOWNLOAD_ALL_COMPLETE' -ForegroundColor Green
