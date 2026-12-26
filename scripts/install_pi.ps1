[CmdletBinding()]
param(
    [ValidatePattern('\A(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}\z')]
    [string]$PiVersion = '1.12.0'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)

$Root = Split-Path -Parent $PSScriptRoot
$NodeRoot = Join-Path $Root 'node-bin'
$PiRoot = Join-Path $Root '.local\pi'
$CacheRoot = Join-Path $Root '.local\downloads\pi\npm-cache'
$NodeDownloads = Join-Path $Root '.local\downloads\node'
$Package = "@earendil-works/pi-coding-agent@$PiVersion"
$NodeVersion = '24.20.0'
$null = New-Item -ItemType Directory -Force -Path $PiRoot, $CacheRoot, $NodeDownloads, $NodeRoot

function Find-CompleteNode {
    foreach ($candidate in Get-ChildItem -LiteralPath $NodeRoot -Filter node.exe -Recurse -File -ErrorAction SilentlyContinue) {
        $npm = Join-Path $candidate.Directory.FullName 'npm.cmd'
        $npmCli = Join-Path $candidate.Directory.FullName 'node_modules\npm\bin\npm-cli.js'
        if ((Test-Path -LiteralPath $npm) -and (Test-Path -LiteralPath $npmCli)) { return $candidate }
    }
    return $null
}

$Node = Find-CompleteNode
if (-not $Node) {
    $archive = @(
        (Join-Path $NodeDownloads "node-v$NodeVersion-win-x64.zip"),
        (Join-Path (Split-Path -Parent $NodeDownloads) 'node.zip')
    ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $archive) { $archive = Join-Path $NodeDownloads "node-v$NodeVersion-win-x64.zip" }
    if (-not (Test-Path -LiteralPath $archive)) {
        Write-Host 'Portable Node.js is missing; downloading it with progress...' -ForegroundColor Cyan
        $urls = @(
            "https://npmmirror.com/mirrors/node/v$NodeVersion/node-v$NodeVersion-win-x64.zip",
            "https://nodejs.org/dist/v$NodeVersion/node-v$NodeVersion-win-x64.zip"
        )
        foreach ($url in $urls) {
            & curl.exe -L --fail --ssl-revoke-best-effort --retry 5 --retry-all-errors --retry-delay 3 `
                --continue-at - --progress-bar --output $archive $url
            if ($LASTEXITCODE -eq 0) { break }
        }
        if (-not (Test-Path -LiteralPath $archive)) { throw 'Portable Node.js download failed.' }
    }
    Write-Host "Repairing portable Node.js from $archive" -ForegroundColor Cyan
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne '6cac9ffbca8f6a47091e4b5c772e0606049c3871cb67d900c0cedde630e545ba') {
        throw "Node.js SHA-256 mismatch. Replace $archive with the official Node $NodeVersion x64 ZIP."
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $NodeRoot -Force
    $Node = Find-CompleteNode
    if (-not $Node) { throw "The Node.js archive is incomplete or invalid: $archive" }
}
$Npm = Join-Path $Node.Directory.FullName 'npm.cmd'
if (-not (Test-Path -LiteralPath $Npm)) { throw "npm.cmd was not found beside $($Node.FullName)." }

# npm package lifecycle scripts (notably esbuild/install.js) invoke `node` by
# name. Calling the portable npm.cmd by absolute path is not enough: its child
# cmd.exe processes still resolve executables through PATH. Keep this change
# local to this installer process; the user's global PATH remains untouched.
$NodeBin = $Node.Directory.FullName
$env:PATH = "$NodeBin;$env:PATH"
$env:npm_config_script_shell = $env:ComSpec
$nodeCheck = & node.exe --version
if ($LASTEXITCODE -ne 0 -or -not $nodeCheck) {
    throw "Portable node.exe is not available to npm lifecycle scripts: $NodeBin"
}

$stage = $PiRoot + '.stage-' + [guid]::NewGuid().ToString('N')
$null = New-Item -ItemType Directory -Path $stage
$current = Join-Path $stage 'node_modules\.bin\pi.cmd'
Write-Host "Node: $($Node.FullName)"
Write-Host "Node available to child installers: $nodeCheck"
Write-Host "Pi installation: $PiRoot"
Write-Host "Persistent npm cache: $CacheRoot"

$registries = @('https://registry.npmmirror.com', 'https://registry.npmjs.org')
if ($PSBoundParameters.ContainsKey('PiVersion')) {
    $registries = @('https://registry.npmjs.org', 'https://registry.npmmirror.com')
}
foreach ($registry in $registries) {
    Write-Host ''
    Write-Host "Trying registry: $registry" -ForegroundColor Cyan
    & $Npm install --prefix $stage --cache $CacheRoot --registry $registry `
        --no-audit --no-fund --progress=true --loglevel=notice $Package
    if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $current)) {
        $manifest = Join-Path $stage 'node_modules\@earendil-works\pi-coding-agent\package.json'
        $metadata = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($metadata.name -cne '@earendil-works/pi-coding-agent' -or $metadata.version -cne $PiVersion) {
            throw 'Staged Pi version verification failed.'
        }
        & $current --version
        if ($LASTEXITCODE -ne 0) { throw 'Pi executable self-check failed.' }
        & py.exe -3.11 (Join-Path $PSScriptRoot 'runtime_swap.py') pi $stage
        if ($LASTEXITCODE -ne 0) { throw 'Failed to activate staged runtime.' }
        try { & (Join-Path $PSScriptRoot 'install_agent_tools.ps1') }
        catch { Write-Warning "Pi is ready. Optional tools can be retried with scripts/install_agent_tools.ps1. $_" }
        Write-Host 'PI_AGENT_READY' -ForegroundColor Green
        exit 0
    }
    Write-Host "Registry failed; trying the next source." -ForegroundColor Yellow
}

throw 'Pi Agent could not be installed from either npm registry.'
