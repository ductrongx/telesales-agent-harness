"""Pinned CPU encoders used by the selected RAG backends."""
from __future__ import annotations

import os
import time

MODELS = {
    "bge-m3": {"id": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"},
    "jina-v3": {"id": "jinaai/jina-embeddings-v3", "revision": "b9fed2067a3fa4b079d81676cae638cf33b65c8a"},
}

class CPUEncoder:
    """Use each model's published sentence-transformer pooling/task behavior."""
    def __init__(self, name, cache_dir, max_length=512):
        import torch
        import numpy as np
        import transformers
        import sentence_transformers
        from sentence_transformers import SentenceTransformer

        spec = MODELS[name]
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        torch.set_num_threads(2)
        started = time.perf_counter()
        if name == "bge-m3":
            from transformers import AutoModel, AutoTokenizer
            self.tokenizer = AutoTokenizer.from_pretrained(spec["id"], revision=spec["revision"],
                cache_dir=str(cache_dir), trust_remote_code=False)
            self.model = AutoModel.from_pretrained(spec["id"], revision=spec["revision"],
                cache_dir=str(cache_dir), trust_remote_code=False).to("cpu").eval()
            self.max_length = max_length
        elif name == "jina-v3":
            self.model = SentenceTransformer(spec["id"], revision=spec["revision"],
                cache_folder=str(cache_dir), device="cpu", trust_remote_code=True)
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
        self.query_encoding_ms, self.encoding_ms = [], []
        self.signature = {"model": spec["id"], "revision": spec["revision"],
            "dimension": self.dimension, "device": "cpu", "dtype": "float32",
            "max_length": self.max_length, "pooling": "CLS" if name == "bge-m3" else "model SentenceTransformer modules",
            "normalize": True, "query_task": self.task or "model default",
            "passage_task": "retrieval.passage" if self.task else "model default",
            "torch": torch.__version__, "transformers": transformers.__version__,
            "sentence_transformers": sentence_transformers.__version__, "numpy": np.__version__,
            "torch_threads": 2}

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

    def encode_windows(self, records, *, track=True):
        import numpy as np
        started = time.perf_counter()
        if self.name == "bge-m3":
            vectors=[]
            for start in range(0,len(records),2):
                batch=self.tokenizer.pad(records[start:start+2],padding=True,return_tensors="pt")
                import torch
                with torch.inference_mode():
                    hidden=self.model(**batch).last_hidden_state[:,0].float()
                    vec=torch.nn.functional.normalize(hidden,p=2,dim=1).cpu().numpy()
                vectors.append(vec)
            out=np.concatenate(vectors).astype(np.float32)
            if track: self.encoding_ms.append((time.perf_counter()-started)*1000)
            return out
        texts = [r["text"] for r in records]
        kwargs = {"batch_size": 2, "show_progress_bar": False,
                  "convert_to_numpy": True, "normalize_embeddings": True}
        if self.name == "jina-v3":
            kwargs.update(task="retrieval.passage")
        out = self.model.encode(texts, **kwargs).astype(np.float32)
        if track: self.encoding_ms.append((time.perf_counter() - started) * 1000)
        return out

    def encode_query(self, query):
        started = time.perf_counter()
        if self.name == "bge-m3":
            ids=self.tokenizer.encode(query,add_special_tokens=False,truncation=False)
            records=[]
            for start in range(0,max(1,len(ids)),self.max_length-2):
                token_ids=self.tokenizer.build_inputs_with_special_tokens(ids[start:start+self.max_length-2])
                records.append({"input_ids":token_ids,"attention_mask":[1]*len(token_ids)})
            vectors=self.encode_windows(records,track=False)
            import numpy as np
            vector=vectors.mean(axis=0); vector=vector/(np.linalg.norm(vector) or 1)
            self.query_encoding_ms.append((time.perf_counter()-started)*1000)
            return vector
        kwargs = {"convert_to_numpy": True, "normalize_embeddings": True,
                  "show_progress_bar": False}
        if self.name == "jina-v3":
            kwargs.update(task="retrieval.query", prompt_name="retrieval.query")
        vector = self.model.encode([query], **kwargs)[0]
        self.query_encoding_ms.append((time.perf_counter() - started) * 1000)
        return vector

    def runtime(self):
        import psutil
        memory=psutil.Process().memory_info()
        return {"load_ms": self.load_ms, "rss_bytes": memory.rss,
                "peak_rss_bytes": getattr(memory,"peak_wset",memory.rss),
                "device": "cpu"}
