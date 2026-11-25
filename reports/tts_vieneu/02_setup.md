# VieNeu local CPU setup

- Added isolated uv project: `dataset/genaration/tts/vieneu_env/`.
- Pinned SDK: `vieneu==3.8.5`; resolved lock has 90 packages.
- Installed with `uv sync --project dataset/genaration/tts/vieneu_env --python 3.12`.
- SDK constructor inspected locally: `Vieneu(mode='v3turbo', **kwargs)`; Turbo accepts `backend`, `device`, `precision`, `threads`, and `backbone_repo`.
- Runtime configuration forces official model `pnnbao-ump/VieNeu-TTS-v3-Turbo`, ONNX backend, CPU, fp32, and four threads. No API, LLM, GPU, V4, voice cloning, or ZeroWeight packs are used.
- Model native rate is 48 kHz, matching the documented ZeroTTS WAV rate; outputs are mono PCM-16.
- Dependency isolation avoids changing root NumPy, Torch 2.6 CPU, ZeroTTS, faster-whisper, sherpa-onnx, or other application dependencies.
- Isolated environment uses NumPy 2.5.5 and pinned ONNX Runtime 1.22.0; these do not alter the root environment.
- Python 3.12.16 was used. Public model weights loaded locally and all four requested preset IDs were resolved and synthesized.

## Commands

```powershell
uv lock --project dataset/genaration/tts/vieneu_env
uv sync --project dataset/genaration/tts/vieneu_env --python 3.12
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py
```

First model use downloads public weights from Hugging Face into the local cache; later runs reuse them.

## Runtime findings

- Default-resolved ONNX Runtime 1.32.0 raised a Windows native access violation. The host has VC++ runtime 14.29. Pinning compatible ONNX Runtime 1.22.0 and adding the isolated VC++ 14.44 DLL directory with `os.add_dll_directory(<venv>/Scripts)` before SDK import fixed initialization. ONNX Runtime reported `CPUExecutionProvider`.
- Preset IDs confirmed from the installed SDK/model: Quang S\u01a1n, Ng\u1ecdc Tr\u00e2n, Th\u1ee5c \u0110oan, and Th\u00f9y Dung. All four samples generated.
- Model load and output generation completed locally; no LLM or hosted TTS API was called.
- The isolated environment pins `msvc-runtime==14.44.35112` for the Windows runtime DLLs.
