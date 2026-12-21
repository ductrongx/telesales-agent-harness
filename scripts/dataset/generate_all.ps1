param(
    [string]$Dataset = "dataset/generated",
    [ValidateRange(1, 128)][int]$Workers = 8,
    [ValidateRange(1, 2147483647)][int]$AudioCount = 100,
    [switch]$DryRun,
    [switch]$RetryFailed,
    [string[]]$SessionId = @(),
    [switch]$RetryGroundTruth,
    [switch]$OverwriteGroundTruth,
    [switch]$ResetGroundTruth
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ($SessionId.Count -gt 0 -and -not ($RetryFailed -or $RetryGroundTruth)) {
    throw "-SessionId requires -RetryFailed or -RetryGroundTruth."
}
if ($RetryFailed -and $RetryGroundTruth) {
    throw "Choose either -RetryFailed (conversation) or -RetryGroundTruth."
}
if ($OverwriteGroundTruth -and ($RetryFailed -or $RetryGroundTruth)) {
    throw "-OverwriteGroundTruth cannot be combined with retry modes."
}

if ($ResetGroundTruth -and ($RetryFailed -or $RetryGroundTruth)) {
    throw "-ResetGroundTruth cannot be combined with retry modes."
}
Push-Location $repoRoot
try {
    $datasetArgs = @("run", "python", "scripts/dataset/generate_dataset.py",
        "--workers", "$Workers", "--output-dir", $Dataset)
    if ($RetryFailed) {
        $datasetArgs += "--retry-failed"
        foreach ($id in $SessionId) {
            $datasetArgs += @("--session-id", $id)
        }
    } else {
        $datasetArgs += "--full"
    }
    $truthArgs = @("run", "python", "scripts/dataset/generate_ground_truth.py",
        "--dataset", $Dataset, "--max-dialogues", "$AudioCount")
    if ($RetryGroundTruth) {
        $truthArgs += "--retry-failed"
        foreach ($id in $SessionId) {
            $truthArgs += @("--dialogue-id", $id)
        }
    } elseif ($OverwriteGroundTruth) {
        $truthArgs += "--overwrite"
    }
    $audioArgs = @("run", "--extra", "tts", "python", "scripts/dataset/generate_tts.py",
        "--input", (Join-Path $Dataset "asr/ground_truth.json"),
        "--output-dir", (Join-Path $Dataset "audio_zerotts/cloned"),
        "--max-samples", "$AudioCount", "--overwrite")

    if ($DryRun) {
        $datasetArgs += "--dry-run"
        $truthArgs += "--dry-run"
        $audioArgs += "--dry-run"
    }
    if ($RetryGroundTruth) {
        Write-Host "[1/1] Regenerate failed ground truth only"
        & uv @truthArgs
        if ($LASTEXITCODE -ne 0) { throw "Ground truth retry failed (exit $LASTEXITCODE). See asr/judge_summary.json." }
        Write-Host "Ground truth retry finished. Conversations and audio were not changed."
        return
    }

    if ($RetryFailed) {
        Write-Host "[1/1] Regenerate failed conversations only"
    } else {
        Write-Host "[1/3] Generate full dataset"
    }
    & uv @datasetArgs
    if ($LASTEXITCODE -ne 0) { throw "Dataset generation failed (exit $LASTEXITCODE)." }
    if ($RetryFailed) {
        Write-Host "Retry finished. Ground truth and audio were not changed."
        return
    }

    if ($ResetGroundTruth) {
        foreach ($name in @("ground_truth.json", "judge_reviews.jsonl", "judge_summary.json")) {
            $path = Join-Path $Dataset "asr/$name"
            if ($DryRun) {
                Write-Host "Would remove $path"
            } elseif (Test-Path -LiteralPath $path) {
                Remove-Item -LiteralPath $path
            }
        }
    }
    if ($ResetGroundTruth -and $DryRun) {
        # Preview a fresh export without reading the files scheduled for removal.
        $truthArgs += @("--output-dir", (Join-Path $Dataset "asr/reset-preview"))
    }

    Write-Host "[2/3] Generate ground truth"
    & uv @truthArgs
    if ($LASTEXITCODE -ne 0) { throw "Ground truth generation failed (exit $LASTEXITCODE)." }

    Write-Host "[3/3] Generate audio"
    & uv @audioArgs
    if ($LASTEXITCODE -ne 0) { throw "Audio generation failed (exit $LASTEXITCODE)." }

    Write-Host "Done. Output: $Dataset"
} finally {
    Pop-Location
}
