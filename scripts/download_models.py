"""Prepare individual RAG and diarization assets, or a legacy Whisper installation.

For the current API and BTC ASR runner, use scripts/setup.py. Both use Zipformer.

    uv run python -X utf8 scripts/download_models.py              # rag + asr
    uv run python -X utf8 scripts/download_models.py --only rag   # one group
    uv run python -X utf8 scripts/download_models.py --check      # report, download nothing

Each group loads its model through the same code the runtime uses, so a model that loads
here is in the place the runtime looks for it. No model is required for the automatic
per-turn policy retrieval (``SUDO_POLICY_MODE=linked``, lexical); see README §3.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

GROUPS = ("rag", "asr", "diarization")
DEFAULT_GROUPS = ("rag", "asr")


def _rag(check: bool, *, use_runtime_config: bool = False) -> str:
    """Prepare the CPU encoder and passage cache for policy.search."""
    from ecommerce_callcenter_agent.rag.model_encoders import MODELS, offline_model_dir
    from ecommerce_callcenter_agent.rag.selected import DEFAULT_DATA, DEFAULT_INDEX, SELECTED_MODE, SELECTED_MODEL

    model, mode, index = SELECTED_MODEL, SELECTED_MODE, DEFAULT_INDEX
    if use_runtime_config:
        model = os.environ.get("SUDO_RAG_MCP_MODEL", model)
        mode = os.environ.get("SUDO_RAG_MCP_MODE", mode)
        index = Path(os.environ.get("SUDO_RAG_INDEX", index))
        if model not in {"linked", *MODELS} or mode not in {"dense", "hybrid"} or (model == "linked" and mode != "hybrid"):
            raise RuntimeError("invalid SUDO_RAG_MCP_MODEL or SUDO_RAG_MCP_MODE")
    if not index.is_file():
        return f"policy index at {index} MISSING"
    if model == "linked":
        return "linked: lexical retrieval, no encoder download"
    spec = MODELS[model]
    offline = offline_model_dir(model, Path(os.environ.get("SUDO_RAG_OFFLINE_MODELS", DEFAULT_DATA / "models-offline")))
    if check:
        snapshot = (DEFAULT_DATA / "models" / ("models--" + spec["id"].replace("/", "--"))
                    / "snapshots" / spec["revision"])
        where = offline or snapshot
        has_weights = any(path.is_file() and path.stat().st_size for pattern in ("*.safetensors", "pytorch_model*.bin")
                          for path in where.glob(pattern))
        passages_ready = any((DEFAULT_DATA / "embeddings").glob("*.npz")) or any(
            (DEFAULT_DATA / "embeddings").rglob("*.npy"))
        if not (where / "config.json").is_file() or not has_weights:
            return f"{model}: weights at {where} MISSING"
        if not passages_ready:
            return f"{model}: weights at {where}, passage cache MISSING"
        return f"{model}: present at {where}"
    try:
        import torch  # noqa: F401
    except ImportError:
        raise RuntimeError("the RAG encoder needs the project dependencies; run uv sync --locked") from None
    from ecommerce_callcenter_agent.rag.schemas import AccessContext, PolicyContext
    from ecommerce_callcenter_agent.rag.selected import EmbeddingPolicySearch

    # Building the search loads the encoder (downloading it if absent); one query then
    # encodes and caches every passage, which is the slow part of a first real call.
    search = EmbeddingPolicySearch(index, model=model, mode=mode)
    search.search_policy("chính sách đổi trả", context=PolicyContext(call_date="2026-10-15"),
                         top_k=1, access_context=AccessContext())
    return f"{model}: ready ({spec['id']}@{spec['revision'][:8]})"


def _asr(check: bool, model: str) -> str:
    """faster-whisper weights, in the Hugging Face cache the runtime loads from by name."""
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        raise RuntimeError("ASR needs the audio extra: uv sync --extra audio") from None
    try:
        path = download_model(model, local_files_only=check)
    except Exception:  # noqa: BLE001 - huggingface_hub raises several types for "not cached"
        if check:
            return f"whisper-{model}: MISSING"
        raise
    return f"whisper-{model}: {'present' if check else 'ready'} at {path}"


def _diarization(check: bool, *, use_runtime_config: bool = False) -> str:
    """Prepare the configured speaker segmentation and embedding files."""
    from ecommerce_callcenter_agent.audio.diarization import DiarizationConfig

    config = DiarizationConfig()
    if use_runtime_config:
        from ecommerce_callcenter_agent.api.settings import Settings

        config = Settings.from_env().audio_diarization_config()
    target = config.resolved_model_dir()
    backend = "pyannote" if config.backend == "pyannote" else "sherpa-onnx"
    if check:
        required = ["nemo_en_titanet_small.onnx"]
        if config.backend != "sherpa-onnx-windowed":
            required.append("sherpa-onnx-pyannote-segmentation-3-0/model.onnx")
        if backend == "pyannote":
            required = ["speaker-diarization-3.1/config.yaml", "segmentation-3.0/pytorch_model.bin",
                        "pyannote-wespeaker-voxceleb-resnet34-LM/pytorch_model.bin"]
        missing = [name for name in required if not (target / name).is_file()]
        return f"{backend}: {', '.join(missing)} at {target} MISSING" if missing else f"{backend}: present at {target}"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "download_diarization_models.py"),
                    "--backend", backend, "--model-dir", str(target)], check=True)
    return f"{backend}: ready at {target}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=GROUPS,
                        help=f"groups to fetch (default: {' '.join(DEFAULT_GROUPS)})")
    parser.add_argument("--all", action="store_true", help="every group, diarization included")
    parser.add_argument("--asr-model", default="small", help="Whisper size or id (default: small)")
    parser.add_argument("--check", action="store_true", help="report what is present; download nothing")
    args = parser.parse_args(argv)
    groups = GROUPS if args.all else (args.only or DEFAULT_GROUPS)
    jobs = {"rag": lambda: _rag(args.check), "asr": lambda: _asr(args.check, args.asr_model),
            "diarization": lambda: _diarization(args.check)}
    failed = 0
    for group in groups:
        started = time.perf_counter()
        try:
            line = jobs[group]()
            missing = line.endswith("MISSING")
            print(f"{'[fail]' if missing else '[ok]  '} {line}  ({time.perf_counter() - started:.0f}s)")
            failed += missing
        except Exception as error:  # noqa: BLE001 - report every group, then fail once
            failed += 1
            print(f"[fail] {group}: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
