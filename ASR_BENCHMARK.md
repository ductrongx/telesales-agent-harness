# Zipformer ASR benchmark

The upload API and benchmark runner use Zipformer through the voice configuration.
Install the project with `uv sync` and place the Zipformer ONNX files from
`hynt/Zipformer-30M-RNNT-6000h` in `models/asr/zipformer-30m-rnnt-6000h`.
Download the four filenames listed in `MODEL_FILES` in the voice STT module.

Download the [private Kaggle benchmark dataset](https://www.kaggle.com/datasets/phuongthao205/sudo-asr-final-zipformer-input) with an account that has access, or use an existing local copy. From the dataset, copy only `dataset/generated/asr_final/`, `selection.json`, and `manifest.json` into the repository root. Use the code from this branch.
Use a new output directory per batch. In PowerShell:

```powershell
$selection = Get-Content selection.json -Raw | ConvertFrom-Json
foreach ($batch in @('team_asr_only_remaining', 'team_full_100')) {
    $ids = $selection.$batch
    uv run python scripts/run_asr_eval.py --mode asr-only --ground-truth dataset/generated/asr_final/ground_truth.json --audio-dir dataset/generated/asr_final/audio --ids $ids --out "runs/local-asr/$batch"
    if ($LASTEXITCODE -ne 0) { throw "ASR failed for $batch" }
}
```

Each successful item saves a recognition checkpoint for local extraction.
Use the same WAV files and pass the batch's predictions directory to
`--replay-asr` with `--mode full-pipeline` to reuse recognition. The Team
dataset has 220 WAVs. BTC audio is separate and was unavailable for this run.
