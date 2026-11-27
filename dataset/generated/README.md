# Generated ASR dataset

The checked-in ground truth and conversations describe the 220-dialogue Team
set. `asr/ground_truth.jsonl` contains one row per recording and matches
the 220 dialogue entries in the archive ground truth. The 122 rows in
`conversation/conversations.jsonl` match the archive conversation export.
These files use different row counts because the ASR rows identify recordings,
while the conversation export identifies source conversations. Audio is
generated locally.

## VieNeu clean WAVs

The isolated project at `dataset/genaration/tts/vieneu_env` pins VieNeu and its
runtime separately from the ASR application. It forces VieNeu v3 Turbo, ONNX,
CPU, mono 48 kHz output, and writes PCM-16 WAVs plus turn-timing sidecars.
Resume skips completed WAVs; `--overwrite` replaces them. Voice presets and
dialogue-level voice assignments come from the selected YAML config. For BTC,
use the explicit D01-D04 mapping in `dataset/genaration/tts/vieneu_btc_smoke.yml`
so the customer and agent region/gender follow the public scripts.

```powershell
uv sync --project dataset/genaration/tts/vieneu_env
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py `
  --config dataset/genaration/tts/vieneu_btc_smoke.yml `
  --dialogue-id D01 --dialogue-id D02 --dialogue-id D03 --dialogue-id D04 `
  --dialogues-only
```

The generator uses 300 ms pauses between turns by default and writes segment
sidecars with speaker, turn index, voice preset, and start/end timestamps. For
the Team set, point the config at `dataset/generated/asr/ground_truth.json` and
select dialogue IDs with repeated `--dialogue-id` arguments. Do not select
`--allow-proxy-accent` for BTC unless a script explicitly allows a proxy voice.

## Additive noise

`scripts/dataset/noise_batch_augment.py` reads 48 kHz mono clean WAVs, noise
source files, a caller-selected ID list, and the noise-source preflight
manifest. The benchmark's deterministic 55-file assignment uses street (15),
fan (15), cafe (15), and static noise (10); target SNR counts are 25 dB (20),
20 dB (25), and 15 dB (10). A 20 ms audio-only RMS gate estimates active
speech. Noise is scaled against active speech, mixed additively, and a common
gain prevents clipping without changing the clean/noise ratio. The output
keeps the sample count and records source/output hashes, measured SNR, offset,
and gain in `noise_manifest.json`. Clean WAVs and ground truth are read-only.

The four-file BTC public set has its own small preparation command: it copies
D01, D03, and D04 unchanged, adds cafe noise at a 15 dB target SNR to D02, and
copies all four timing sidecars.

```powershell
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py `
  --config dataset/genaration/tts/vieneu_btc_smoke.yml `
  --dialogue-id D01 --dialogue-id D02 --dialogue-id D03 --dialogue-id D04 `
  --dialogues-only
uv run --with av --with soundfile --with numpy python scripts/dataset/prepare_btc_audio.py `
  --clean runs/btc-vieneu-regional/clean `
  --noise archive/final_input/noise/cafe.wav `
  --out dataset/btc/asr/synthetic_audio
```

The WAVs under `dataset/generated/audio_vieneu/` and full Team noisy corpus
stay local. Only the four BTC synthetic WAVs and their four segment sidecars
are intended for this branch.
