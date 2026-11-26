"""Make the CUDA 12 / cuDNN 9 libraries from the ``nvidia-*`` wheels loadable by CTranslate2.

On Windows the wheels put their DLLs in ``site-packages/nvidia/<lib>/bin``, which is not on the
DLL search path, so CTranslate2 fails at the first GPU decode with "cublas64_12.dll is not found".
:func:`prepare_cuda` must run before the first model is created on ``cuda``.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import sys
from pathlib import Path

LOGGER = logging.getLogger(__name__)

_LIBS = ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc", "cufft", "nvjitlink")
_prepared: bool | None = None


EXTRA_DIRS_ENV = "VOICE_CUDA_DLL_DIRS"


def nvidia_bin_dirs() -> list[Path]:
    """Folders holding CUDA shared libraries: ``nvidia-*`` wheels, plus ``VOICE_CUDA_DLL_DIRS``.

    The variable (``os.pathsep``-separated) is for a CUDA toolkit or another environment's
    ``torch/lib`` when the wheels are not installed.
    """
    dirs = [Path(d) for d in os.environ.get(EXTRA_DIRS_ENV, "").split(os.pathsep)
            if d.strip() and Path(d).is_dir()]
    spec = importlib.util.find_spec("nvidia")
    if spec is None or not spec.submodule_search_locations:
        return dirs
    for root in spec.submodule_search_locations:
        for lib in _LIBS:
            for sub in ("bin", "lib"):
                candidate = Path(root) / lib / sub
                if candidate.is_dir():
                    dirs.append(candidate)
    return dirs


def prepare_cuda() -> bool:
    """Expose the NVIDIA DLLs and report whether CTranslate2 sees a CUDA device.

    Idempotent. Returns False (never raises) when there is no GPU, no driver or no libraries,
    so the caller can fall back to CPU.
    """
    global _prepared
    if _prepared is not None:
        return _prepared
    for directory in nvidia_bin_dirs():
        if sys.platform == "win32":
            os.add_dll_directory(str(directory))
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
    try:
        import ctranslate2

        _prepared = ctranslate2.get_cuda_device_count() > 0
    except Exception as exc:  # broken driver or library mismatch: run on CPU
        LOGGER.warning("CUDA unavailable for CTranslate2: %s", exc)
        _prepared = False
    return _prepared


def select_device(preferred: str) -> str:
    """``cuda`` when requested and usable, otherwise ``cpu``."""
    if preferred == "cuda" and prepare_cuda():
        return "cuda"
    return "cpu"
