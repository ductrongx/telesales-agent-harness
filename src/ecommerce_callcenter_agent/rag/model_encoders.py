"""Pinned CPU encoders used by the selected RAG backends."""
from __future__ import annotations

import os
import time
import json
import logging
from contextlib import contextmanager
from pathlib import Path

MODELS = {
    "bge-m3": {"id": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"},
    "jina-v3": {"id": "jinaai/jina-embeddings-v3", "revision": "b9fed2067a3fa4b079d81676cae638cf33b65c8a"},
}

ENCODER_CACHE_ABI = 1


@contextmanager
def _quiet_jina_loader_messages():
    """Hide known loader messages without changing the pinned tokenizer or pooling."""
    messages = {
        "sentence_transformers.SentenceTransformer":
            ("No sentence-transformers model found with name",),
        "transformers.configuration_utils": ("`torch_dtype` is deprecated!",),
        "transformers.modeling_utils": ("`torch_dtype` is deprecated!",),
        "transformers.tokenization_utils_base":
            ("with an incorrect regex pattern:",),
    }

    class _LoaderMessageFilter(logging.Filter):
        def __init__(self, prefixes):
            super().__init__()
            self.prefixes = prefixes

        def filter(self, record):
            return not any(message in record.getMessage() for message in self.prefixes)

    installed = []
    try:
        for name, prefixes in messages.items():
            logger = logging.getLogger(name)
            message_filter = _LoaderMessageFilter(prefixes)
            logger.addFilter(message_filter)
            installed.append((logger, message_filter))
        yield
    finally:
        for logger, message_filter in installed:
            logger.removeFilter(message_filter)


def offline_model_dir(name: str, root: str | Path | None = None) -> Path | None:
    """Return a verified packaged model directory, if one is installed.

    A present but invalid offline package is an error: silently falling back to
    Hugging Face would violate the caller's expectation of offline loading.
    """
    spec = MODELS[name]
    configured = root or os.environ.get("SUDO_RAG_OFFLINE_MODELS")
    if configured is None:
        return None
    package = Path(configured).expanduser() / name
    manifest_path = package / "manifest.json"
    if not manifest_path.is_file():
        if package.exists():
            raise FileNotFoundError(f"Offline model package manifest missing: {manifest_path}")
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("model_id") != spec["id"] or manifest.get("revision") != spec["revision"]:
        raise ValueError(f"Offline package at {package} does not match pinned {name} revision")
    model_dir = package / "model"
    if not (model_dir / "config.json").is_file():
        raise FileNotFoundError(f"Offline model weights/config are missing: {model_dir}")
    return model_dir

def _cached_revision_present(cache_dir: str | Path, model_id: str, revision: str) -> bool:
    """Whether the pinned Hugging Face snapshot is already downloaded in ``cache_dir``."""
    repo_dir = Path(cache_dir) / ("models--" + model_id.replace("/", "--")) / "snapshots" / revision
    return (repo_dir / "config.json").is_file()


class CPUEncoder:
    """Use each model's published sentence-transformer pooling/task behavior."""
    def __init__(self, name, cache_dir, max_length=512, *, model_path=None):
        spec = MODELS[name]
        local_path = Path(model_path) if model_path is not None else None
        local_only = local_path is not None
        cached_locally = not local_only and _cached_revision_present(cache_dir, spec["id"], spec["revision"])
        if local_only:
            # Transformers snapshots custom modules under this writable local
            # path, so offline loads do not depend on a per-user HF cache.
            module_cache = local_path.parent.parent / ".transformers_modules"
            os.environ["HF_MODULES_CACHE"] = str(module_cache)
            if name == "jina-v3":
                # Jina's pinned auto_map resolves relative imports under this
                # module namespace when the source model is a local directory.
                # Seed it from the same packaged, hash-verified custom code.
                module_package = module_cache / "transformers_modules" / "model"
                module_package.mkdir(parents=True, exist_ok=True)
                for init_file in (module_cache / "transformers_modules" / "__init__.py",
                                  module_package / "__init__.py"):
                    init_file.touch(exist_ok=True)
                for source_file in local_path.glob("*.py"):
                    target_file = module_package / source_file.name
                    if not target_file.exists():
                        import shutil
                        shutil.copy2(source_file, target_file)
        import torch
        import numpy as np
        import transformers
        import sentence_transformers
        import tokenizers
        from sentence_transformers import SentenceTransformer

        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        torch.set_num_threads(2)
        started = time.perf_counter()
        if name == "bge-m3":
            from transformers import AutoModel, AutoTokenizer
            source = str(local_path) if local_only else spec["id"]
            common = {"trust_remote_code": False, "local_files_only": local_only or cached_locally}
            if not local_only:
                common.update(revision=spec["revision"], cache_dir=str(cache_dir))
            try:
                self.tokenizer = AutoTokenizer.from_pretrained(source, **common)
                self.model = AutoModel.from_pretrained(source, **common).to("cpu").eval()
            except Exception:
                if not cached_locally or local_only:
                    raise
                common["local_files_only"] = False
                self.tokenizer = AutoTokenizer.from_pretrained(source, **common)
                self.model = AutoModel.from_pretrained(source, **common).to("cpu").eval()
            self.max_length = max_length
        elif name == "jina-v3":
            source = str(local_path) if local_only else spec["id"]
            options = {"device": "cpu", "trust_remote_code": True,
                       "local_files_only": local_only or cached_locally}
            if not local_only:
                options.update(revision=spec["revision"], cache_folder=str(cache_dir))
            with _quiet_jina_loader_messages():
                try:
                    self.model = SentenceTransformer(source, **options)
                except Exception:
                    if not cached_locally or local_only:
                        raise
                    options["local_files_only"] = False
                    self.model = SentenceTransformer(source, **options)
            self.tokenizer = self.model.tokenizer
            # EmbeddingIndex includes this value in its deterministic cache key.
            self.max_length = min(max_length, int(self.model.max_seq_length))
            self.model.max_seq_length = self.max_length
            self.model.prompts = {"retrieval.query": "", "retrieval.passage": ""}
        else:
            raise ValueError(f"Unsupported embedding model: {name}")
        self.load_ms = (time.perf_counter() - started) * 1000
        self.name = name
        self.dimension = 1024 if name == "bge-m3" else self.model.get_sentence_embedding_dimension()
        self.task = "retrieval.query" if name == "jina-v3" else None
        self.signature = {"model": spec["id"], "revision": spec["revision"],
            "dimension": self.dimension, "device": "cpu", "dtype": "float32",
            "max_length": self.max_length, "pooling": "CLS" if name == "bge-m3" else "model SentenceTransformer modules",
            "normalize": True, "query_task": self.task or "model default",
            "passage_task": "retrieval.passage" if self.task else "model default",
            "torch": torch.__version__, "transformers": transformers.__version__,
            "sentence_transformers": sentence_transformers.__version__, "numpy": np.__version__,
            "torch_threads": 2}
        # Passage caches are portable between CPU hosts. The cache ABI and
        # semantic encoder settings are strict; paths, OS, and CPU/CUDA wheel
        # build tags are intentionally excluded. Revisions and index hashes
        # still prevent using vectors from a different model or corpus.
        self.cache_signature = {
            "abi": ENCODER_CACHE_ABI,
            "model": spec["id"], "revision": spec["revision"],
            "dimension": self.dimension, "dtype": "float32", "device": "cpu",
            "max_length": self.max_length,
            "pooling": self.signature["pooling"], "normalize": True,
            "query_task": self.task or "model default",
            "passage_task": "retrieval.passage" if self.task else "model default",
            "preprocessing": "title-newline-content, token windows, overlap=min(64,max(0,capacity//8)); v1",
            "chunk_score": "max-window-cosine",
            "torch_version": torch.__version__.split("+", 1)[0],
            "transformers_version": transformers.__version__,
            "sentence_transformers_version": sentence_transformers.__version__,
            "tokenizers_version": tokenizers.__version__,
        }

    def passage_windows(self, chunk):
        from ecommerce_callcenter_agent.rag.embeddings import passage_key
        passage_key(chunk)
        # Cover each passage with overlapping windows, retaining one canonical BTC ID.
        text = chunk.title + "\n" + chunk.content
        ids = self.tokenizer.encode(text, add_special_tokens=False, truncation=False)
        prefix_tokens=0
        if self.name == "jina-v3":
            prefix_tokens=len(self.tokenizer.encode("Represent the document for retrieval: ",add_special_tokens=False))
        capacity=self.max_length-2-prefix_tokens
        overlap=min(64,max(0,capacity//8))
        step=max(1,capacity-overlap)
        spans=[]; records=[]; start=0
        while True:
            end=min(len(ids),start+capacity)
            piece=ids[start:end]
            if self.name == "bge-m3":
                token_ids=self.tokenizer.build_inputs_with_special_tokens(piece)
                records.append({"input_ids":token_ids,"attention_mask":[1]*len(token_ids)})
            else:
                records.append({"text":self.tokenizer.decode(piece,skip_special_tokens=True)})
            spans.append([start,end])
            if end==len(ids): break
            start+=step
        return records, {
            "canonical_chunk_id": chunk.chunk_id, "window_count": len(records),
            "window_spans": spans,
            "kind": "audit_metadata_only" if chunk.classification == "restricted" else "public_passage"}

    def encode_windows(self, records):
        import numpy as np
        if self.name == "bge-m3":
            vectors=[]
            for start in range(0,len(records),2):
                batch=self.tokenizer.pad(records[start:start+2],padding=True,return_tensors="pt")
                import torch
                with torch.inference_mode():
                    hidden=self.model(**batch).last_hidden_state[:,0].float()
                    vec=torch.nn.functional.normalize(hidden,p=2,dim=1).cpu().numpy()
                vectors.append(vec)
            return np.concatenate(vectors).astype(np.float32)
        texts = [r["text"] for r in records]
        kwargs = {"batch_size": 2, "show_progress_bar": False,
                  "convert_to_numpy": True, "normalize_embeddings": True}
        if self.name == "jina-v3":
            kwargs.update(task="retrieval.passage")
        return self.model.encode(texts, **kwargs).astype(np.float32)

    def encode_query(self, query):
        if self.name == "bge-m3":
            ids=self.tokenizer.encode(query,add_special_tokens=False,truncation=False)
            records=[]
            for start in range(0,max(1,len(ids)),self.max_length-2):
                token_ids=self.tokenizer.build_inputs_with_special_tokens(ids[start:start+self.max_length-2])
                records.append({"input_ids":token_ids,"attention_mask":[1]*len(token_ids)})
            vectors=self.encode_windows(records)
            import numpy as np
            vector=vectors.mean(axis=0)
            return vector/(np.linalg.norm(vector) or 1)
        kwargs = {"convert_to_numpy": True, "normalize_embeddings": True,
                  "show_progress_bar": False}
        if self.name == "jina-v3":
            kwargs.update(task="retrieval.query", prompt_name="retrieval.query")
        return self.model.encode([query], **kwargs)[0]

    def runtime(self):
        import psutil
        memory=psutil.Process().memory_info()
        return {"load_ms": self.load_ms, "rss_bytes": memory.rss,
                "peak_rss_bytes": getattr(memory,"peak_wset",memory.rss),
                "device": "cpu"}
