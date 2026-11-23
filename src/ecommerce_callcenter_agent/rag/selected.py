"""Search with a pinned neural encoder while reusing all existing RAG filters."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path

from .embeddings import EmbeddingIndex
from .model_encoders import CPUEncoder, MODELS, offline_model_dir
from .schemas import AccessContext, PolicyContext, SearchResult
from .search import PolicySearch

SELECTED_MODEL = "jina-v3"
SELECTED_MODE = "hybrid"
ROOT = Path(__file__).resolve().parents[3]
DEFAULT_INDEX = ROOT / "outputs" / "rag" / "index.json"
DEFAULT_DATA = ROOT / "data" / "rag"

@lru_cache(maxsize=None)
def _encoder(model: str, cache_dir: str, model_path: str | None) -> CPUEncoder:
    """One loaded copy of each model per process (about 2 GB each).

    Searches over different indexes or modes (dense, hybrid) encode with the same weights,
    so each building its own encoder only multiplied the same model in memory.
    """
    return CPUEncoder(model, Path(cache_dir), model_path=model_path)


class EmbeddingPolicySearch(PolicySearch):
    """PolicySearch with a selected encoder injected into its normal rank path."""

    def __init__(self, index_path: str | Path, *, model: str = SELECTED_MODEL,
                 mode: str = SELECTED_MODE, data_dir: str | Path = DEFAULT_DATA):
        if model not in MODELS:
            raise ValueError(f"model must be one of: {', '.join(sorted(MODELS))}")
        if mode not in ("dense", "hybrid"):
            raise ValueError("mode must be 'dense' or 'hybrid'")
        super().__init__(index_path, method="e5" if mode == "dense" else "hybrid")
        data_dir = Path(data_dir)
        offline_root = Path(os.environ.get("SUDO_RAG_OFFLINE_MODELS", data_dir / "models-offline"))
        model_path = offline_model_dir(model, offline_root)
        encoder = _encoder(model, str(data_dir / "models"),
                           str(model_path) if model_path is not None else None)
        if encoder.model.device.type != "cpu":
            raise RuntimeError("The selected RAG encoder must run on CPU")
        self._embedding_index = EmbeddingIndex(
            self.index_path, self.manifest, encoder=encoder,
            index_sha256=self.index_sha256,
            cache_dir=data_dir / "embeddings",
        )
        self.model_name = model
        self.mode = mode

@lru_cache(maxsize=4)
def _load_search(index_path: str, model: str, mode: str, data_dir: str, revision=None) -> EmbeddingPolicySearch:
    return EmbeddingPolicySearch(index_path, model=model, mode=mode, data_dir=data_dir)

def search_rag(query: str, *, context: PolicyContext, top_k: int = 5,
               access_context: AccessContext | None = None,
               index_path: str | Path = DEFAULT_INDEX,
               model: str = SELECTED_MODEL, mode: str = SELECTED_MODE,
               data_dir: str | Path = DEFAULT_DATA) -> SearchResult:
    """Reusable agent-facing retrieval function; pass trusted policy context.

    The model and dense/hybrid ranking are selected here. Linked remains the
    default for the legacy ``PolicySearch`` API; this explicit interface uses
    the benchmark winner, Jina v3 Hybrid (Linked + Dense, RRF k=60).
    """
    path = Path(index_path)
    try:
        stat = path.stat()
        revision = (stat.st_mtime_ns, stat.st_size)
    except FileNotFoundError:
        revision = None
    search = _load_search(str(path), model, mode, str(Path(data_dir)), revision)
    return search.search_policy(query, context=context, top_k=top_k,
                                access_context=access_context)
