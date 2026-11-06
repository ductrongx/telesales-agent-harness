"""Run one RAG search against the policy index from a terminal."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.rag import PolicyContext, search_rag

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--call-date", default="2026-10-15")
    parser.add_argument("--order-created-at")
    parser.add_argument("--received-at")
    parser.add_argument("--requested-at")
    parser.add_argument("--scope", choices=("general", "order"), default="general")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--model", choices=("jina-v3", "bge-m3"), default="jina-v3")
    parser.add_argument("--mode", choices=("dense", "hybrid"), default="hybrid")
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.json")
    args = parser.parse_args()

    result = search_rag(
        args.query,
        context=PolicyContext(args.call_date, args.order_created_at, args.received_at,
                             args.requested_at, args.scope),
        top_k=args.top_k,
        index_path=args.index,
        model=args.model,
        mode=args.mode,
    )
    print(f"status: {result.status}")
    if result.reason:
        print(f"reason: {result.reason}")
    if result.missing_context:
        print(f"missing context: {', '.join(result.missing_context)}")
    for hit in result.items:
        print(f"\n[{hit.chunk.chunk_id}] score={hit.score:.4f} version={hit.chunk.version}")
        print(hit.chunk.content)
        print(f"source: {hit.chunk.source}")

if __name__ == "__main__":
    main()
