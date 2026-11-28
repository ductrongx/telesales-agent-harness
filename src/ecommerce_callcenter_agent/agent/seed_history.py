"""A scenario's ``seed_history`` as sessions that really happened, written into memory.

The organisers hand over earlier sessions of a customer before the first call of a scenario:
``session_id``, ``date``, ``channel``, ``summary``, ``outcome`` and, optionally, ``facts``
(``field``, ``value`` and the date it was ``as_of``). The system is to load them as if those
sessions had run, so the first call finds a customer it already knows.

Two rules come with it. When two facts name the same field the one with the latest ``as_of``
wins, the session's own date standing in for a missing ``as_of``. And a session with no facts
is not empty: the facts are read out of its ``summary``.

Each session becomes a closed episode (so the call brief can say what happened), and each
field's winning fact becomes a profile fact dated as of the day it was recorded, so it expires
by the same rules as a fact learnt in a call.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Awaitable, Callable, Iterable

from ecommerce_callcenter_agent.agent.memory import _EntityView
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, protect_for_storage
from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.extraction import candidates_from_entities
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, MemoryCandidate,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource

_log = logging.getLogger(__name__)

#: How the organisers name a channel in history, and ours.
_CHANNELS = {
    "phone": "hotline", "hotline": "hotline", "call": "hotline", "voice": "hotline",
    "fanpage": "chat_fanpage", "facebook": "chat_fanpage", "fb": "chat_fanpage",
    "chat_fanpage": "chat_fanpage", "zalo": "zalo_oa", "zalo_oa": "zalo_oa",
    "web": "web_chat", "chat": "web_chat", "web_chat": "web_chat",
}
#: Field names a history uses that the registry knows under another name.
_FIELD_ALIASES = {
    "interest_sku": "product_interest", "sku": "product_interest",
    "interest": "product_interest", "has_small_children": "has_children",
    "children": "has_children", "budget": "budget_vnd", "room_area": "room_area_m2",
}

#: Reads the facts out of a session's summary: ``(summary, turn_id, session_date)`` to a list of
#: ``{"name", "value", "source_text"}`` entities. Rules by default; a model reader can be passed.
SummaryReader = Callable[[str, str, str], Awaitable[list[dict]]]


@dataclass(frozen=True)
class SeedFact:
    spec: keys.KeySpec
    value: Any
    as_of: date
    order: int
    session_id: str
    entity: dict


@dataclass
class SeedReport:
    sessions: int = 0
    written: list[tuple[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _iso(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def spec_for_field(name: Any) -> keys.KeySpec | None:
    """The registry key a history field name stands for, or None when memory has no such key."""
    if not isinstance(name, str) or not name.strip():
        return None
    name = _FIELD_ALIASES.get(name.strip(), name.strip())
    return keys.spec_for_export(name) or keys.spec_for_entity(name)


def _entity_for(spec: keys.KeySpec, value: Any, turn_id: str, text: str | None) -> dict:
    # The name the candidate builder maps back to this key; an address has no entity name.
    name = sorted(spec.entity_map)[0] if spec.entity_map else spec.btc_export_key
    return {"name": name, "value": value, "source_turn_id": turn_id, "source_text": text}


def stated_facts(entry: dict, session_id: str, session_date: date, first_order: int
                 ) -> list[SeedFact]:
    """The facts a session lists itself, each dated by its own ``as_of`` (else the session's)."""
    found: list[SeedFact] = []
    turn_id = f"{session_id}-seed"
    for position, item in enumerate(entry.get("facts") or []):
        if not isinstance(item, dict) or item.get("value") in (None, ""):
            continue
        spec = spec_for_field(item.get("field"))
        if spec is None:
            continue
        as_of = _iso(item.get("as_of")) or session_date
        found.append(SeedFact(spec, item["value"], as_of, first_order + position, session_id,
                              _entity_for(spec, item["value"], turn_id, None)))
    return found


async def summary_facts(entry: dict, session_id: str, session_date: date, first_order: int,
                        reader: SummaryReader) -> list[SeedFact]:
    """A session with no facts: what its summary says, dated by the session."""
    summary = entry.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return []
    turn_id = f"{session_id}-seed"
    try:
        entities = await reader(summary, turn_id, session_date.isoformat())
    except Exception as error:  # noqa: BLE001 - a summary that cannot be read gives no facts
        _log.warning("seed summary not read (%s): %s", session_id, type(error).__name__)
        return []
    found: list[SeedFact] = []
    for position, item in enumerate(entities):
        spec = keys.spec_for_entity(item.get("name") or "")
        if spec is None or item.get("value") in (None, ""):
            continue
        found.append(SeedFact(spec, item["value"], session_date, first_order + position,
                              session_id, {**item, "source_turn_id": turn_id}))
    return found


def winning_facts(facts: Iterable[SeedFact]) -> list[SeedFact]:
    """One fact per field: the latest ``as_of``; of equal dates, the later one in the history."""
    best: dict[str, SeedFact] = {}
    for fact in facts:
        held = best.get(fact.spec.canonical_key)
        if held is None or (fact.as_of, fact.order) > (held.as_of, held.order):
            best[fact.spec.canonical_key] = fact
    return sorted(best.values(), key=lambda fact: fact.order)


def _candidates(fact: SeedFact, source: TurnSource) -> list[MemoryCandidate]:
    turn_id = source.source_turn_ref
    if not fact.spec.entity_map:
        # A key no perception entity names (the delivery address): the value goes in as said.
        return [MemoryCandidate(
            candidate_id=f"seed-{fact.session_id}-{fact.spec.canonical_key}",
            target="profile_fact", canonical_key=fact.spec.canonical_key, value=fact.value,
            proposed_confirmation=ConfirmationStatus.STATED, provenance=source.speech(None),
            times=source.times(), actor_kind="customer")]
    return list(candidates_from_entities([_EntityView(fact.entity)], source, turn_id=turn_id))


def _outcome(value: Any) -> EpisodeOutcome | None:
    try:
        return EpisodeOutcome(str(value))
    except ValueError:
        return None


async def seed_memory_from_history(services, customer_ref: str, entries: list[dict],
                                   *, summary_reader: SummaryReader | None = None,
                                   vault: PIIVault | None = None) -> SeedReport:
    """Write ``entries`` into memory for ``customer_ref`` as sessions that already happened.

    Sessions go in date order, the order that decides a tie between two facts. Memory that is
    not configured (the no-memory baseline) takes nothing. A session that cannot be written is
    reported in ``skipped``; it never stops the others or the scenario.
    """
    report = SeedReport()
    if not getattr(services, "enabled", False) or not customer_ref:
        return report
    reader = summary_reader or rules_summary_reader
    vault = vault if vault is not None else PIIVault()
    sessions: list[tuple[date, int, dict]] = []
    for index, entry in enumerate(entries or []):
        when = _iso(entry.get("date")) if isinstance(entry, dict) else None
        if when is None or not isinstance(entry.get("session_id"), str):
            report.skipped.append(f"entry {index}: needs a session_id and a date")
            continue
        summary = entry.get("summary")
        if isinstance(summary, str):
            entry = {**entry, "summary": vault.render_audit(protect_for_storage(vault, summary))}
        sessions.append((when, index, entry))
    sessions.sort(key=lambda item: (item[0], item[1]))
    facts: list[SeedFact] = []
    order = 0
    for when, _, entry in sessions:
        listed = stated_facts(entry, entry["session_id"], when, order)
        if not listed:
            listed = await summary_facts(entry, entry["session_id"], when, order, reader)
        facts.extend(listed)
        order += max(len(listed), 1)
    winners = winning_facts(facts)
    subject = SessionSubject(status="resolved", customer_ref=customer_ref)
    for when, _, entry in sessions:
        session_id = entry["session_id"]
        engine = services.write_engine(when)
        try:
            episode, _ = engine.episodes.open(
                episode_id=f"ep-{session_id}", customer_ref=customer_ref,
                business_session_ref=session_id,
                channel=_CHANNELS.get(str(entry.get("channel", "")).lower(), "other"),
                operation_id=f"seed-open|{session_id}")
            for as_of in sorted({fact.as_of for fact in winners if fact.session_id == session_id}):
                dated = services.write_engine(as_of)
                source = TurnSource(business_session_ref=session_id,
                                    source_turn_ref=f"{session_id}-seed", call_date=as_of)
                proposed = [candidate for fact in winners
                            if fact.session_id == session_id and fact.as_of == as_of
                            for candidate in _candidates(fact, source)]
                if proposed:
                    result = dated.write_turn(candidates=proposed, subject=subject,
                                              source=source, episode=episode)
                    committed = {o.candidate_id for o in result.outcomes if o.committed}
                    report.written.extend((c.canonical_key, c.value) for c in proposed
                                          if c.candidate_id in committed)
                    report.skipped.extend(
                        f"{session_id}: {o.candidate_id} {o.admission.reason_code}"
                        for o in result.outcomes if not o.committed and not o.replayed)
            engine.episodes.close(
                episode=episode, close_mode=CloseMode.EXPLICIT,
                operation_id=f"seed-close|{session_id}",
                summary_text=entry.get("summary") if isinstance(entry.get("summary"), str) else None,
                outcome=_outcome(entry.get("outcome")))
            report.sessions += 1
        except Exception as error:  # noqa: BLE001 - one bad session must not stop the scenario
            report.skipped.append(f"{session_id}: {type(error).__name__}")
            _log.warning("seed session %s not written: %s", session_id, type(error).__name__)
    return report


async def rules_summary_reader(summary: str, turn_id: str, session_date: str) -> list[dict]:
    """The facts the perception rules can place in a summary, with no model."""
    from ecommerce_callcenter_agent.perception.extract import perceive_rules

    result = perceive_rules(summary, summary, turn_id, session_date)
    return [{"name": entity.name, "value": entity.value, "source_text": entity.source_text}
            for entity in result.entities]


def model_summary_reader(runtime) -> SummaryReader:
    """Read a summary with the run's own model, falling back to the rules when it cannot."""
    context = getattr(runtime, "context", None)
    client = getattr(context, "client", None)
    if client is None:
        return rules_summary_reader

    async def read(summary: str, turn_id: str, session_date: str) -> list[dict]:
        from ecommerce_callcenter_agent.perception.perceive import perceive

        try:
            result = await perceive(summary, [], turn_id, session_date, client=client,
                                    model=getattr(context, "model", "fast"))
            entities = [{"name": entity.name, "value": entity.value,
                         "source_text": entity.source_text} for entity in result.entities]
        except Exception as error:  # noqa: BLE001 - the rules still read what they can
            _log.warning("seed summary model read failed: %s", type(error).__name__)
            entities = []
        return entities or await rules_summary_reader(summary, turn_id, session_date)

    return read
