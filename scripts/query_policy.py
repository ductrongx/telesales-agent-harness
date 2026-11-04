"""Ask the isolated RAG pipeline without an LLM; production default stays linked."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicyPipeline, PolicySearch


def build_search(index, method):
    mapped = {"bge": "e5", "bge-hybrid": "hybrid"}.get(method, method)
    search = PolicySearch(index, method=mapped)
    if method in ("bge", "bge-hybrid"):
        sys.path.insert(0, str(ROOT / "experiments/kaggle_bge_m3"))
        from bge_encoder import BGEEncoder
        from ecommerce_callcenter_agent.rag.embeddings import EmbeddingIndex
        search._embedding_index = EmbeddingIndex(Path(index), search.manifest,
            encoder=BGEEncoder(Path(index).parent / "bge-model"), index_sha256=search.index_sha256)
    return search


def main(args):
    search = build_search(args.index, args.method)
    result = PolicyPipeline(search).answer(args.question,
        context=PolicyContext(args.call_date, order_created_at=args.order_created_at),
        top_k=args.top_k, access_context=AccessContext(audit_evidence=args.audit))
    print(json.dumps({"method": args.method, **asdict(result)}, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--method", choices=("linked", "e5", "hybrid", "bge", "bge-hybrid"), default="linked")
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.json")
    parser.add_argument("--call-date", default="2026-10-15")
    parser.add_argument("--order-created-at")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--audit", action="store_true", help="Trusted evaluator: metadata-only audit IDs; never raw restricted text")
    main(parser.parse_args())
