# VieNeu Central Vietnamese TTS audit

## Scope and result

- Source: `dataset/generated/asr/ground_truth.json` (100 dialogues).
- Central customer set: exactly 30 dialogues: 13 male and 17 female.
- The ground-truth file and dialogue text were not changed.
- This checkout contains zero WAV files under `dataset/generated/`, so there
  are no old files available to back up or replace. New output is isolated at
  `dataset/generated/audio_vieneu/v3turbo/` pending validation.

## Existing ZeroTTS path

- `scripts/dataset/generate_tts.py` dispatches to
  `dataset.genaration.tts.pipeline.main`.
- `load_data.py` loads the dialogue turns in ground-truth order, checks IDs,
  genders, regions, and sequential turn indices, and optionally selects IDs.
- `Synthesizer.voice_for()` routes customer C by gender and region and agent A
  to `agent_nam_female` in regional mode. The current config maps Central male
  to `giahuy`, Central female to the Hương Giang pack, and the agent to a
  Southern female ZeroTTS pack.
- `synthesizer.py` normalizes punctuation and chunks each turn, synthesizes
  each chunk separately, inserts the configured 300 ms pause, and writes mono
  PCM-16 WAV at the model's sample rate.
- It writes a temporary WAV, then atomically replaces the target. Resume skips
  existing files by default. `--overwrite` disables that skip. Voices are
  loaded before output generation.
- The inspected generation docs identify the ZeroTTS output as mono 48 kHz.

## New VieNeu path

`vieneu_pipeline.py` reads the same ground truth, routes speaker C to the
Central male/female preset and A to the selected Southern female preset, calls
SDK inference once per unchanged turn text, inserts 300 ms pauses, and writes
validated mono 48 kHz PCM-16 WAVs atomically. The separate CLI accepts repeated
`--dialogue-id`, resumes completed outputs, and never writes to the ZeroTTS
directory. Per-turn speaker/text/time segments are emitted beside each WAV.

## Commands run

- Read the requested attachment and all listed TTS pipeline/config/ground-truth
  and documentation files.
- Counted Central dialogues directly from ground truth with Python.
- `uv lock --project dataset/genaration/tts/vieneu_env`
- `uv sync --project dataset/genaration/tts/vieneu_env`
- Inspected the installed `vieneu==3.8.5` factory and `V3TurboVieNeuTTS`
  constructor signatures.

## Candidate dialogues

Selected for maximum turn count and business entity coverage within each
customer gender: S058-1 and S014-1 (male), S055-1 and S077-1 (female).
