[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$Root = Split-Path -Parent $PSScriptRoot
$Pi = Join-Path $Root '.local\pi\node_modules\.bin\pi.cmd'
$PiData = Join-Path $Root '.local\pi-data'
$Node = Get-ChildItem -LiteralPath (Join-Path $Root 'node-bin') -Filter node.exe -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { Test-Path -LiteralPath (Join-Path $_.Directory.FullName 'node_modules\npm\bin\npm-cli.js') } |
    Select-Object -First 1
if (-not (Test-Path -LiteralPath $Pi)) { throw 'Pi Agent is missing. Run install_pi.bat first.' }
if (-not $Node) { throw 'Complete portable Node.js runtime is missing. Run install_pi.bat first.' }

$env:PATH = "$($Node.Directory.FullName);$env:PATH"
$env:PI_CODING_AGENT_DIR = $PiData
$registries = @('https://registry.npmmirror.com', 'https://registry.npmjs.org')
foreach ($registry in $registries) {
    Write-Host "Installing @ygncode/pi-web@beta from $registry" -ForegroundColor Cyan
    $env:npm_config_registry = $registry
    & $Pi install 'npm:@ygncode/pi-web@beta'
    if ($LASTEXITCODE -eq 0) {
        Write-Host 'PI_WEB_READY' -ForegroundColor Green
        exit 0
    }
    Write-Host 'Registry failed; switching source.' -ForegroundColor Yellow
}
throw 'Pi Web could not be installed from either npm registry.'
