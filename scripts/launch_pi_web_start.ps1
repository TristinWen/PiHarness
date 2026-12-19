$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root '.local\pi-data-bonsai'
$envFile = Join-Path $env:USERPROFILE '.config\pi-web\env'

# Preserve Pi Web authentication, but never import the legacy PATH or data dir.
if (Test-Path -LiteralPath $envFile) {
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*PI_WEB_TOKEN=(.*)$') {
            $env:PI_WEB_TOKEN = $Matches[1]
            break
        }
    }
}

$env:PI_CODING_AGENT_DIR = $data
$env:PIHARNESS_ROOT = $root
Set-Location -LiteralPath $root
& py.exe -3.11 (Join-Path $root 'scripts\launch_pi_web.py') --web-only
if ($LASTEXITCODE -ne 0) {
    throw "PiHarness Pi Web startup failed with exit code $LASTEXITCODE."
}
