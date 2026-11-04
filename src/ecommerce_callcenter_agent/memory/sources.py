"""L1: turn the things that happened in a turn into evidence memory is allowed to keep."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Any

from ecommerce_callcenter_agent.guardrails.pii import TOKEN, safe_text
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, Provenance, SourceKind, ToolOutcome,
)

INTERNAL_PREFIX = "_"


def strip_internal(payload: Any) -> Any:
    """Remove _-prefixed keys at every depth."""
    if isinstance(payload, dict):
        return {key: strip_internal(value) for key, value in payload.items()
                if not str(key).startswith(INTERNAL_PREFIX)}
    if isinstance(payload, (list, tuple)):
        return [strip_internal(item) for item in payload]
    return payload


def storable_quote(text: str | None) -> str | None:
    """The excerpt if it is safe to keep, otherwise None."""
    if not text or not text.strip():
        return None
    if TOKEN.search(text):
        return None
    try:
        safe_text(text)
    except ValueError:
        return None
    return text


@dataclass(frozen=True)
class TurnSource:
    """Where one turn's observations came from, assembled once and reused."""

    business_session_ref: str
    source_turn_ref: str
    call_date: date
    btc_call_ref: str | None = None
    btc_turn_ordinal: int | None = None

    def speech(self, text: str | None = None) -> Provenance:
        """Provenance for something the customer said."""
        return Provenance(
            source_kind=SourceKind.CUSTOMER_UTTERANCE,
            source_session_ref=self.business_session_ref,
            source_turn_ref=self.source_turn_ref,
            source_text=storable_quote(text))

    def agent_claim(self, text: str | None = None) -> Provenance:
        """Provenance for something the agent said."""
        return Provenance(
            source_kind=SourceKind.AGENT_CLAIM,
            source_session_ref=self.business_session_ref,
            source_turn_ref=self.source_turn_ref,
            source_text=storable_quote(text))

    def tool_result(self, *, tool_call_ref: str, outcome: ToolOutcome) -> Provenance:
        """Provenance for a tool that ran, whatever it managed to do."""
        return Provenance(
            source_kind=SourceKind.TOOL_RESULT,
            source_session_ref=self.business_session_ref,
            source_turn_ref=self.source_turn_ref,
            tool_call_ref=tool_call_ref, tool_outcome=outcome)

    def crm_history(self, *, source_system_ref: str) -> Provenance:
        """Provenance for a CRM record, which has a session but no turn."""
        return Provenance(
            source_kind=SourceKind.CRM_HISTORICAL,
            source_session_ref=self.business_session_ref,
            source_system_ref=source_system_ref)

    def times(self, *, occurred_at: date | None = None,
              effective_at: date | None = None) -> BusinessTime:
        """Business time for this turn, dated against the call rather than against now."""
        occurred = occurred_at or self.call_date
        return BusinessTime(
            occurred_at=occurred, observed_at=self.call_date,
            effective_at=effective_at or occurred)

    def evidence(self, *, text: str | None = None, tool_call_ref: str | None = None,
                 source_system: str = "conversation",
                 verification_status: str = "verified") -> dict:
        """One evidence row, with the excerpt only if it passed the gate."""
        quote = storable_quote(text)
        material = "|".join([self.business_session_ref, self.source_turn_ref,
                             tool_call_ref or "", quote or ""])
        return {
            "evidence_id": f"ev-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:24]}",
            "source_system": source_system,
            "source_session_ref": self.business_session_ref,
            "source_turn_ref": self.source_turn_ref,
            "tool_call_ref": tool_call_ref,
            "quote": quote,
            "verification_status": verification_status,
            "retention_class": "standard",
        }
