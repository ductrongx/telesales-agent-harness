# Policy RAG

The RAG package builds a versioned JSON index from `dataset/btc/policy`, then applies the existing access, date, version, and applicability filters before ranking. The legacy `PolicySearch()` default remains Linked BM25. No vector database is used.

## Selected CPU embedding backend

`search_rag()` defaults to Jina Embeddings v3 Hybrid: Linked BM25 plus dense retrieval fused with RRF `k=60`. Model revisions are pinned in `src/ecommerce_callcenter_agent/rag/model_encoders.py`. BGE-M3 is available with `model="bge-m3"`. Model files and embedding caches are stored under `data/rag/`.

The Kaggle CPU benchmark on 99 policy chunks and 60 BTC questions measured Jina Hybrid Recall@5 93.2%, multi-hop full@5 83.3%, p50/p95 287.9/360.5 ms, and 4.31 GiB peak RSS. BGE-M3 Hybrid measured Recall@5 91.5%, multi-hop full@5 66.7%, p50/p95 245.2/318.4 ms, and 3.37 GiB peak RSS. Kaggle had 4 logical CPUs and 31.4 GiB RAM; measure again on SUDO M1 before routing production traffic. The BTC set is development data, not held-out validation.

### Full comparison

All quality metrics use the same 60 BTC questions, 99 policy chunks, and original scorer. `Recall@k` is question-level retrieval recall; multi-hop full requires every relevant chunk in the top-k. There are 59 questions with relevant chunks (Q51 has none), including 12 multi-hop questions. Group counts are single 25, multi-hop 12, version 6, and numeric 4. Latency percentiles use all 60 questions.

| Method | Recall@3 (of 59) | Recall@5 (of 59) | Multi-hop full@3 (of 12) | Multi-hop full@5 (of 12) | p50/p95 latency ms (60 q) | Peak RSS GiB | Load s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linked baseline* | 81.4% (48/59) | 88.1% (52/59) | 41.7% (5/12) | 75.0% (9/12) | 13.8/17.2 | n/a | n/a |
| E5-small baseline* | 83.1% (49/59) | 88.1% (52/59) | 16.7% (2/12) | 58.3% (7/12) | 58.5/109.4 | n/a | n/a |
| Linked + E5 baseline* | 83.1% (49/59) | 91.5% (54/59) | 33.3% (4/12) | 58.3% (7/12) | 81.7/105.4 | n/a | n/a |
| BGE-M3 Dense | 86.4% (51/59) | 89.8% (53/59) | 50.0% (6/12) | 75.0% (9/12) | 234.7/312.3 | 3.37 | 9.16 |
| BGE-M3 Hybrid | 84.7% (50/59) | 91.5% (54/59) | 50.0% (6/12) | 66.7% (8/12) | 245.2/318.4 | 3.37 | 9.16 |
| Jina v3 Dense | 89.8% (53/59) | 93.2% (55/59) | 41.7% (5/12) | 75.0% (9/12) | 264.3/330.3 | 4.37 | 12.27 |
| **Jina v3 Hybrid (selected)** | **88.1% (52/59)** | **93.2% (55/59)** | **50.0% (6/12)** | **83.3% (10/12)** | **287.9/360.5** | **4.31** | **12.27** |

### Recall and abstention by question group

Cells show percentage and number of questions. Each group uses its own denominator: single 25, multi-hop 12, version 6, numeric 4, restricted 5, unanswerable 8, and answerable questions for false abstention 47.

| Method | Single R@5 | Multi-hop R@5 | Version R@5 | Numeric R@5 | Restricted abstain | Unanswerable abstain | False abstain |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linked baseline* | 92.0% (23/25) | 91.7% (11/12) | 100% (6/6) | 75.0% (3/4) | 100% (5/5) | 75.0% (6/8) | 0% (0/47) |
| E5-small baseline* | 100% (25/25) | 83.3% (10/12) | 100% (6/6) | 100% (4/4) | 100% (5/5) | 75.0% (6/8) | 2.1% (1/47) |
| Linked + E5 baseline* | 100% (25/25) | 91.7% (11/12) | 100% (6/6) | 100% (4/4) | 100% (5/5) | 87.5% (7/8) | 0% (0/47) |
| BGE-M3 Dense | 100% (25/25) | 83.3% (10/12) | 100% (6/6) | 100% (4/4) | 100% (5/5) | 87.5% (7/8) | 2.1% (1/47) |
| BGE-M3 Hybrid | 100% (25/25) | 91.7% (11/12) | 100% (6/6) | 100% (4/4) | 100% (5/5) | 75.0% (6/8) | 0% (0/47) |
| Jina v3 Dense | 96.0% (24/25) | 100% (12/12) | 100% (6/6) | 100% (4/4) | 100% (5/5) | 75.0% (6/8) | 0% (0/47) |
| **Jina v3 Hybrid (selected)** | **100% (25/25)** | **100% (12/12)** | **100% (6/6)** | **100% (4/4)** | **100% (5/5)** | **75.0% (6/8)** | **0% (0/47)** |

`*` Linked and E5 baselines were measured on another host. Their quality is comparable because the questions, corpus, and scorer match, but their latency and memory are not directly comparable to Kaggle. The Kaggle runs used CPU-only PyTorch, 4 logical CPUs, and 2 Torch threads.

Jina v3 Hybrid is selected for quality: it ties the best Recall@5 and has the best multi-hop full@5. BGE-M3 Hybrid is the lighter/faster neural option, using about 0.94 GiB less peak RSS and about 42 ms less p95 latency, at 1.7 percentage points lower Recall@5 and 16.6 points lower multi-hop full@5.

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
