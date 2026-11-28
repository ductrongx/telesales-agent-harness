"""Validate the native Python runtime used by Pipecat and ZeroTTS."""
from __future__ import annotations

import sys
from importlib import import_module, metadata


class VoiceDependencyError(RuntimeError):
    """The active Python environment cannot load a required audio dependency."""


def check_onnx_runtime() -> None:
    error = None
    try:
        ort = import_module("onnxruntime")
        if callable(getattr(ort, "SessionOptions", None)) and callable(getattr(ort, "InferenceSession", None)):
            ort.SessionOptions()
            return
    except (AttributeError, ImportError, OSError, RuntimeError) as exc:
        error = exc

    ort = sys.modules.get("onnxruntime")
    packages = []
    for name in ("onnxruntime", "onnxruntime-gpu", "onnxruntime-directml", "onnxruntime-training"):
        try:
            packages.append(f"{name}=={metadata.version(name)}")
        except metadata.PackageNotFoundError:
            continue
    raise VoiceDependencyError(
        f"ONNX Runtime cannot create SessionOptions in {sys.executable}; "
        f"module={getattr(ort, '__file__', None)!r}; version={getattr(ort, '__version__', None)!r}; "
        f"distributions={', '.join(packages) or 'none'}. Use the project's .venv with the voice and tts extras."
    ) from error
