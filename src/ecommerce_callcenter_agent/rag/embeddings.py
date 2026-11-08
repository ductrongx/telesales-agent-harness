"""Optional CPU E5 encoder and persistent, content-addressed passage vectors.

Only already projected candidates enter this module. Restricted audit records
are represented by their safe section title alone, never their original text.
No QA files, labels, provider APIs, or vector database are used.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from uuid import uuid4
from zipfile import BadZipFile

from .schemas import PolicyChunk

MODEL_ID = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MAX_TOKENS = 512
WINDOW_OVERLAP = 64
CACHE_VERSION = 2


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def passage_key(chunk: PolicyChunk) -> str:
    if chunk.classification == "restricted" and chunk.content:
        raise ValueError("Raw restricted content is forbidden in the embedding cache")
    return fingerprint([chunk.chunk_id, chunk.title, chunk.content, chunk.classification])


def unit_vectors(values):
    import numpy as np
    values = np.asarray(values, dtype=np.float32)
    if values.ndim != 2 or not np.isfinite(values).all():
        raise ValueError("Embeddings must be a finite matrix")
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    if (norms <= 0).any():
        raise ValueError("Cannot normalize a zero embedding")
    return values / norms


class E5Encoder:
    dimension = 384

    def __init__(self, model_cache: Path):
        try:
            import torch
            import transformers
            import numpy
            import tokenizers
            from transformers import AutoModel, AutoTokenizer
        except ImportError as exc:
            raise ImportError("E5 requires the optional extra: uv sync --extra rag-e5") from exc
        self.torch = torch
        self.threads = 2
        torch.set_num_threads(self.threads)
        self.tokenizer = AutoTokenizer.from_pretrained(
            MODEL_ID, revision=MODEL_REVISION, cache_dir=str(model_cache), trust_remote_code=False)
        self.model = AutoModel.from_pretrained(
            MODEL_ID, revision=MODEL_REVISION, cache_dir=str(model_cache),
            trust_remote_code=False, use_safetensors=True).to("cpu").eval()
        self.signature = {"model": MODEL_ID, "revision": MODEL_REVISION, "dimension": self.dimension,
                          "max_tokens": MAX_TOKENS, "overlap_tokens": WINDOW_OVERLAP,
                          "pooling": "attention-mask-mean", "normalize": True,
                          "chunk_score": "max-window-cosine", "passage_prefix": "passage: ",
                          "query_prefix": "query: ", "dtype": "float32", "device": "cpu",
                          "torch": torch.__version__, "transformers": transformers.__version__,
                          "numpy": numpy.__version__, "tokenizers": tokenizers.__version__,
                          "window_header_tokens_limit": 128,
                          "torch_threads": self.threads}

    def passage_windows(self, chunk: PolicyChunk) -> tuple[list[dict], dict]:
        passage_key(chunk)  # Fail before tokenization if a caller supplies raw restricted text.
        # Repeat the safe section title in every window, including table tails.
        header = self.tokenizer.encode("passage: " + chunk.title + "\n", add_special_tokens=False)
        header = header[:128]
        body = self.tokenizer.encode(chunk.content, add_special_tokens=False, truncation=False)
        capacity = MAX_TOKENS - self.tokenizer.num_special_tokens_to_add(pair=False) - len(header)
        step = max(1, capacity - WINDOW_OVERLAP)
        windows, spans = [], []
        start = 0
        while True:
            end = min(len(body), start + capacity)
            ids = self.tokenizer.build_inputs_with_special_tokens(header + body[start:end])
            if len(ids) > MAX_TOKENS:
                raise ValueError("E5 window exceeds the model token limit")
            windows.append({"input_ids": ids, "attention_mask": [1] * len(ids)})
            spans.append([start, end])
            if end == len(body):
                break
            start += step
        return windows, {"body_tokens": len(body), "window_spans": spans,
                         "window_count": len(windows), "canonical_chunk_id": chunk.chunk_id,
                         "kind": "audit_metadata_only" if chunk.classification == "restricted" else "public_passage"}

    def encode_windows(self, windows: list[dict]):
        import numpy as np
        vectors = []
        for start in range(0, len(windows), 16):
            batch = self.tokenizer.pad(windows[start:start+16], padding=True, return_tensors="pt")
            with self.torch.inference_mode():
                hidden = self.model(**batch).last_hidden_state
                mask = batch["attention_mask"].unsqueeze(-1)
                pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
            vectors.append(pooled.cpu().numpy())
        return unit_vectors(np.concatenate(vectors, axis=0))

    def encode_query(self, query: str):
        inputs = self.tokenizer("query: " + query, max_length=MAX_TOKENS, truncation=True)
        return self.encode_windows([{"input_ids": inputs["input_ids"],
                                     "attention_mask": inputs["attention_mask"]}])[0]


class EmbeddingIndex:
    """Atomic npz snapshots; cache identity includes exact sanitized index bytes.

    Entries are keyed by canonical ID AND projected text, since the same ID may
    have a different historical/public projection for a different business date.
    The artifact stores vectors/hashes/window spans, not raw policy passages.
    """
    def __init__(self, index_path: Path, manifest: dict, *, encoder=None, index_sha256=None,
                 cache_dir: Path | None = None):
        import numpy as np
        self.index_path = Path(index_path)
        self.encoder = encoder or E5Encoder(self.index_path.parent / "e5-model")
        self.config = {"cache_version": CACHE_VERSION,
                       "index_sha256": index_sha256 or hashlib.sha256(self.index_path.read_bytes()).hexdigest(),
                       "corpus_sha256": manifest["corpus_sha256"],
                       "parser_version": manifest["parser_version"],
                       "encoder": getattr(self.encoder, "cache_signature", self.encoder.signature)}
        self.cache_key = fingerprint(self.config)
        cache_root = Path(cache_dir) if cache_dir else self.index_path.parent / "e5-cache"
        self.path = cache_root / (self.cache_key + ".npz")
        self.entries = {}
        self.vectors = np.empty((0, self.encoder.dimension), dtype=np.float32)
        self.loaded_from_cache = False
        self.rebuilt_corrupt_cache = False
        self._lock = RLock()
        if self.path.exists():
            try:
                with np.load(self.path, allow_pickle=False) as archive:
                    stored = json.loads(str(archive["metadata"].item()))
                    vectors = archive["vectors"]
                if stored["config"] != self.config or vectors.shape != (stored["row_count"], self.encoder.dimension):
                    raise ValueError("Cache identity or shape mismatch")
                if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4):
                    raise ValueError("Invalid normalized embeddings")
                entries = stored["entries"]
                covered = []
                for entry in entries.values():
                    start, end = entry["rows"]
                    if not 0 <= start < end <= len(vectors) or end - start != entry["window_count"]:
                        raise ValueError("Invalid canonical chunk/window mapping")
                    covered.extend(range(start, end))
                if sorted(covered) != list(range(len(vectors))):
                    raise ValueError("Duplicate or unmapped embedding rows")
                self.entries, self.vectors = entries, vectors.astype(np.float32)
                self.loaded_from_cache = True
            except (ValueError, KeyError, TypeError, OSError, EOFError, BadZipFile):
                # Recompute invalid numeric artifacts; never unpickle cache data.
                self.rebuilt_corrupt_cache = True

    def prepare(self, chunks: list[PolicyChunk]) -> None:
        import numpy as np
        with self._lock:
            missing = {passage_key(c): c for c in chunks if passage_key(c) not in self.entries}
            if not missing:
                return
            windows, planned = [], []
            for key, chunk in missing.items():
                records, metadata = self.encoder.passage_windows(chunk)
                planned.append((key, len(windows), len(windows) + len(records), metadata))
                windows.extend(records)
            new_vectors = unit_vectors(self.encoder.encode_windows(windows))
            if new_vectors.shape != (len(windows), self.encoder.dimension):
                raise ValueError("Encoder returned an invalid vector shape")
            offset = len(self.vectors)
            for key, start, end, metadata in planned:
                self.entries[key] = dict(metadata, rows=[offset+start, offset+end])
            self.vectors = np.concatenate([self.vectors, new_vectors], axis=0)
            self._save()

    def _save(self):
        import numpy as np
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
        created = False
        try:
            with temporary.open("xb") as stream:
                created = True
                metadata = {"config": self.config, "entries": self.entries, "row_count": len(self.vectors)}
                np.savez_compressed(stream, vectors=self.vectors, metadata=json.dumps(metadata, sort_keys=True))
            os.replace(temporary, self.path)
        finally:
            if created:
                temporary.unlink(missing_ok=True)

    def rank(self, query: str, chunks: list[PolicyChunk]) -> list[tuple[PolicyChunk, float]]:
        import numpy as np
        with self._lock:
            self.prepare(chunks)
            query_vector = unit_vectors(np.asarray(self.encoder.encode_query(query)).reshape(1, -1))[0]
            ranked = []
            for chunk in chunks:
                entry = self.entries[passage_key(chunk)]
                start, end = entry["rows"]
                # One score/ID per canonical BTC chunk, regardless of windows.
                score = float(np.max(self.vectors[start:end] @ query_vector))
                ranked.append((chunk, score))
            return sorted(ranked, key=lambda item: (-item[1], item[0].chunk_id))

    def diagnostics(self) -> dict:
        return {"cache_key": self.cache_key, "cache_path": str(self.path),
                "loaded_from_cache": self.loaded_from_cache,
                "rebuilt_corrupt_cache": self.rebuilt_corrupt_cache,
                "variant_count": len(self.entries), "window_count": len(self.vectors),
                "multi_window_variant_count": sum(e["window_count"] > 1 for e in self.entries.values()),
                "canonical_chunk_count": len({e["canonical_chunk_id"] for e in self.entries.values()}),
                **self.config}


def reciprocal_rank_fusion(rankings: list[list[tuple[PolicyChunk, float]]], k: int = 60):
    """Equal-weight RRF with 1-based ranks, deduplication and stable ID ties."""
    if k < 1:
        raise ValueError("RRF k must be positive")
    scores, chunks = {}, {}
    for ranking in rankings:
        seen = set()
        for chunk, _ in ranking:
            if chunk.chunk_id in seen:
                continue
            seen.add(chunk.chunk_id)
            rank = len(seen)
            chunks[chunk.chunk_id] = chunk
            scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1 / (k + rank)
    return sorted(((chunks[key], score) for key, score in scores.items()),
                  key=lambda item: (-item[1], item[0].chunk_id))
