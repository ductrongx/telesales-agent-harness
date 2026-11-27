# VieNeu CPU-only dataset environment

This independent uv project keeps VieNeu's dependency graph separate from the
root ZeroTTS, ASR, and application environment. Run from the repository root:

```powershell
uv sync --project dataset/genaration/tts/vieneu_env
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py
```

The pipeline forces `mode="v3turbo"`, `backend="onnx"`, and `device="cpu"`.
It uses the existing ASR ground truth and writes WAVs under
`dataset/generated/audio_vieneu/v3turbo/`. Use `--dialogue-id ID` to select
dialogues, `--overwrite` to replace VieNeu outputs, `--voices-only` for voice
checks, or `--dialogues-only` for dialogue output. Completed WAVs are skipped
on resume. VieNeu weights are fetched from Hugging Face on first load and then
cached locally by Hugging Face's standard cache.
