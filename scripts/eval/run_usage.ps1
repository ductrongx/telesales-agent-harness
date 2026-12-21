param(
    [ValidateRange(1, 2147483647)]
    [int]$Sample = 1
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Push-Location -LiteralPath $RepoRoot
try {
    $Out = Join-Path 'runs' "usage-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
    & uv run --no-sync python run_eval.py --config full --model fast --sample $Sample --out $Out
    if ($LASTEXITCODE -ne 0) {
        throw "Evaluation failed (exit $LASTEXITCODE). Output directory: $Out"
    }

    $Manifest = Join-Path $Out 'run.json'
    $Usage = (Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json).runs.full.usage
    if ($null -eq $Usage) {
        throw "Usage is missing from $Manifest"
    }

    $Usage | Select-Object calls, input_tokens, cached_input_tokens, output_tokens,
        estimated_cost_usd, priced_calls, cost_complete | Format-List
    Write-Host "Usage report: $((Resolve-Path -LiteralPath $Manifest).Path)"
}
finally {
    Pop-Location
}
