"""Download every model the project runs on, ahead of the first call that needs it.

Without this the downloads happen lazily -- Jina v3 the first time the agent calls
``policy.search``, Whisper the first time an audio file is uploaded -- which turns a first
evaluation turn or a first demo upload into a multi-minute wait, or a failure offline.

    uv run python -X utf8 scripts/download_models.py              # rag + asr
    uv run python -X utf8 scripts/download_models.py --only rag   # one group
    uv run python -X utf8 scripts/download_models.py --check      # report, download nothing

Each group loads its model through the same code the runtime uses, so a model that loads
here is in the place the runtime looks for it. No model is required for the automatic
per-turn policy retrieval (``SUDO_POLICY_MODE=linked``, lexical); see README §3.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

GROUPS = ("rag", "asr", "diarization")
DEFAULT_GROUPS = ("rag", "asr")


def _rag(check: bool) -> str:
    """Jina v3 for the ``policy.search`` tool (pinned revision, CPU), plus passage cache."""
    from ecommerce_callcenter_agent.rag.model_encoders import MODELS, offline_model_dir
    from ecommerce_callcenter_agent.rag.selected import DEFAULT_DATA, DEFAULT_INDEX, SELECTED_MODEL

    spec = MODELS[SELECTED_MODEL]
    offline = offline_model_dir(SELECTED_MODEL, DEFAULT_DATA / "models-offline")
    cached = any((DEFAULT_DATA / "models").glob(
        "models--" + spec["id"].replace("/", "--")))
    if check:
        where = offline or (DEFAULT_DATA / "models" if cached else None)
        passages_ready = any((DEFAULT_DATA / "embeddings").glob("*.npz")) or any(
            (DEFAULT_DATA / "embeddings").rglob("*.npy"))
        if where and not passages_ready:
            return f"{SELECTED_MODEL}: weights at {where}, passage cache MISSING"
        return f"{SELECTED_MODEL}: " + (f"present at {where}" if where else "MISSING")
    try:
        import torch  # noqa: F401
    except ImportError:
        raise RuntimeError("the RAG encoder needs the rag-e5 extra: uv sync --extra rag-e5") from None
    if not DEFAULT_INDEX.exists():
        raise RuntimeError("policy index missing: run scripts/ingest_policy.py first")
    from ecommerce_callcenter_agent.rag.schemas import AccessContext, PolicyContext
    from ecommerce_callcenter_agent.rag.selected import EmbeddingPolicySearch

    # Building the search loads the encoder (downloading it if absent); one query then
    # encodes and caches every passage, which is the slow part of a first real call.
    search = EmbeddingPolicySearch(DEFAULT_INDEX)
    search.search_policy("chính sách đổi trả", context=PolicyContext(call_date="2026-10-15"),
                         top_k=1, access_context=AccessContext())
    return f"{SELECTED_MODEL}: ready ({spec['id']}@{spec['revision'][:8]})"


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


def _diarization(check: bool) -> str:
    """sherpa-onnx segmentation + speaker embedding, via the existing setup script."""
    target = ROOT / "models" / "diarization" / "sherpa-onnx"
    if check:
        return "sherpa-onnx: " + ("present" if target.exists() and any(target.iterdir())
                                  else "MISSING")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "download_diarization_models.py")],
                   check=True)
    return f"sherpa-onnx: ready at {target}"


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
            print(f"[ok]   {line}  ({time.perf_counter() - started:.0f}s)")
            failed += line.endswith("MISSING")
        except Exception as error:  # noqa: BLE001 - report every group, then fail once
            failed += 1
            print(f"[fail] {group}: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
