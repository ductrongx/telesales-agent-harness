# Edit these settings before running.
$Scenarios = 'dataset/btc/test_set/public_sample'
$ScenarioIds = @('SAMPLE-01')  # Use @() to run every scenario in the directory.
$Seeds = @(1, 2, 3)
$Config = 'full'               # full or baseline_no_memory
$Model = 'fast'
$SimulatorModel = 'fast'
$Workers = 1
$OutputRoot = 'runs'

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Push-Location -LiteralPath $RepoRoot
try {
    $Python = Join-Path $RepoRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        $Python = (Get-Command python -CommandType Application).Source
    }
    if (-not (Test-Path -LiteralPath $Scenarios -PathType Container)) {
        throw "Scenario directory not found: $Scenarios"
    }

    $Out = Join-Path $OutputRoot "sim-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
    $SimulatorArgs = @(
        '-X', 'utf8', 'run_simulator.py',
        '--scenarios', $Scenarios,
        '--config', $Config,
        '--model', $Model,
        '--sim-model', $SimulatorModel,
        '--workers', $Workers,
        '--out', $Out,
        '--seeds'
    ) + $Seeds
    if ($ScenarioIds.Count -gt 0) {
        $SimulatorArgs += @('--scenario-ids') + $ScenarioIds
    }

    & $Python @SimulatorArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Simulator failed (exit $LASTEXITCODE). Check logs and artifacts in $Out."
    }

    $Report = Join-Path $Out 'simulator_report.json'
    Write-Host "Simulator report: $((Resolve-Path -LiteralPath $Report).Path)"
}
finally {
    Pop-Location
}
