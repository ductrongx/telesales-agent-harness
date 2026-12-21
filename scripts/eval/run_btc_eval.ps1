# Edit these settings before running.
$Scenarios = 'dataset/btc/test_set/public_sample'
$Model = 'fast'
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

    $Out = Join-Path $OutputRoot "btc-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
    & $Python -X utf8 run_eval.py --scenarios "$Scenarios" --configs full baseline_no_memory --model "$Model" --workers $Workers --out "$Out"
    if ($LASTEXITCODE -ne 0) {
        throw "Evaluation runner failed (exit $LASTEXITCODE). Check logs and artifacts in $Out."
    }

    $Manifest = Join-Path $Out 'run.json'
    $Run = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    $Run.runs.PSObject.Properties |
        Select-Object @{Name = 'config'; Expression = { $_.Name }},
            @{Name = 'estimated_cost_usd'; Expression = { '{0:0.000000}' -f $_.Value.usage.estimated_cost_usd }},
            @{Name = 'calls'; Expression = { $_.Value.usage.calls }},
            @{Name = 'input_tokens'; Expression = { $_.Value.usage.input_tokens }},
            @{Name = 'cached_input_tokens'; Expression = { $_.Value.usage.cached_input_tokens }},
            @{Name = 'output_tokens'; Expression = { $_.Value.usage.output_tokens }},
            @{Name = 'cost_complete'; Expression = { $_.Value.usage.cost_complete }} |
        Format-List
    Write-Host "Usage report: $((Resolve-Path -LiteralPath $Manifest).Path)"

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
