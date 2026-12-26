# Shared by all workspaces. Never install a second copy of Pi or run dependency build scripts.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$node = Get-ChildItem -LiteralPath (Join-Path $Root 'node-bin') -Filter npm.cmd -Recurse -File |
    Where-Object { Test-Path (Join-Path $_.Directory.FullName 'node.exe') } | Select-Object -First 1
if (-not $node) { throw 'Run install_pi.bat to install portable Node first.' }
$stage = Join-Path $Root ('.local\agent-tools.stage-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $stage
Copy-Item -Path (Join-Path $Root 'tools\agent-tools\package*.json') -Destination $stage
& $node.FullName ci --prefix $stage --cache (Join-Path $Root '.local\downloads\pi\npm-cache') `
    --registry https://registry.npmjs.org --legacy-peer-deps --omit=optional --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw 'Could not install the optional Pi tools. Previous installation unchanged.' }
& py.exe -3.11 (Join-Path $PSScriptRoot 'runtime_swap.py') agent-tools $stage
if ($LASTEXITCODE -ne 0) { throw 'Failed to activate the optional Pi tools.' }
Write-Host 'PI_TOOLS_READY' -ForegroundColor Green
