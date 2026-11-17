"""Load what the first customer turn would otherwise pay for, before it arrives.

The RAG server loads its embedding model on the first policy search (20-50 s). Both the
evaluation and the API call this right after connecting, outside any timed turn.
"""
import logging
import time

_log = logging.getLogger(__name__)


async def warm_up(rag_client, llm_client, model: str) -> dict:
    """Never raises: a failed warm-up only means the first turn pays instead."""
    report = {}
    started = time.perf_counter()
    try:
        result = await rag_client.call_tool(
            "policy_search",
            {"query": "chính sách đổi trả", "source_query": "chính sách đổi trả",
             "call_date": "2026-10-15"},
            timeout=180)
        report["rag_ok"] = bool(result.ok)
    except Exception as error:  # noqa: BLE001 - a failed warm-up must not stop the start
        report["rag_error"] = type(error).__name__
    report["rag_s"] = round(time.perf_counter() - started, 1)
    started = time.perf_counter()
    try:
        await llm_client.acompletion(model=model, messages=[{"role": "user", "content": "ping"}])
    except Exception as error:  # noqa: BLE001
        report["llm_error"] = type(error).__name__
    report["llm_s"] = round(time.perf_counter() - started, 1)
    _log.info("warm-up: %s", report)
    return report
