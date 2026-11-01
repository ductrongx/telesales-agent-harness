"""L1: turn the things that happened in a turn into evidence memory is allowed to keep.

Four jobs, in this order, because each depends on the one before it:

1. **Strip internal fields.** Tool outputs carry keys the model must never see, such as a
   price floor. This layer strips them again rather than trusting that the commerce client
   already did: the two filters are independent on purpose, so a change on one side of the
   MCP boundary cannot quietly widen what memory stores.
2. **Separate the three axes.** ``source_kind`` says where it came from, ``tool_outcome``
   what the tool managed, ``confirmation_status`` how far the customer went. Collapsing them
   — a ``tool_committed`` source kind, say — makes "the tool ran but the result is unknown"
   impossible to express, and that is a real case the project has to handle.
3. **Normalise business time.** Everything is dated against the request's ``call_date``, never
   against wall-clock now, so replaying a scenario answers the same way next month.
4. **Gate the quote.** An excerpt is stored only if it holds neither raw identifiers nor mask
   tokens. Otherwise the references are the whole of the evidence, which is what the schema
   expects: a quote is a convenience for explaining a fact, never the fact itself.

A mask token is as unstorable as the raw value. It only means anything inside the session
vault that minted it, so a stored token is either meaningless later or, worse, resolvable by
whoever still holds that vault.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Any

from ecommerce_callcenter_agent.guardrails.pii import TOKEN, safe_text
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, Provenance, SourceKind, ToolOutcome,
)

#: Prefix marking a field internal to the commerce tools. Stripped independently of whatever
#: the MCP client does, so neither side's change can widen what memory keeps.
INTERNAL_PREFIX = "_"


def strip_internal(payload: Any) -> Any:
    """Remove ``_``-prefixed keys at every depth.

    Recursive because a floor price nested one level down is still a floor price, and the
    shallow version of this filter is the kind that passes review and leaks anyway.
    """
    if isinstance(payload, dict):
        return {key: strip_internal(value) for key, value in payload.items()
                if not str(key).startswith(INTERNAL_PREFIX)}
    if isinstance(payload, (list, tuple)):
        return [strip_internal(item) for item in payload]
    return payload


def storable_quote(text: str | None) -> str | None:
    """The excerpt if it is safe to keep, otherwise ``None``.

    Returns ``None`` rather than raising: a quote that cannot be stored is a normal outcome,
    and the references already identify where the fact came from. Raising here would make the
    presence of a phone number in one sentence lose the whole fact.
    """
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
    """Where one turn's observations came from, assembled once and reused.

    Holds the session and turn references rather than the conversation: nothing here carries
    message text, so passing it around cannot leak content that the quote gate refused.
    """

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
        """Provenance for something the agent said.

        Never establishes a fact about the customer, and never carries a tool outcome: the
        agent saying an order was placed is not an order having been placed.
        """
        return Provenance(
            source_kind=SourceKind.AGENT_CLAIM,
            source_session_ref=self.business_session_ref,
            source_turn_ref=self.source_turn_ref,
            source_text=storable_quote(text))

    def tool_result(self, *, tool_call_ref: str, outcome: ToolOutcome) -> Provenance:
        """Provenance for a tool that ran, whatever it managed to do.

        ``outcome`` is required and ``unknown`` is a first-class value. A timeout means the
        result is undecided, not that the call failed, and the difference decides whether the
        next call has to reconcile an order that may already exist.
        """
        return Provenance(
            source_kind=SourceKind.TOOL_RESULT,
            source_session_ref=self.business_session_ref,
            source_turn_ref=self.source_turn_ref,
            tool_call_ref=tool_call_ref, tool_outcome=outcome)

    def crm_history(self, *, source_system_ref: str) -> Provenance:
        """Provenance for a CRM record, which has a session but no turn.

        Demanding a turn here would force a fabricated one, which is why the model makes the
        turn optional by source kind instead of defaulting it.
        """
        return Provenance(
            source_kind=SourceKind.CRM_HISTORICAL,
            source_session_ref=self.business_session_ref,
            source_system_ref=source_system_ref)

    def times(self, *, occurred_at: date | None = None,
              effective_at: date | None = None) -> BusinessTime:
        """Business time for this turn, dated against the call rather than against now.

        ``recorded_at`` is deliberately left unset here: it is an audit timestamp the storage
        layer stamps, and a policy function that read it would make a TTL answer differently
        depending on when the test ran.
        """
        occurred = occurred_at or self.call_date
        return BusinessTime(
            occurred_at=occurred, observed_at=self.call_date,
            effective_at=effective_at or occurred)

    def evidence(self, *, text: str | None = None, tool_call_ref: str | None = None,
                 source_system: str = "conversation",
                 verification_status: str = "verified") -> dict:
        """One evidence row, with the excerpt only if it passed the gate.

        The id is derived from the references and the excerpt, so re-observing the same thing
        in the same turn produces the same row instead of a second one that differs only by
        a random identifier.
        """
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
