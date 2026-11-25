"""Realtime hotline voice: STT → AgentRuntime → TTS over WebRTC (VOICE_REALTIME_DESIGN.md)."""
from __future__ import annotations

import ctypes
import importlib.util
import os
import sys
from pathlib import Path


def _pin_windows_ort_dlls() -> None:
    """Pin sherpa-onnx's bundled ORT + CUDA runtime DLLs before any submodule imports ``onnxruntime``."""
    if sys.platform != "win32":
        return
    spec = importlib.util.find_spec("sherpa_onnx")
    if spec is None or not spec.submodule_search_locations:
        return
    lib_dir = Path(next(iter(spec.submodule_search_locations))) / "lib"
    ort_dll = lib_dir / "onnxruntime.dll"
    if not ort_dll.is_file():
        return
    if (lib_dir / "onnxruntime_providers_cuda.dll").is_file():
        from .gpu import nvidia_bin_dirs

        for directory in nvidia_bin_dirs():
            os.add_dll_directory(str(directory))
            os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
    os.add_dll_directory(str(lib_dir))
    os.environ["PATH"] = str(lib_dir) + os.pathsep + os.environ.get("PATH", "")
    ctypes.WinDLL(str(ort_dll))
    shared = lib_dir / "onnxruntime_providers_shared.dll"
    if shared.is_file():
        ctypes.WinDLL(str(shared))


_pin_windows_ort_dlls()

