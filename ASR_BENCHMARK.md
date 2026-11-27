# Zipformer ASR benchmark

## What is scored

- WER and CER compare the hypothesis and reference after the same NFC,
  lowercase, punctuation, whitespace, and Vietnamese spoken-number
  normalization. Raw and lexically corrected ASR use the same scoring rules.
- The extractor receives lexically corrected ASR and locally prepared text,
  including inverse text normalization (ITN) for business values. DeepSeek
  reviews the locally extracted candidates and adds or rejects entities
  using transcript evidence. Entity Accuracy measures this combined output.
- BTC Entity Accuracy is exact match after ITN. A reference field contributes
  one point if any predicted value matches any accepted reference value.
  This metric does not penalize additional predicted fields. Turn-level
  entity accuracy additionally requires the field to appear on the aligned
  reference turn.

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
dataset has 220 WAVs. Official BTC WAVs remain separate and unavailable here;
the local D01-D04 proxy-voice check below is synthetic and not comparable to
official BTC benchmark scores.

## Dataset generation

The Team archive contains 100 legacy and 120 VieNeu clean recordings. Run
VieNeu from this repository root. Set `dataset.input_file` in the VieNeu
configuration to the corresponding Team ground truth and pass one
`--dialogue-id` per selected VieNeu dialogue. The default generator selects
Central customer dialogues. It writes 48 kHz WAVs and timing sidecars locally.

```powershell
uv sync --project dataset/genaration/tts/vieneu_env
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --dialogues-only
```

Keep the clean files and sidecars together. For the archive's 55 noisy variants,
use the noise WAVs, selected IDs and preflight metadata from that archive.
The mixer keeps the sample count and writes hashes, noise type and SNR to its
manifest. The same segment timestamps can be used for a sample-aligned noisy variant.

```powershell
python scripts/dataset/noise_batch_augment.py --clean-dir archive/clean --noise-dir archive/final_input/noise --dialogue-ids archive/noise_ids.txt --metadata archive/final_input/noise_preview_manifest.json --output-dir runs/team-noisy
```

### Synthetic BTC smoke check

```powershell
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --config dataset/genaration/tts/vieneu_btc_smoke.yml --dialogue-id D01 --dialogue-id D02 --dialogue-id D03 --dialogue-id D04 --dialogues-only
uv run --with av --with soundfile python scripts/dataset/prepare_btc_audio.py --clean runs/btc-vieneu-regional/clean --noise archive/final_input/noise/cafe.wav --out runs/btc-vieneu-regional/audio
```

The synthetic WAVs follow the published voice metadata. D01 and D02 share
Trúc Ly (Northern female). D03 uses Quang Sơn (Central male), and D04 uses
Trúc Ly. Đoan Trang (Northern female) is the agent for D01 and D03, and
Thục Đoan (Southern female) for D02 and D04. The D02 noise flag is reproduced
with café noise at a target SNR of 15 dB. Official scores require BTC WAVs.

## Windows inference and completed local run

On Windows, loading Silero VAD through faster-whisper into the same process as
Sherpa can collide with Sherpa's bundled ONNX Runtime DLL. The Zipformer
recognizer therefore uses a local 30 ms RMS-energy speech gate, bridges short
gaps, pads speech edges, and expands very short spans to at least 1.5 seconds
before Sherpa decoding. The benchmark launcher preloads the Sherpa DLL from the
matched Sherpa package. This keeps recognition and diarization on Sherpa without
loading the VieNeu environment's ONNX Runtime into the ASR process.

Results on the current local archive (audio and model files remain local):

For Team clean, the recognition checkpoints record 301.86 s of recognition
over 11,715.42 s of audio (aggregate RTF 0.0258, p95 3.90 s per recording).
The metric excludes audio decoding, diarization and extractor calls. This
measurement shows faster than real time offline recognition. The BTC
TTFT, total response latency and TTFA targets refer to application events
and cannot be verified from ASR recognition time alone.

| Run | Coverage | WER | CER | Notes |
| --- | ---: | ---: | ---: | --- |
| Team clean | 220/220 | 10.5% | 5.3% | Raw ASR baseline 11.1% WER and 5.5% CER |
| Team noisy | 55/55 | 11.6% | 6.4% | Raw ASR baseline 12.2% WER and 6.6% CER. Paired mean WER rose 0.75 points over the clean originals. |
| Team extractor + diarization | 100/100 | 10.7% | 5.4% | Gemini 3.5 Flash-Lite; entity exact match 77.0% (228/296 expected fields) |
| BTC D01-D04 synthetic | 4/4 | 8.8% | 5.4% | 14/29 entity fields matched (48.3%); 21/34 reference turns correct (61.8%) |

The BTC synthetic run uses the four WAVs and segment sidecars in
`dataset/btc/asr/synthetic_audio/`. Clean macro WER is 8.8% across three
recordings and D02 noisy WER is 9.0%. The baseline before lexical corrections
has corpus WER 9.7% and CER 5.6%. The midpoint speaker score uses the
best per-recording speaker mapping and assigns 33 of 34 labeled turns.
Turn-level entity exact match is 25.7% (9/35). Each predicted turn maps to
the labeled turn with the greatest positive time overlap.

The 100-call diarization pass produced speaker turns for all 100 calls. For the
72 selected calls with local A/C segment labels (428 reference turns), speaker
IDs were mapped to A/C by maximum overlap per file before scoring: 394/428
turns were correct (92.1%), 421/428 were assigned. This is turn-midpoint role
accuracy, not DER. The final entity replay matched 228/296 fields (77.0%) and 220/560
labeled turn fields (39.3%).

The detailed artifacts are under `runs/zipformer-team220-current/`,
`runs/zipformer-team55-current/`, `runs/zipformer-team100-extractor-diarization/`,
and `runs/btc-vieneu-regional/final/`. These are local run outputs and
are not included in Git.

## Audit of the saved 100-call entity run

The saved 100-call result remains the entity baseline: 101/296 fields matched
(34.1%). Re-scoring the saved hypotheses with SKU reading mode `both` leaves
the aggregate score unchanged. Using the local reference-turn sidecars also
gives 105/560 turn-level entity matches (18.8%). The saved diarization result
remains 394/428 labeled turns correct (92.1%).

The largest baseline gaps are SKU (20 matched, 1 wrong, 71 missing),
`promo_expiry` (34 missing), `blocker` (23 missing), `payment` (10 missing,
1 wrong), and `warranty_months` (10 missing). The audit surfaced a casing bug
in the general SKU letter-name matcher. It now accepts joined codes and
letter-by-letter readings, maps only to catalog SKUs, and exposes `both`,
`spelled`, and `joined` modes in the extractor and scorer. On the saved
turn-level transcripts, expanding the candidate shortlist from 6 to 10
improves catalog candidate recall for reference SKUs from 84.4% (103/122) to
91.8% (112/122). The deterministic extractor also now handles explicit
warranty durations in months/years and avoids assigning a free-shipping
threshold as a positive delivery fee.

The Gemini 3.5 Flash-Lite hybrid replay completed all 100 recordings with
zero remaining provider fallbacks. The first pass had 20 fallback recordings
under rate limiting. A paced retry replaced those 20 predictions and the
runner scored the complete set. SKU matched 56/92 fields, promotion expiry
32/34, warranty 9/10, blocker 18/23, and payment 16/20. The final local
artifacts are in `runs/zipformer-team100-entity-gemini35lite-retry/`.

## BTC voice and noise requirements

The public D01-D04 scripts specify the speakers' regions and genders. D03's
Central male customer voice is intentional; the other regional/gender labels
follow the scripts. D02 is marked noisy, so the four-file synthetic set adds
cafe noise at the documented 15 dB target SNR. The four synthetic WAVs and
their segment sidecars are the only audio artifacts intended for Git; the
larger Team audio archive remains local.

### Local replay of all 100 recordings

Deterministic extraction over the saved ASR and diarization turns completed
100/100 with zero failed recordings. Entity exact match reached 53.4%
(158/296), with 31.4% on labeled turns (176/560). The replay matched 31/34
promotion expiry fields, 11/23 blocker fields, and 10/10 warranty fields.
SKU fell from 20/92 in the archived run to 15/92 in the deterministic replay.
The replay uses a different extraction mode from the archived run. The
updated hybrid extractor still requires a full run before its score can be
reported. Replay artifacts are in runs/zipformer-team100-entity-local/.

## Replay with Gemini 3.5 Flash-Lite

Use the configured fast-fallback-gemini alias to extract entities from saved
turns while retaining the ASR and diarization inputs. The source run must
contain the same dialogue IDs as the reference. Run from the benchmark
worktree with the workspace provider configuration loaded.

```powershell
python scripts/reextract_entities_checkpoint.py --source-run runs/zipformer-team100-extractor-diarization --ground-truth runs/zipformer-team100-extractor-diarization/ground_truth.json --audio-dir ../../archive/clean --out runs/zipformer-team100-entity-gemini35lite --env-file ../../.env --model fast-fallback-gemini --sku-reading-mode both
```

A replay with provider failures is marked degraded. Pass its directory via
--retry-from and use a new output directory to retry only the affected
recordings and recompute the score over the entire set.
