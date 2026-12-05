# Edit these settings before running.
$Scenarios = 'dataset/btc/test_set/public_sample'
$Model = 'fast'
$Workers = 1
$OutputRoot = 'runs'

$ErrorActionPreference = 'Stop'
$RepoRoot = $PSScriptRoot
Push-Location -LiteralPath $RepoRoot
try {
    $Python = Join-Path $RepoRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        $Python = (Get-Command python -CommandType Application).Source
    }
    if (-not (Test-Path -LiteralPath $Scenarios -PathType Container)) {
        throw "Scenario directory not found: $Scenarios"
    }

    $Out = Join-Path $OutputRoot "btc-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
    & $Python -X utf8 run_eval.py --scenarios "$Scenarios" --configs full baseline_no_memory --model "$Model" --workers $Workers --out "$Out"
    if ($LASTEXITCODE -ne 0) {
        throw "Evaluation runner failed (exit $LASTEXITCODE). Check logs and artifacts in $Out."
    }

    $FullTrace = Join-Path $Out 'full.jsonl'
    $BaselineTrace = Join-Path $Out 'baseline_no_memory.jsonl'
    $Report = Join-Path $Out 'btc-report.json'
    & $Python -X utf8 evals/reference_eval.py --scenarios "$Scenarios" --trace "$FullTrace" --baseline "$BaselineTrace" --out "$Report"
    if ($LASTEXITCODE -ne 0) {
        throw "Reference evaluation failed (exit $LASTEXITCODE). Traces are in $Out."
    }

    Write-Host "BTC report: $((Resolve-Path -LiteralPath $Report).Path)"
}
finally {
    Pop-Location
}
