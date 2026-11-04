from pathlib import Path


def download_model(repo_id: str, cache_dir: Path) -> tuple[Path, Path]:
    """Download the F5 checkpoint and its newline-delimited vocabulary."""
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError(
            "TTS dependencies are not installed; install this project with `uv sync --extra tts`."
        ) from exc

    cache_dir.mkdir(parents=True, exist_ok=True)
    checkpoint = Path(
        hf_hub_download(
            repo_id=repo_id,
            filename="model_last.pt",
            local_dir=cache_dir,
        )
    )
    vocab_source = Path(
        hf_hub_download(
            repo_id=repo_id,
            filename="config.json",
            local_dir=cache_dir,
        )
    )

    vocab_path = cache_dir / "vocab.txt"
    if not vocab_path.exists() or vocab_path.stat().st_mtime < vocab_source.stat().st_mtime:
        vocab_path.write_bytes(vocab_source.read_bytes())

    return checkpoint, vocab_path


def load_model(
    repo_id: str,
    cache_dir: Path,
    model_type: str = "F5TTS_Base",
    device: str = "auto",
):
    """Load the Vietnamese F5 model with its downloaded checkpoint and vocab."""
    if model_type != "F5TTS_Base":
        raise ValueError("The ViVoice checkpoint requires model_type=F5TTS_Base")
    # Notebook kernels export an inline backend unavailable in the isolated
    # TTS environment. F5 renders only files and requires no notebook backend.
    import os
    os.environ["MPLBACKEND"] = "Agg"
    try:
        import shutil
        import torch
        from pydub import AudioSegment
        if shutil.which("ffmpeg") is None:
            import imageio_ffmpeg
            AudioSegment.converter = imageio_ffmpeg.get_ffmpeg_exe()
        from f5_tts.api import F5TTS
    except ImportError as exc:
        raise RuntimeError(
            f"Cannot import the F5-TTS runtime ({exc}); install compatible dependencies with `uv sync --extra tts`."
        ) from exc
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; run `uv sync --extra tts` to install the configured CUDA build, or use --device cpu")
    checkpoint, vocab = download_model(repo_id, cache_dir)

    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    # The training checkpoint also contains optimizer/non-EMA state. Deserialize
    # on CPU so those unused tensors never occupy the GPU's limited VRAM.
    model = F5TTS(
        model=model_type,
        ckpt_file=str(checkpoint),
        vocab_file=str(vocab),
        device="cpu",
        hf_cache_dir=str(cache_dir / "huggingface"),
    )
    if device == "cuda":
        model.ema_model = model.ema_model.to(device=device, dtype=torch.float16)
        model.vocoder = model.vocoder.to(device)
        model.device = device
    return model

