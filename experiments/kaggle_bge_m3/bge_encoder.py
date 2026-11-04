"""Experimental BGE-M3 dense adapter; no labels or production changes."""
from pathlib import Path
import hashlib
import os
import time

from ecommerce_callcenter_agent.rag.embeddings import passage_key, unit_vectors

MODEL = "BAAI/bge-m3"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
WEIGHTS_SHA256 = "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"


def windows(tokenizer, chunk, max_tokens=2048, overlap=128):
    passage_key(chunk)  # Reject raw restricted text before tokenization.
    header = tokenizer.encode(chunk.title + "\n", add_special_tokens=False)[:128]
    body = tokenizer.encode(chunk.content, add_special_tokens=False, truncation=False)
    capacity = max_tokens - len(header) - tokenizer.num_special_tokens_to_add(False)
    if not 0 <= overlap < capacity:
        raise ValueError("Invalid window capacity/overlap")
    records, spans, start = [], [], 0
    while True:
        end = min(len(body), start + capacity)
        ids = tokenizer.build_inputs_with_special_tokens(header + body[start:end])
        records.append({"input_ids": ids, "attention_mask": [1] * len(ids)})
        spans.append([start, end])
        if end == len(body):
            break
        start += capacity - overlap
    return records, {"canonical_chunk_id": chunk.chunk_id, "body_tokens": len(body),
                     "window_spans": spans, "window_count": len(records),
                     "kind": "audit_metadata_only" if chunk.classification == "restricted" else "public_passage"}


class BGEEncoder:
    dimension = 1024

    def __init__(self, cache: Path, max_tokens=2048, batch_size=4):
        os.environ.setdefault("USE_TF", "0")
        os.environ.setdefault("USE_FLAX", "0")
        import torch
        import transformers
        import numpy
        import tokenizers
        from transformers import AutoModel, AutoTokenizer
        from huggingface_hub import hf_hub_download
        self.torch = torch
        torch.manual_seed(0)
        torch.set_num_threads(2)
        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        self.max_tokens, self.batch_size = max_tokens, batch_size
        self.encoding_ms, self.oom_retries = [], 0
        self.query_encoding_ms, self.passage_encoding_ms = [], []
        dtype = torch.float16 if self.device.startswith("cuda") else torch.float32
        started = time.perf_counter()
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION,
            cache_dir=str(cache), trust_remote_code=False)
        # This official revision only ships a PyTorch state dict, not safetensors.
        # Verify the pinned LFS SHA before restricted weights-only deserialization.
        weights = hf_hub_download(MODEL, filename="pytorch_model.bin", revision=REVISION,
                                  cache_dir=str(cache))
        digest = hashlib.sha256()
        with open(weights, "rb") as stream:
            for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != WEIGHTS_SHA256:
            raise ValueError("BGE weights SHA256 mismatch")
        self.model = AutoModel.from_pretrained(MODEL, revision=REVISION,
            cache_dir=str(cache), trust_remote_code=False, use_safetensors=False,
            weights_only=True, torch_dtype=dtype).to(self.device).eval()
        self.sync()
        self.load_ms = (time.perf_counter() - started) * 1000
        resolved = getattr(self.model.config, "_commit_hash", None)
        if resolved and resolved != REVISION:
            raise ValueError("Unexpected model revision")
        self.signature = {"model": MODEL, "revision": REVISION, "resolved_revision": resolved,
            "dimension": self.dimension, "pooling": "CLS", "normalize": True,
            "weights_file": "pytorch_model.bin", "weights_sha256": WEIGHTS_SHA256,
            "weights_only": True,
            "passage_prefix": "", "query_prefix": "", "max_tokens": max_tokens,
            "overlap_tokens": 128, "header_tokens_limit": 128,
            "chunk_score": "max-window-cosine", "device": self.device,
            "dtype": str(dtype), "batch_size": batch_size,
            "torch": torch.__version__, "transformers": transformers.__version__,
            "numpy": numpy.__version__, "tokenizers": tokenizers.__version__,
            "torch_threads": 2, "seed": 0}

    def sync(self):
        if self.device.startswith("cuda"):
            self.torch.cuda.synchronize()

    def passage_windows(self, chunk):
        return windows(self.tokenizer, chunk, self.max_tokens)

    def encode_windows(self, records):
        import numpy as np
        self.sync()
        started = time.perf_counter()
        result, position, size = [], 0, self.batch_size
        while position < len(records):
            batch = None
            try:
                batch = self.tokenizer.pad(records[position:position+size], padding=True,
                                           return_tensors="pt").to(self.device)
                with self.torch.inference_mode():
                    vector = self.model(**batch).last_hidden_state[:, 0].float()
                    encoded = unit_vectors(vector.cpu().numpy())
                result.append(encoded)
                position += len(encoded)
                del vector, batch
            except self.torch.cuda.OutOfMemoryError:
                del batch
                self.torch.cuda.empty_cache()
                self.oom_retries += 1
                if size == 1:
                    raise RuntimeError("BGE OOM at batch=1; rerun with smaller --max-tokens (no evidence skipped)")
                size = max(1, size // 2)
                self.batch_size = size
        self.sync()
        elapsed = (time.perf_counter() - started) * 1000
        self.encoding_ms.append(elapsed)
        return np.concatenate(result)

    def encode_query(self, query):
        # Window even an unusually long query; no silent truncation.
        from ecommerce_callcenter_agent.rag.schemas import PolicyChunk
        started = time.perf_counter()
        chunk = PolicyChunk("QUERY", "", "", "", query, None, "public")
        records, _ = windows(self.tokenizer, chunk, self.max_tokens)
        vector = unit_vectors(self.encode_windows(records).mean(axis=0, keepdims=True))[0]
        self.query_encoding_ms.append((time.perf_counter() - started) * 1000)
        return vector

    def runtime(self):
        cuda = self.torch.cuda
        return {"load_ms": self.load_ms, "oom_retries": self.oom_retries,
                "effective_batch_size": self.batch_size,
                "gpu_name": cuda.get_device_name(0) if cuda.is_available() else None,
                "peak_allocated_bytes": cuda.max_memory_allocated() if cuda.is_available() else None,
                "peak_reserved_bytes": cuda.max_memory_reserved() if cuda.is_available() else None}
