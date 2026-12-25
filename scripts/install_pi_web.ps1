[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$Root = Split-Path -Parent $PSScriptRoot
$Pi = Join-Path $Root '.local\pi\node_modules\.bin\pi.cmd'
$PiData = Join-Path $Root '.local\pi-data-bonsai'
$WebRoot = Join-Path $Root '.local\pi-web'
# Preserve offline packages on existing installs. New installs share Pi's cache.
$CacheRoot = Join-Path $Root '.local\downloads\pi-web\npm-cache'
if (-not (Test-Path -LiteralPath $CacheRoot -PathType Container)) {
    $CacheRoot = Join-Path $Root '.local\downloads\pi\npm-cache'
}
$Node = Get-ChildItem -LiteralPath (Join-Path $Root 'node-bin') -Filter node.exe -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { Test-Path -LiteralPath (Join-Path $_.Directory.FullName 'node_modules\npm\bin\npm-cli.js') } |
    Select-Object -First 1
if (-not (Test-Path -LiteralPath $Pi)) { throw 'Pi Agent is missing. Run install_pi.bat first.' }
if (-not $Node) { throw 'Complete portable Node.js runtime is missing. Run install_pi.bat first.' }

$env:PATH = "$($Node.Directory.FullName);$env:PATH"
$env:PI_CODING_AGENT_DIR = $PiData
$Npm = Join-Path $Node.Directory.FullName 'npm.cmd'
$stage = $WebRoot + '.stage-' + [guid]::NewGuid().ToString('N')
$null = New-Item -ItemType Directory -Path $stage
$WebCommand = Join-Path $stage 'node_modules\.bin\pi-web.cmd'
$registries = @('https://registry.npmmirror.com', 'https://registry.npmjs.org')
foreach ($registry in $registries) {
    Write-Host "Installing @agegr/pi-web@0.25.0 from $registry" -ForegroundColor Cyan
    & $Npm install --prefix $stage --cache $CacheRoot --registry $registry --no-audit --no-fund '@agegr/pi-web@0.25.0'
    if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $WebCommand)) {
        & py.exe -3.11 (Join-Path $PSScriptRoot 'runtime_swap.py') pi-web $stage
        if ($LASTEXITCODE -ne 0) { throw 'Failed to activate staged runtime.' }
        Write-Host 'PI_WEB_READY' -ForegroundColor Green
        exit 0
    }
    Write-Host 'Registry failed; switching source.' -ForegroundColor Yellow
}
throw 'Pi Web could not be installed from either npm registry.'
