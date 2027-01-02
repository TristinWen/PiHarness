param(
    [ValidateSet(18080,18081,30141)][int]$Port,
    [switch]$Stop,
    [int]$ExpectedProcess,
    [string]$Projector
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$ports = if ($Port) { @($Port) } else { @(30141,18081,18080) }
$failed = $false
$listeners = Get-NetTCPConnection -State Listen
foreach ($number in $ports) {
    $matchesPort = @($listeners | Where-Object {
        $_.LocalPort -eq $number -and $_.LocalAddress -in '127.0.0.1','0.0.0.0','::'
    })
    if ($ExpectedProcess -and !$matchesPort) { exit 42 }
    foreach ($owner in @($matchesPort.OwningProcess | Select-Object -Unique)) {
        if (!$owner) { continue }
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$owner"
        $exe = [string]$p.ExecutablePath
        $cmd = [string]$p.CommandLine
        $owned = switch ($number) {
            18080 {
                $exe -eq (Join-Path $root 'llama-prism\llama-server.exe') -or
                    $exe -eq (Join-Path $root '.local\llama-qwen4\llama-server.exe')
            }
            18081 {
                $scriptPath = [regex]::Escape((Join-Path $root 'scripts\llama_ui_proxy.py'))
                $p.Name -eq 'python.exe' -and $cmd -match ('^(?:"[^"]+"|\S+)\s+"?' + $scriptPath + '"?\s*$')
            }
            30141 {
                $entry = [regex]::Escape((Join-Path $root '.local\pi-web\node_modules\next\dist\bin\next'))
                $p.Name -eq 'node.exe' -and $exe.StartsWith((Join-Path $root 'node-bin\'), [StringComparison]::OrdinalIgnoreCase) -and
                    $cmd -match ('^(?:"[^"]+"|\S+)\s+"?' + $entry + '"?(?:\s|$)')
            }
        }
        if ($ExpectedProcess -and $ExpectedProcess -ne $owner) { exit 42 }
        if ($Projector -and $cmd -notmatch ('\s--mmproj\s+"?' + [regex]::Escape($Projector) + '"?(?:\s|$)')) { exit 43 }
        if (!$owned) {
            Write-Warning "Port $number is not owned by this PiHarness installation."
            $failed = $true
            continue
        }
        Write-Host "PiHarness listener $number (PID $owner)"
        if ($Stop) {
            $process = Get-Process -Id $owner
            if ([math]::Abs(($process.StartTime - $p.CreationDate).TotalMilliseconds) -gt 1) {
                throw "Listener changed during inspection"
            }
            Stop-Process -InputObject $process -Force
        }
    }
}
if ($failed) { exit 42 }
