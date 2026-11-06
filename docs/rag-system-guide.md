# Policy RAG

The RAG package builds a versioned JSON index from `dataset/btc/policy`, then applies the existing access, date, version, and applicability filters before ranking. The legacy `PolicySearch()` default remains Linked BM25. No vector database is used.

## Selected CPU embedding backend

`search_rag()` defaults to Jina Embeddings v3 Hybrid: Linked BM25 plus dense retrieval fused with RRF `k=60`. Model revisions are pinned in `src/ecommerce_callcenter_agent/rag/model_encoders.py`. BGE-M3 is available with `model="bge-m3"`. Model files and embedding caches are stored under `data/rag/`.

The Kaggle CPU benchmark on 99 policy chunks and 60 BTC questions measured Jina Hybrid Recall@5 93.2%, multi-hop full@5 83.3%, p50/p95 287.9/360.5 ms, and 4.31 GiB peak RSS. BGE-M3 Hybrid measured Recall@5 91.5%, multi-hop full@5 66.7%, p50/p95 245.2/318.4 ms, and 3.37 GiB peak RSS. Kaggle had 4 logical CPUs and 31.4 GiB RAM; measure again on SUDO M1 before routing production traffic. The BTC set is development data, not held-out validation.

## Setup

Use Python 3.12+ and install the `rag-e5` optional dependencies for neural search. Build or refresh the policy index from the repository root:

```powershell
uv sync --locked --extra rag-e5
uv run python scripts/ingest_policy.py
```

The default index is `outputs/rag/index.json`. First model use needs Hugging Face network access. Snapshots and vector caches go under ignored `data/rag/`.

## Importable search API

```python
from ecommerce_callcenter_agent.rag import PolicyContext, search_rag

result = search_rag(
    "What is the return policy?",
    context=PolicyContext("2026-10-15"),
    top_k=5,
)
for hit in result.items:
    print(hit.chunk.chunk_id, hit.chunk.content, hit.chunk.source)
```

The API accepts `model="bge-m3"` to select BGE-M3 and `mode="dense"` for dense-only ranking. It reuses the package's existing filtering and scorer. `PolicySearch()` remains Linked by default.

## CLI and BTC evaluation

```powershell
uv run python scripts/search_rag.py "What is the return policy?"
uv run python scripts/search_rag.py "What are the COD terms?" --model bge-m3 --mode dense
uv run python scripts/eval_rag.py --embedding-model jina-v3 --embedding-mode hybrid --warmup --out data/rag/evaluations/jina-v3-hybrid
uv run python scripts/eval_rag.py --embedding-model bge-m3 --embedding-mode hybrid --warmup --out data/rag/evaluations/bge-m3-hybrid
```

Evaluation uses the original BTC scorer. Retrieval receives only the question and scenario context; expected answers and labels are consumed after retrieval. Reports and embedding caches are written under ignored `data/rag/`.
