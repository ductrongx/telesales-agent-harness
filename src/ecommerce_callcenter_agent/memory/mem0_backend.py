"""The one module that knows Mem0 exists.

Everything else talks to :class:`~.semantic.SemanticMemory`. Keeping the vendor behind a
single file is what makes the two awkward facts about Mem0 manageable:

*Telemetry.* ``mem0`` ships PostHog analytics switched **on** by default. This is a call
centre handling real customers, so the switch is thrown here, before the package is
imported, and not left to whoever deploys it. ``MEM0_TELEMETRY`` is read by mem0 at import
time -- setting it afterwards does nothing, which is why the assignment sits above the
import rather than in a config function.

*Cost and latency.* ``Memory.add(infer=True)`` runs an LLM to decide what is worth
remembering and whether it contradicts something already held. That is the behaviour we
want, and it is also why nothing on the customer's reply path may call this class
directly -- only :mod:`.batch`, draining a queue, after the turn is over.
"""
from __future__ import annotations

import os

# Before the import, deliberately. See the module docstring.
os.environ.setdefault("MEM0_TELEMETRY", "False")
if os.environ.get("MEM0_TELEMETRY", "").lower() not in ("false", "0", "no"):
    os.environ["MEM0_TELEMETRY"] = "False"

import logging  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from ecommerce_callcenter_agent.memory.semantic import (  # noqa: E402
    MemoryOp, Scope, SemanticHit, SemanticRecord, SemanticWrite,
)

_log = logging.getLogger(__name__)

#: Where the local vector store lives. Under ``outputs/`` with the other generated state,
#: never in the source tree, and never mem0's own ``/tmp/qdrant`` default -- that path is
#: shared between projects on one machine and would mix two customers' vectors.
DEFAULT_VECTOR_PATH = Path("outputs/mem0/qdrant")
DEFAULT_HISTORY_DB = Path("outputs/mem0/history.db")

#: Embedding width must match the model. Wrong here means a silent dimension error deep in
#: Qdrant on the first write, so it is named rather than left to a default.
_EMBEDDING_DIMS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}

#: Mem0 reports what it decided per memory. ``NONE`` is its word for "already knew that".
_OPS: dict[str, MemoryOp] = {
    "ADD": "ADD", "UPDATE": "UPDATE", "DELETE": "DELETE", "NONE": "NONE"}


class Mem0Unavailable(RuntimeError):
    """Raised when the backend is asked for without ``mem0ai`` installed."""


def mem0_config(*, vector_path: Path | str = DEFAULT_VECTOR_PATH,
                history_db: Path | str = DEFAULT_HISTORY_DB,
                collection: str = "callcenter_semantic") -> dict[str, Any]:
    """A Mem0 configuration built from the same env this project already uses.

    The LLM deliberately reuses ``SALES_LLM_*`` rather than introducing a fourth role: a
    memory extractor that disagrees with the agent about what a sentence meant is worse
    than a slightly over-powered extractor.
    """
    embed_model = os.environ.get("MEM0_EMBED_MODEL", "text-embedding-3-small")
    model = os.environ.get("MEM0_LLM_MODEL") or os.environ.get(
        "SALES_LLM_MODEL", "gpt-4o-mini")
    vector_path = Path(vector_path)
    vector_path.mkdir(parents=True, exist_ok=True)
    Path(history_db).parent.mkdir(parents=True, exist_ok=True)
    return {
        "vector_store": {"provider": "qdrant", "config": {
            "collection_name": collection,
            "embedding_model_dims": _EMBEDDING_DIMS.get(embed_model, 1536),
            "path": str(vector_path), "on_disk": True}},
        "llm": {"provider": "openai", "config": {
            "model": model, "temperature": 0.0}},
        "embedder": {"provider": "openai", "config": {"model": embed_model}},
        "history_db_path": str(history_db),
        # Mem0 would otherwise extract anything conversational. These are the only kinds
        # of memory this system has a use for, and narrowing the instruction is cheaper
        # and more reliable than filtering the output afterwards.
        "custom_instructions": (
            "Trích xuất chỉ các thông tin bền vững về khách hàng và cuộc mua: "
            "nhu cầu, ràng buộc (diện tích phòng, ngân sách, thời gian), phản đối, "
            "cam kết, sản phẩm đã tư vấn, và việc cần theo dõi tiếp. "
            "KHÔNG trích xuất: số điện thoại, địa chỉ, email, mã đơn, "
            "giá cụ thể, hay lời chào hỏi xã giao. "
            "Giữ nguyên tiếng Việt. Mỗi ký ức là một câu ngắn, tự đứng được."),
    }


class Mem0SemanticMemory:
    """:class:`~.semantic.SemanticMemory` over a local Mem0 instance.

    One Mem0 user per ``customer_ref``, with ``scope`` carried in metadata and repeated as
    a search filter. Both are needed: the partition is what keeps one call's detail out of
    the long-lived profile, and a vector search respects only the filter it is given.
    """

    def __init__(self, memory: Any) -> None:
        self._memory = memory

    @classmethod
    def open(cls, **kwargs: Any) -> Mem0SemanticMemory:
        """Build one from configuration, or say plainly why it cannot be built."""
        try:
            from mem0 import Memory
        except ImportError as error:  # pragma: no cover - depends on the install extra
            raise Mem0Unavailable(
                "mem0ai is not installed; install the 'mem0' extra or use "
                "NullSemanticMemory") from error
        if not os.environ.get("OPENAI_API_KEY"):
            raise Mem0Unavailable(
                "Mem0 extraction and embedding need OPENAI_API_KEY")
        return cls(Memory.from_config(mem0_config(**kwargs)))

    # -- writing ---------------------------------------------------------------------

    def add(self, records: list[SemanticRecord]) -> list[SemanticWrite]:
        """Hand one customer's batch to Mem0 and report what it changed.

        A batch must be single-customer and single-scope: Mem0 reconciles the messages it
        is given against each other, so mixing two customers in one call would let one
        person's statement overwrite the other's memory.
        """
        if not records:
            return []
        customers = {record.customer_ref for record in records}
        scopes = {record.scope for record in records}
        if len(customers) != 1 or len(scopes) != 1:
            raise ValueError("one Mem0 batch holds one customer and one scope")
        customer_ref, scope = customers.pop(), scopes.pop()
        messages = [{"role": "user", "content": record.content} for record in records]
        metadata = _merged_metadata(records, scope)
        response = self._memory.add(
            messages, user_id=customer_ref, metadata=metadata, infer=True)
        return [write for write in map(_as_write, _results(response))
                if write is not None]

    # -- reading ---------------------------------------------------------------------

    def search(self, *, customer_ref: str, query: str, scope: Scope,
               limit: int = 5) -> list[SemanticHit]:
        response = self._memory.search(
            query, top_k=limit,
            filters={"user_id": customer_ref, "scope": scope})
        return _as_hits(response, scope)

    def all_for(self, *, customer_ref: str, scope: Scope,
                limit: int = 50) -> list[SemanticHit]:
        response = self._memory.get_all(
            filters={"user_id": customer_ref, "scope": scope}, top_k=limit)
        return _as_hits(response, scope)

    # -- forgetting ------------------------------------------------------------------

    def delete(self, memory_id: str) -> None:
        self._memory.delete(memory_id)

    def delete_customer(self, customer_ref: str) -> int:
        """Right-to-delete. Counted first, because ``delete_all`` reports nothing."""
        held = self._memory.get_all(filters={"user_id": customer_ref}, top_k=10_000)
        count = len(_results(held))
        self._memory.delete_all(user_id=customer_ref)
        return count


def _merged_metadata(records: list[SemanticRecord], scope: Scope) -> dict[str, Any]:
    """Metadata for the batch: what every record agrees on, plus the scope.

    Mem0 attaches one metadata dict to everything the batch produces, and an extracted
    memory may draw on several messages. Only keys with a single value across the batch
    can honestly be attached -- a turn ref that applies to one of five inputs would
    attribute the memory to the wrong sentence.
    """
    merged: dict[str, Any] = {"scope": scope}
    shared = [record.scoped_metadata() for record in records]
    for key in set().union(*shared) if shared else set():
        values = {_hashable(item.get(key)) for item in shared}
        if len(values) == 1 and (only := values.pop()) is not None:
            merged[key] = only
    return merged


def _hashable(value: Any) -> Any:
    return value if isinstance(value, (str, int, float, bool, type(None))) else repr(value)


def _results(response: Any) -> list[dict[str, Any]]:
    """Mem0 returns ``{"results": [...]}`` on v1.1 and a bare list on older paths."""
    if isinstance(response, dict):
        results = response.get("results")
        return [item for item in (results or []) if isinstance(item, dict)]
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    return []


def _as_write(item: dict[str, Any]) -> SemanticWrite | None:
    memory_id, text = item.get("id"), item.get("memory")
    if not isinstance(memory_id, str) or not isinstance(text, str) or not text.strip():
        _log.warning("mem0 returned an unusable write result: %r", item)
        return None
    return SemanticWrite(memory_id, _OPS.get(str(item.get("event", "ADD")), "NONE"), text)


def _as_hits(response: Any, scope: Scope) -> list[SemanticHit]:
    hits = []
    for item in _results(response):
        memory_id, text = item.get("id"), item.get("memory")
        if not isinstance(memory_id, str) or not isinstance(text, str):
            continue
        metadata = item.get("metadata")
        score = item.get("score")
        hits.append(SemanticHit(
            memory_id, text, scope,
            float(score) if isinstance(score, (int, float)) else None,
            dict(metadata) if isinstance(metadata, dict) else {}))
    return hits
