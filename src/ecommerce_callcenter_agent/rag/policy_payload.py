"""The ``policy_search`` result as the model sees it, shared by the MCP tool and the host's
BM25 fallback, so a fallback answer has exactly the shape of a normal one."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ecommerce_callcenter_agent.rag.schemas import AccessContext, PolicyContext


def policy_payload(result, *, model: str, mode: str) -> dict:
    return {
        "model": model,
        "mode": "linked" if model == "linked" else mode,
        "status": result.status,
        "reason": result.reason,
        "missing_context": result.missing_context,
        "items": [
            {"chunk_id": hit.chunk.chunk_id, "title": hit.chunk.title,
             "content": hit.chunk.content, "source": hit.chunk.source,
             "version": hit.chunk.version, "score": hit.score}
            for hit in result.items
            if result.status == "ok" and hit.chunk.classification != "restricted"
            and hit.chunk.content
        ],
    }


@lru_cache(maxsize=2)
def _bm25(index: str, revision: tuple[int, int]):
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index
    from ecommerce_callcenter_agent.rag.search import PolicySearch

    ensure_policy_index(Path(index))
    return PolicySearch(index, method="linked")


def local_bm25_search(args: dict, index: str | Path) -> dict:
    """``policy_search`` over the lexical index, in this process: no model, milliseconds.

    Raises ``ValueError`` for arguments the tool would also refuse (a malformed date).
    """
    context = PolicyContext(
        call_date=args["call_date"], scope=args.get("scope") or "general",
        order_created_at=args.get("order_created_at"), received_at=args.get("received_at"),
        requested_at=args.get("requested_at"))
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index

    index_path = ensure_policy_index(index)
    stat = index_path.stat()
    result = _bm25(str(index_path), (stat.st_mtime_ns, stat.st_size)).search_policy(
        str(args["source_query"]) + "\n" + str(args["query"]), context=context, top_k=5,
        access_context=AccessContext())
    payload = policy_payload(result, model="linked", mode="hybrid")
    payload["fallback"] = "bm25_after_timeout"
    return payload
