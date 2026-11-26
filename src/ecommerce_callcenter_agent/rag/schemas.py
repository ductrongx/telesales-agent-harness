"""Public contracts. AccessContext must be supplied by a trusted host, not a model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal


@dataclass(frozen=True)
class PolicyContext:
    call_date: date | str
    order_created_at: date | str | None = None
    received_at: date | str | None = None
    requested_at: date | str | None = None
    scope: Literal["general", "order"] = "general"

    def __post_init__(self):
        for name in ("call_date", "order_created_at", "received_at", "requested_at"):
            value = getattr(self, name)
            if isinstance(value, str):
                object.__setattr__(self, name, date.fromisoformat(value))
            elif value is not None and type(value) is not date:
                raise ValueError(f"{name} must be a date or ISO date string")
        if self.call_date is None or self.scope not in ("general", "order"):
            raise ValueError("call_date and a valid scope are required")
        for name in ("order_created_at", "received_at", "requested_at"):
            value = getattr(self, name)
            if value and value > self.call_date:
                raise ValueError(f"{name} is after call_date")
        if self.received_at and self.order_created_at and self.received_at < self.order_created_at:
            raise ValueError("received_at precedes order_created_at")


@dataclass(frozen=True)
class AccessContext:
    # Does not grant access to raw internal text. Only the evaluator/auditor may
    # receive metadata-only evidence IDs, outside model-facing items.
    audit_evidence: bool = False


@dataclass(frozen=True)
class PolicyChunk:
    chunk_id: str
    source: str
    document_title: str
    title: str
    content: str
    version: str | None
    classification: str
    metadata: dict = field(default_factory=dict)


_HOST_ONLY_METADATA = frozenset({
    "access_control", "restricted_fields", "audit_terms", "source_classification",
    "source_sha256", "btc_chunk_id", "source_heading",
})


def model_visible_metadata(metadata: dict) -> dict:
    """Return safe policy metadata for model evidence, excluding governance/audit fields."""
    return {key: value for key, value in metadata.items() if key not in _HOST_ONLY_METADATA}


@dataclass(frozen=True)
class SearchHit:
    chunk: PolicyChunk
    score: float


@dataclass
class SearchResult:
    status: str
    items: list[SearchHit] = field(default_factory=list)
    reason: str | None = None
    missing_context: list[str] = field(default_factory=list)
    # Ordered audit ranking, may contain restricted IDs; never prompt content.
    evidence_ids: list[str] = field(default_factory=list)


@dataclass
class PipelineResult:
    search: SearchResult
    answer: str
    abstained: bool
    usage: dict = field(default_factory=dict)
    error: str | None = None


class IndexNotFoundError(FileNotFoundError):
    pass


class IndexFormatError(ValueError):
    pass
