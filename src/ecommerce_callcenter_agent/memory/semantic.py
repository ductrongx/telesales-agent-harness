"""The port Mem0 enters through, and the shapes either side of it agree on.

Mem0 is a recall aid, never a system of record. Everything the business depends on --
what was promised, what was quoted, what was ordered -- stays in SQLite, and this module
exists so that boundary is a type rather than a convention. ``WriteEngine`` and
``RecallEngine`` are written against :class:`SemanticMemory`; only ``mem0_backend`` knows
the vendor.

The second reason for the port is evaluation. Mem0 extraction calls an LLM, so a run that
uses it is not reproducible. :class:`NullSemanticMemory` is the substitute that makes
``baseline_no_memory`` -- and every unit test -- deterministic again, without a flag
threaded through the call sites.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

#: Memories that outlive the call, and memories belonging to one. Kept apart in the store
#: so a profile recall can never return a single call's working detail.
Scope = Literal["profile", "episodic"]

#: What a batch did to Mem0. ``NONE`` means Mem0 recognised the memory as already held --
#: the ordinary outcome for a restated preference, and not a failure.
MemoryOp = Literal["ADD", "UPDATE", "DELETE", "NONE"]


def content_hash(text: str) -> str:
    """A stable identity for memory text, for the dedupe index.

    Normalised the way the rest of the codebase normalises Vietnamese for matching --
    NFKC, case-folded, punctuation dropped, whitespace collapsed -- so a restated
    preference hashes alike and does not become a second memory.
    """
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    stripped = re.sub(r"[^\w\s]", " ", folded, flags=re.UNICODE)
    return hashlib.sha256(
        re.sub(r"\s+", " ", stripped).strip().encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class SemanticRecord:
    """One memory handed to the backend, with the evidence that justifies it."""

    customer_ref: str
    scope: Scope
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    source_turn_ref: str | None = None
    episode_id: str | None = None

    def __post_init__(self) -> None:
        if not self.customer_ref:
            raise ValueError("a semantic memory must belong to a customer")
        if not (self.content or "").strip():
            raise ValueError("an empty memory is not a memory")

    @property
    def hash(self) -> str:
        return content_hash(self.content)

    def scoped_metadata(self) -> dict[str, Any]:
        """Metadata as the backend stores it: ours, plus the keys recall filters on.

        The scope and episode travel *inside* the record because a vector search cannot
        be trusted to respect a partition it was not told about.
        """
        data = {key: value for key, value in self.metadata.items() if value is not None}
        data["scope"] = self.scope
        if self.episode_id:
            data["episode_id"] = self.episode_id
        if self.source_turn_ref:
            data["source_turn_ref"] = self.source_turn_ref
        return data


@dataclass(frozen=True, slots=True)
class SemanticWrite:
    """What the backend reports back, so the link row can be written."""

    memory_id: str
    op: MemoryOp
    content: str

    @property
    def hash(self) -> str:
        return content_hash(self.content)


@dataclass(frozen=True, slots=True)
class SemanticHit:
    """One memory coming back out, carrying enough to attribute it."""

    memory_id: str
    content: str
    scope: Scope
    score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def source_turn_ref(self) -> str | None:
        value = self.metadata.get("source_turn_ref")
        return value if isinstance(value, str) else None


@runtime_checkable
class SemanticMemory(Protocol):
    """What the rest of the system is allowed to ask of a semantic store."""

    def add(self, records: list[SemanticRecord]) -> list[SemanticWrite]:
        """Store a batch for one customer, returning what actually changed."""

    def search(self, *, customer_ref: str, query: str, scope: Scope,
               limit: int = 5) -> list[SemanticHit]:
        """Memories for this customer and scope, most relevant first."""

    def all_for(self, *, customer_ref: str, scope: Scope,
                limit: int = 50) -> list[SemanticHit]:
        """Everything held for this customer and scope."""

    def delete(self, memory_id: str) -> None:
        """Forget one memory. Right-to-delete reaches Mem0 through here."""

    def delete_customer(self, customer_ref: str) -> int:
        """Forget everything for one customer, returning how many went."""


class NullSemanticMemory:
    """A backend that holds nothing, for ``baseline_no_memory`` and for tests.

    Not an error path: reading no memories is a valid state, and the baseline arm of the
    evaluation depends on it being indistinguishable from a customer with no history.
    """

    def add(self, records: list[SemanticRecord]) -> list[SemanticWrite]:
        return []

    def search(self, *, customer_ref: str, query: str, scope: Scope,
               limit: int = 5) -> list[SemanticHit]:
        return []

    def all_for(self, *, customer_ref: str, scope: Scope,
                limit: int = 50) -> list[SemanticHit]:
        return []

    def delete(self, memory_id: str) -> None:
        return None

    def delete_customer(self, customer_ref: str) -> int:
        return 0


class InMemorySemanticMemory:
    """A deterministic stand-in with real dedupe and substring recall.

    Tests that need to prove *behaviour around* the backend -- that the batch does not
    duplicate, that the read gate blocks an unresolved caller, that the brief merges
    three sources -- must not depend on an LLM's extraction. This gives them a backend
    that stores and returns exactly what it was handed.
    """

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def add(self, records: list[SemanticRecord]) -> list[SemanticWrite]:
        writes = []
        for record in records:
            existing = next(
                (mid for mid, row in self._rows.items()
                 if row["customer_ref"] == record.customer_ref
                 and row["scope"] == record.scope
                 and content_hash(row["content"]) == record.hash), None)
            if existing is not None:
                writes.append(SemanticWrite(existing, "NONE", record.content))
                continue
            self._seq += 1
            memory_id = f"mem-{self._seq:04d}"
            self._rows[memory_id] = {
                "customer_ref": record.customer_ref, "scope": record.scope,
                "content": record.content, "metadata": record.scoped_metadata()}
            writes.append(SemanticWrite(memory_id, "ADD", record.content))
        return writes

    def _hits(self, customer_ref: str, scope: Scope) -> list[SemanticHit]:
        return [SemanticHit(mid, row["content"], scope, None, dict(row["metadata"]))
                for mid, row in self._rows.items()
                if row["customer_ref"] == customer_ref and row["scope"] == scope]

    def search(self, *, customer_ref: str, query: str, scope: Scope,
               limit: int = 5) -> list[SemanticHit]:
        needle = re.sub(r"\s+", " ", (query or "").casefold()).strip()
        hits = [hit for hit in self._hits(customer_ref, scope)
                if not needle or needle in hit.content.casefold()]
        return hits[:limit]

    def all_for(self, *, customer_ref: str, scope: Scope,
                limit: int = 50) -> list[SemanticHit]:
        return self._hits(customer_ref, scope)[:limit]

    def delete(self, memory_id: str) -> None:
        self._rows.pop(memory_id, None)

    def delete_customer(self, customer_ref: str) -> int:
        gone = [mid for mid, row in self._rows.items()
                if row["customer_ref"] == customer_ref]
        for memory_id in gone:
            del self._rows[memory_id]
        return len(gone)


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
