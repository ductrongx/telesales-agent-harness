"""Load ZeroTTS once, keeping downloaded weights inside the project model folder."""
from pathlib import Path


def _zip_paths(paths):
    if paths is None:
        return []
    if isinstance(paths, (str, Path)):
        paths = [paths]
    result = []
    for value in paths:
        path = Path(value).expanduser()
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise FileNotFoundError(f"Voice pack must be an existing ZIP file: {path}")
        result.append(path)
    return result


def load_model(repo_id: str, model_dir: Path, num_threads: int = 4,
               voices_dir: Path | None = None, voice_packs=None):
    """Load ZeroTTS and install packs only into this project's model directory."""
    voice_packs = _zip_paths(voice_packs)
    if voices_dir is not None:
        voices_dir = Path(voices_dir).expanduser()
        if not (voices_dir.is_dir() or
                (voices_dir.is_file() and voices_dir.suffix.lower() == ".zip")):
            raise ValueError(f"Voice source must be an existing ZIP or directory: {voices_dir}")
    model_dir = Path(model_dir)
    custom_voices = model_dir / "custom_voices"
    custom_voices.mkdir(parents=True, exist_ok=True)

    try:
        from zerotts import ZeroTTS
        from zerotts.voices import discover_packs
    except ImportError as exc:
        raise RuntimeError(
            "TTS dependencies are not installed; run `uv sync --extra tts`."
        ) from exc

    model = ZeroTTS.from_pretrained(
        repo_id, cache_dir=str(model_dir), providers=["CPUExecutionProvider"],
        intra_op_num_threads=num_threads,
    )

    sources = [voices_dir] if voices_dir is not None else []
    sources.extend(voice_packs)

    for source in sources:
        if source.is_file() and source.suffix.lower() == ".zip":
            from zerotts import install_voice_zip
            installed = install_voice_zip(source, custom_voices)
            print(f"Installed ZeroTTS voices from {source}: {', '.join(installed)}", flush=True)
        elif source.is_dir():
            model.add_voices(source)
            print(f"Loaded ZeroTTS voices from {source}: {', '.join(discover_packs(source))}", flush=True)
        else:
            raise ValueError(f"Voice source must be a ZIP or directory: {source}")

    # Ensure previously imported project-local packs are discovered on later runs.
    if discover_packs(custom_voices):
        model.add_voices(custom_voices)
    return model
