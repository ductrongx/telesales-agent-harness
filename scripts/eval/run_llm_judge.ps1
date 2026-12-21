param(
    [Parameter(Mandatory, ParameterSetName='Run')][string]$RunDir,
    [Parameter(Mandatory, ParameterSetName='Trace')][string]$Trace,
    [string]$Scenarios = 'dataset/btc/test_set/public_sample',
    [ValidateSet('full','baseline_no_memory')][string]$Variant = 'full',
    [string]$JudgeModel = 'summary'
)

$Criteria = @('J01', 'J02', 'J03', 'J04', 'J05', 'J06', 'J07', 'J08', 'J09', 'J10')

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Push-Location -LiteralPath $RepoRoot
try {
    $Python = Join-Path $RepoRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        $Python = (Get-Command python -CommandType Application).Source
    }

    $JudgeArgs = @('-X', 'utf8', 'scripts/judge/run_judge_eval.py')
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
        throw 'Pass -RunDir or -Trace.'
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
