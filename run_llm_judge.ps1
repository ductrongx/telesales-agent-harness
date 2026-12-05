# Edit these settings before running.
# Set RunDir to an existing simulator or eval output directory.
# To judge just one JSONL file, clear RunDir and set Trace and Scenarios instead.
$RunDir = 'runs/btc-20261205-082053-004'
$Trace = ''          # Leave empty when using RunDir. Example: 'runs/btc-20261205-082053-004/full.jsonl'
$Scenarios = 'dataset/btc/test_set/public_sample'
$Variant = 'full'    # full or baseline_no_memory
$JudgeModel = 'summary'
$Criteria = @('J01', 'J02', 'J03', 'J04', 'J05', 'J06', 'J07', 'J08', 'J09', 'J10')

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        $Python = (Get-Command python -CommandType Application).Source
    }

    $JudgeArgs = @('-X', 'utf8', 'scripts/run_judge_eval.py')
    if ($Trace) {
        if (-not $Scenarios) { throw 'Set Scenarios when judging a single trace.' }
        $JudgeArgs += @('--trace', $Trace)
        $ReportRoot = Split-Path -Parent (Resolve-Path -LiteralPath $Trace).Path
    }
    elseif ($RunDir) {
        $JudgeArgs += @('--run-dir', $RunDir, '--variant', $Variant)
        $ReportRoot = (Resolve-Path -LiteralPath $RunDir).Path
    }
    else {
        throw 'Set RunDir, or set Trace and Scenarios at the top of this script.'
    }

    if ($Scenarios) { $JudgeArgs += @('--scenarios', $Scenarios) }
    if ($JudgeModel) { $JudgeArgs += @('--model', $JudgeModel) }
    if ($Criteria.Count -gt 0) { $JudgeArgs += @('--criteria') + $Criteria }

    & $Python @JudgeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "LLM judge failed (exit $LASTEXITCODE). Check the output above."
    }
    Write-Host "Judge report: $(Join-Path $ReportRoot 'semantic_judge/judge_report.md')"
}
finally {
    Pop-Location
}
