# Offline audio evaluation runbook (PowerShell)

Use the repository root as the current directory. Commands below use `.venv`, which contains `faster-whisper` in this checkout. The older `.venv-rag-cpu` does not. `uv run` chooses the project `.venv` unless `--active` is given. ASR-only needs no API key; full pipeline needs the configured extraction provider key (current `fast` route uses `DEEPSEEK_API_KEY`; see `configs/model.yaml`). Do not print secrets.

## Inspect inputs and run environment

```powershell
git status --short
.\.venv\Scripts\python.exe -c "import faster_whisper; print('ASR ready')"
Test-Path dataset/generated/asr/audio/S002-2.wav
Test-Path dataset/generated/asr/call_dates.json
Test-Path models/diarization/sherpa-onnx
```

`Set-ExecutionPolicy` is unnecessary when invoking `.venv\Scripts\python.exe` directly. A warning that `RemoteSigned` is overridden while the effective policy is `Unrestricted` does not prevent the activated environment from running.

## Quick ASR-only check

```powershell
.\.venv\Scripts\python.exe scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/asr/audio `
  --ids S002-2 `
  --call-dates dataset/generated/asr/call_dates.json `
  --mode asr-only --asr-model small --rules-profile v2 `
  --device cpu --compute-type int8 --asr-temperature 0 `
  --out runs/asr-quick-001
```

Change `--out` to a **new path** for every run. Existing paths cause `FileExistsError` intentionally. `--asr-only` remains a compatibility alias. Inspect `raw/hypotheses.json` (what the model heard), `postprocessed/hypotheses.json` (lexical rules) and `report.json` (WER/CER). Entity and turn metrics are `null`/not measured in this mode.

## Paired 30 full pipeline

```powershell
$ids = (Get-Content configs/asr_eval_splits.json -Raw | ConvertFrom-Json).historical_paired_30
.\.venv\Scripts\python.exe scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/asr/audio `
  --ids $ids --call-dates dataset/generated/asr/call_dates.json `
  --mode full-pipeline --asr-model small --rules-profile v2 `
  --device cpu --compute-type int8 --asr-temperature 0 --workers 4 `
  --out runs/asr-paired30-next
```

Run this only after the quick and relevant unit tests pass. On CPU it may take many minutes. A failed diarization/extraction keeps ASR predictions and records a stage failure; `report.json` gives WER/CER while entity metrics are measured only over completed extractions. Check `coverage` and `run.json` before comparing scores. Do not treat a partially complete run as a full paired result. The old 30 are development data. For a future frozen validation run use the exact `generated.validation` IDs with `--ids`, `--split validation --splits-file configs/asr_eval_splits.json`, and a new output path. The split validator rejects a mismatched ID set.

## Targeted decoder ablations

Make one change at a time on a **development** subset and use a fresh path:

```powershell
$ids = @('S015-1','S015-2','S062-3','S070-1','S020-3','S027-2')
.\.venv\Scripts\python.exe scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/asr/audio --ids $ids `
  --call-dates dataset/generated/asr/call_dates.json `
  --mode asr-only --asr-model small --rules-profile v2 `
  --asr-temperature 0 --no-condition-on-previous-text `
  --out runs/asr-ablation-no-context-001
```

Other isolated switches: `--no-vad`, `--vad-min-silence-duration-ms 500`, `--no-speech-threshold 0.5`, `--chunk-length 20`. Inspect `raw/segments.json` and WAV duration/silence. Do not cut transcript by ground-truth duration or automatically delete repeated customer speech. Prefer validation evidence before changing defaults.

```powershell
.\.venv\Scripts\python.exe scripts/audio/audit_asr_segments.py `
  --run runs/asr-paired30-next --audio-dir dataset/generated/asr/audio `
  --ids S027-2 S015-1 S015-2 S062-3 S070-1 S020-3 `
  --out runs/asr-segment-audit-next.json
```

The audit reports WAV energy and saved segment/word timing. Its energy gate is a diagnostic proxy, not faster-whisper's internal VAD mask; a flagged initial gap requires listening and an ablation.

To inspect an implausibly short final segment without rerunning ASR, use the optional **offline** ablation:

```powershell
.\.venv\Scripts\python.exe scripts/audio/rescore_timing_tail.py `
  --run runs/asr-paired30-next --out runs/asr-tail-rescore-next
```

The filter uses only ASR segment timing and word count. GT is read only after filtering to compute WER/CER. It does not change the default recognizer or delete legitimate repetitions automatically. Promote it only after an independent validation run.

## Replay frozen transcripts for entity rules

This does not rerun Whisper. Use a new output directory each time.

```powershell
.\.venv-rag-cpu\Scripts\python.exe -X utf8 scripts/audio/replay_entity_eval.py `
  --ground-truth runs/asr-p1-paired30-whisper-v2-20261123/ground_truth.json `
  --hypotheses runs/asr-p1-paired30-whisper-v2-20261123/hypotheses.json `
  --perception runs/asr-p1-paired30-whisper-v2-20261123/perception.json `
  --call-dates dataset/generated/asr/call_dates.json `
  --mode frozen-provider-rules `
  --out runs/asr-p1-entity-replay-next
```

`frozen-provider-rules` revalidates the saved provider/fallback entities with current evidence rules, so it measures rule changes on identical inputs. `regex-only` performs fresh deterministic extraction and reports it separately. `llm-rules` makes fresh provider calls and requires the configured key. Every report contains BTC output, strict per-field precision/recall/F1, false-positive rate, per-dialogue errors, provenance validation, LLM success count, fallback count and provider failure reasons.

## Turn labels and score

```powershell
.\.venv\Scripts\python.exe scripts/audio/score_turns.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --reference-out runs/turn-reference-next.json `
  --hypotheses runs/asr-paired30-next/hypotheses.json `
  --report-out runs/turn-score-next.json
```

Use `--turn-labels-dir <directory-with-WAV-and-ID.turns.json>` only for newly synthesized files with sample-frame sidecars. Legacy WAVs have no trusted timing, so timestamp F1 and DER/JER are unavailable. The full runner also writes `turn_report.json` when diarization completes.

## TTS dataset quality

```powershell
.\.venv\Scripts\python.exe -m dataset.genaration.tts.pipeline --dry-run --overwrite `
  --dialogue-id S002-2
```

Current config maps southern female customer and agent to the same ZeroTTS voice; validation intentionally fails until a distinct voice pack is configured. `--overwrite --dry-run` validates an ID even if an old WAV exists, but does not write audio. Do not relabel the same voice as two speakers. TTS synthesis additionally needs `zerotts`, `soundfile`, model weights and a distinct voice pack; they are not present in this `.venv`. Generated `<ID>.turns.json` includes exact sample frames, timing, sample rate, pause, selected voice, WAV hash, config/GT hashes and the model repo ID. Upstream ZeroTTS weights are not revision-pinned by this generator yet, so matching hashes do not prove bitwise reproduction across model downloads.

## Synthetic critical-error regression

```powershell
.\.venv\Scripts\python.exe scripts/audio/score_critical_cases.py `
  --out runs/audio-critical-text-next
```

`dataset/generated/asr/critical_error_cases.json` contains deliberately altered **text pairs**, not audio or model predictions. The script reports BTC WER/CER and strict semantic errors separately; use it to ensure dangerous one-word changes are visible to the scorer. It is not a quality benchmark for Whisper.

## API offline upload

The API defaults to a 1200-second processing timeout, one active recording and two waiting uploads. Configure `API_AUDIO_TIMEOUT`, `API_AUDIO_MAX_CONCURRENT_UPLOADS`, `API_AUDIO_MAX_WAITING_UPLOADS` as needed. A full queue returns `audio_busy`/503; timeout returns `audio_timeout`/504. The existing upload file is closed in the endpoint `finally` block. This endpoint still processes whole recordings; it is not a voice streaming endpoint.
