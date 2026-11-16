"""The agent's side of the memory boundary: graph state in, memory calls out."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Iterable, Protocol

from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import TurnWriteResult, WriteEngine
from ecommerce_callcenter_agent.memory.extraction import (
    candidate_from_tool_outcome, candidates_from_entities, retraction_candidates,
    speech_event_candidates,
)
from ecommerce_callcenter_agent.memory.identity import normalized_value
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, JourneyStatus, MemoryCandidate,
    ToolOutcome,
)
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.semantic import (
    NullSemanticMemory, SemanticMemory,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore

_log = logging.getLogger(__name__)

def _semantic_backend(services: "MemoryServices", collection: str | None = None):
    """The gateway this process should use, wrapped for reading.

    The outbox is handed to the read adapter so a memory Mem0 returns reaches a brief
    only if SQL still lists it current: the vector store's word alone is not enough.
    """
    from ecommerce_callcenter_agent.memory.mem0_gateway import (
        GatewaySemanticMemory, Mem0Unavailable,
    )

    transport = os.environ.get("SUDO_MEM0_TRANSPORT", "auto").strip().lower()
    has_token = bool(os.environ.get("MEM0_SERVICE_TOKEN"))
    if transport not in ("auto", "http", "local"):
        raise Mem0Unavailable(
            f"SUDO_MEM0_TRANSPORT={transport!r} is not http, local or auto")
    if transport == "http" and not has_token:
        raise Mem0Unavailable(
            "SUDO_MEM0_TRANSPORT=http requires MEM0_SERVICE_TOKEN; refusing to fall "
            "back to a different backend")
    if transport == "http" or (transport == "auto" and has_token):
        from ecommerce_callcenter_agent.memory.mem0_http_gateway import Mem0HttpGateway

        # The namespace is passed, never left to a process-wide variable: the
        # evaluation runs both arms in one process, and an env var could only give them
        # the same collection.
        gateway = Mem0HttpGateway.open(collection=collection)
    else:
        from ecommerce_callcenter_agent.memory.mem0_gateway import LocalMem0Gateway

        gateway = LocalMem0Gateway.open()
    return GatewaySemanticMemory(gateway, services.semantic_queue)


_UNDECIDED_KINDS = frozenset({"timeout", "transport"})
_PRIVATE_TOOL_ARGUMENTS = frozenset({"customer_phone", "customer_name", "address"})


def _memory_tool_args(value):
    """Keep public execution evidence, not session-bound identity/address references."""
    if isinstance(value, dict):
        return {key: _memory_tool_args(item) for key, item in value.items()
                if key not in _PRIVATE_TOOL_ARGUMENTS and not key.startswith("_")}
    if isinstance(value, list):
        return [_memory_tool_args(item) for item in value]
    return value


@dataclass
class MemoryServices:
    """A store and the engines over it, held per process rather than per turn."""

    source_name: ClassVar[str] = "memory_store"
    store: MemoryStore
    enabled: bool = True
    last_error: str | None = field(default=None, repr=False)
    #: Semantic recall. Defaults to the backend that holds nothing, so an install without
    #: Mem0, and the ``baseline_no_memory`` arm, behave exactly as they did before.
    semantic: SemanticMemory = field(default_factory=NullSemanticMemory, repr=False)

    @classmethod
    def with_mem0(cls, store: MemoryStore, *, collection: str | None = None,
                  **kwargs) -> "MemoryServices":
        """Services whose semantic recall reads live Mem0, or the null backend.

        Opt-in through ``SUDO_MEM0_RUNTIME=1``. Default-off is the point: an evaluation
        arm that quietly acquired a vector store would stop being comparable with the
        runs beside it, and the difference would read as a memory effect rather than a
        configuration change.

        When it *is* asked for, a backend that cannot be built raises. Degrading quietly
        would hand back numbers that look like Mem0 ran -- the one failure mode an
        experiment cannot afford, because nothing downstream could tell the difference.
        Callers that genuinely want best-effort pass ``SUDO_MEM0_OPTIONAL=1``.

        Transport follows ``SUDO_MEM0_TRANSPORT``: ``http`` for the containerised
        service, ``local`` for the in-process SDK, ``auto`` (the default) for http when a
        service token is present and local otherwise. ``http`` without a token fails
        closed rather than falling back -- a silent downgrade to a different store is how
        two arms end up measured against different systems.
        """
        services = cls(store, **kwargs)
        if os.environ.get("SUDO_MEM0_RUNTIME") != "1":
            return services
        optional = os.environ.get("SUDO_MEM0_OPTIONAL") == "1"
        try:
            services.semantic = _semantic_backend(services, collection)
        except Exception as error:  # noqa: BLE001 - re-raised unless explicitly optional
            services.last_error = f"mem0_runtime:{type(error).__name__}"
            _log.warning("semantic recall unavailable: %s: %s",
                         type(error).__name__, error)
            if not optional:
                raise
        return services

    @property
    def semantic_queue(self) -> SyncOutbox | None:
        """The extraction queue, when the store is one that can hold it.

        A store without a SQLite connection -- a fake in a test, a future backend -- has
        no queue, and the write path simply does not enqueue. Semantic memory degrading
        to nothing is a supported state; raising here would not be.
        """
        connection = getattr(self.store, "connection", None)
        return SyncOutbox(connection) if connection is not None else None

    def clock(self, call_date: date | str) -> BusinessClock:
        """A clock for one turn's business day."""
        if isinstance(call_date, str):
            return BusinessClock.from_iso(call_date)
        return BusinessClock(call_date)

    def write_engine(self, call_date: date | str) -> WriteEngine:
        return WriteEngine(self.store, self.clock(call_date),
                           semantic_queue=self.semantic_queue)

    def recall_engine(self, call_date: date | str) -> RecallEngine:
        return RecallEngine(self.store, self.clock(call_date))

    def load_episodic_snapshot(self, session_id: str, customer_ref: str,
                               call_date: date | str) -> dict | None:
        return recall_episodic_patch({
            "session_id": session_id, "call_date": call_date,
            "identity": {"status": "resolved", "customer_ref": customer_ref},
        }, self)

    def refresh_profile(self, customer_ref: str, call_date: date | str) -> dict | None:
        return recall_profile_patch({
            "call_date": call_date,
            "identity": {"status": "resolved", "customer_ref": customer_ref},
        }, self)


class EpisodicProvider(Protocol):
    """Read-only, session/customer-scoped episode snapshot interface."""

    source_name: str

    def load_episodic_snapshot(self, session_id: str, customer_ref: str,
                               call_date: date | str) -> dict | None: ...


class ProfileProvider(Protocol):
    """Refreshable resolved-customer profile interface; never a permanent session cache."""

    source_name: str

    def refresh_profile(self, customer_ref: str, call_date: date | str) -> dict | None: ...


def subject_from_state(state: dict) -> SessionSubject:
    """Build the verified subject from resolved identity."""
    identity = state.get("identity") or {}
    status = identity.get("status") or "unresolved"
    if status != "resolved" or not identity.get("customer_ref"):
        return SessionSubject(status=_known_status(status))
    return SessionSubject(
        status="resolved", customer_ref=identity["customer_ref"],
        confirmed_slots=_confirmed_canonical_keys(state))


def _known_status(status: str) -> str:
    """Collapse any non-failure status to unresolved."""
    return status if status in ("unresolved", "not_found", "ambiguous", "error") \
        else "unresolved"


def _confirmed_canonical_keys(state: dict) -> frozenset[str]:
    from ecommerce_callcenter_agent.memory import keys

    canonical = set()
    for slot in (state.get("confirmed_slots") or {}):
        name = slot.rpartition("/")[2] if "/" in slot else slot.split(":", 1)[-1]
        spec = keys.spec_for_export(name) or keys.spec_for_entity(name)
        if spec is not None:
            canonical.add(spec.canonical_key)
    return frozenset(canonical)


def turn_source(state: dict, services: MemoryServices) -> TurnSource:
    """Where this turn's observations came from."""
    return TurnSource(
        business_session_ref=state["session_id"],
        source_turn_ref=state["turn_id"],
        call_date=services.clock(state["call_date"]).call_date)


def ambiguous_keys(candidates: Iterable[MemoryCandidate]) -> tuple[str, ...]:
    """Keys this turn asserted more than one value for.

    Two different colours both put forward as the choice is not something to resolve by
    position. The write layer now keeps them apart rather than letting one overwrite the
    other, but keeping two current values is not an answer either -- so neither is
    written and the agent asks.
    """
    values: dict[str, set[str]] = {}
    for candidate in candidates:
        if candidate.target != "profile_fact" or candidate.canonical_key is None:
            continue
        values.setdefault(candidate.canonical_key, set()).add(
            normalized_value(candidate.value))
    return tuple(sorted(key for key, seen in values.items() if len(seen) > 1))


def _single_choice_per_key(
        candidates: Iterable[MemoryCandidate]) -> tuple[MemoryCandidate, ...]:
    """Drop the profile candidates for any key that got two conflicting answers."""
    candidates = tuple(candidates)
    contested = set(ambiguous_keys(candidates))
    if not contested:
        return candidates
    return tuple(candidate for candidate in candidates
                 if candidate.target != "profile_fact"
                 or candidate.canonical_key not in contested)


def candidates_for_turn(state: dict, source: TurnSource) -> tuple[MemoryCandidate, ...]:
    """Everything this turn proposes: perception entities and tools that ran."""
    perception = state.get("perception") or {}
    entities = [_EntityView(item) for item in perception.get("entities", [])]
    entities.extend(_views_for_newly_confirmed(state, entities))
    facts = candidates_from_entities(entities, source, turn_id=state["turn_id"])
    proposals = list(_single_choice_per_key(facts))
    # Kept as history even where the choice itself is ambiguous: what the customer
    # ruled out is not in doubt just because what they settled on is.
    proposals.extend(retraction_candidates(entities, source, turn_id=state["turn_id"]))
    proposals.extend(speech_event_candidates(entities, source, turn_id=state["turn_id"]))
    seen: set[tuple] = set()
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        candidate = _candidate_for_outcome(outcome, source, state["turn_id"])
        if candidate is not None:
            proposals.append(candidate)
            seen.add(_call_key(candidate.payload["tool"], candidate.payload["args"]))
    proposals.extend(quote_candidates(state, source))
    for index, trace in enumerate(state.get("tool_calls") or []):
        candidate = _candidate_for_trace(trace, index, source, state["turn_id"])
        if candidate is None:
            continue
        key = _call_key(candidate.payload["tool"], candidate.payload["args"])
        if key not in seen:
            proposals.append(candidate)
            seen.add(key)
    return tuple(proposals)


_OUTCOME_STATUS = {
    "hen_goi_lai": JourneyStatus.WAITING_DECISION,
    "tu_choi": JourneyStatus.DECLINED,
    "chot_don": JourneyStatus.ORDERING,
}


def need_scope_for(state: dict) -> str | None:
    """Which need this session is about, or None when there is no evidence yet."""
    skus = {sku for sku in (
        (trace.get("args") or {}).get("sku") for trace in state.get("tool_calls") or [])
        if isinstance(sku, str) and sku}
    if len(skus) != 1:
        return None
    return f"product:{skus.pop()}"


def link_journey(state: dict, engine: WriteEngine, episode) -> None:
    """Attach this episode to the journey continuing the same need, opening one if needed."""
    scope = need_scope_for(state)
    if scope is None:
        return
    existing = next((journey for journey in engine.episodes.open_journeys(
        episode.customer_ref, limit=_JOURNEY_WINDOW) if journey.need_scope == scope), None)
    if existing is None:
        engine.episodes.open_journey(
            journey_id=f"jr-{episode.customer_ref}-{_slug(scope)}",
            customer_ref=episode.customer_ref, need_scope=scope,
            operation_id=f"journey-open|{episode.customer_ref}|{_slug(scope)}",
            episode_ids=(episode.episode_id,))
        return
    engine.episodes.attach_episode(
        journey=existing, episode=episode,
        operation_id=f"journey-link|{existing.journey_id}|{episode.episode_id}")


_JOURNEY_WINDOW = 8


def _slug(scope: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in scope).strip("-")


def quote_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """A quote for every price this turn's reply actually told the customer."""
    from ecommerce_callcenter_agent.agent.working import says_amount

    reply = _reply_text(state)
    if not reply:
        return []
    candidates = []
    seen_quotes = set()
    for index, (price, data, trace) in enumerate(_priced_lookups(state)):
        sku = data.get("sku")
        key = (sku, price)
        if key in seen_quotes:
            continue
        sentence = says_amount(reply, price)
        if sentence is None:
            continue
        seen_quotes.add(key)
        if not isinstance(sku, str) or not sku:
            continue
        applied = [promo.get("promo_code") for promo in (data.get("applied_promos") or [])
                   if isinstance(promo, dict) and promo.get("promo_code")]
        candidates.append(MemoryCandidate(
            candidate_id=f"quote-{state['turn_id']}-{index}",
            target="quote",
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.agent_claim(sentence),
            times=source.times(),
            actor_kind="agent",
            payload={
                "sku": sku,
                "variant_sku": data.get("variant_sku"),
                "price_quoted_vnd": price,
                "promo_code": applied[0] if applied else None,
                "promo_conditions": {"applied_promos": applied},
                "source_tool_trace": trace,
                "delivery_evidence": {"turn_ref": state["turn_id"],
                                      "source_text": sentence},
            }))
    return candidates


def _reply_text(state: dict) -> str:
    """What the agent said this turn, as the customer received it."""
    reply = state.get("final_response")
    return reply if isinstance(reply, str) else ""


def _priced_lookups(state: dict):
    for trace in state.get("tool_calls") or []:
        name = trace.get("name")
        if name not in {"pricing.get_quote", "pricing.quote_order"} or "result" not in trace:
            continue
        result = trace.get("result")
        if not isinstance(result, dict) or result.get("error"):
            continue
        source_trace = {"name": name, "args": _memory_tool_args(trace.get("args") or {})}
        if name == "pricing.quote_order":
            units = result.get("units")
            if not isinstance(units, list):
                continue
            for unit in units:
                if not isinstance(unit, dict):
                    continue
                price = unit.get("final_price_vnd")
                if isinstance(price, int) and not isinstance(price, bool) and price >= 0:
                    yield price, unit, source_trace
        else:
            price = result.get("final_price_vnd")
            if isinstance(price, int) and not isinstance(price, bool) and price >= 0:
                yield price, result, source_trace


def _views_for_newly_confirmed(state: dict, entities: list) -> list[_EntityView]:
    """Re-propose a value the customer confirmed in *this* turn."""
    turn_id = state.get("turn_id")
    seen = {(view.name, repr(view.value)) for view in entities}
    views = []
    for slot in (state.get("working_slots") or {}).values():
        if slot.get("status") != "confirmed" or slot.get("source_turn_id") != turn_id:
            continue
        key = (slot["name"], repr(slot["value"]))
        if key in seen:
            continue
        evidence = [item for item in slot.get("evidence") or [] if item]
        if not evidence:
            continue
        seen.add(key)
        views.append(_EntityView({
            "name": slot["name"], "value": slot["value"],
            "source_turn_id": turn_id, "source_text": evidence[-1]}))
    return views


def _call_key(tool: str, args: dict) -> tuple:
    """Identify one lookup, so the same call is not proposed twice from both sources."""
    return (tool, tuple(sorted((str(key), repr(value)) for key, value in (args or {}).items())))


def _candidate_for_trace(trace: dict, index: int, source: TurnSource,
                         turn_id: str) -> MemoryCandidate | None:
    """An event for a tool recorded in tool_calls, where only the shape says what happened."""
    name = trace.get("name")
    if not isinstance(name, str) or not name:
        return None
    data = trace.get("result")
    if "result" not in trace:
        outcome = ToolOutcome.UNKNOWN
    elif isinstance(data, dict) and data.get("error"):
        outcome = ToolOutcome.FAILED
    else:
        outcome = ToolOutcome.COMMITTED
    return candidate_from_tool_outcome(
        tool_name=name, args=_memory_tool_args(trace.get("args") or {}), outcome=outcome,
        tool_call_ref=f"{turn_id}#{index}", source=source, turn_id=turn_id)


def _candidate_for_outcome(outcome: dict, source: TurnSource,
                           turn_id: str) -> MemoryCandidate | None:
    payload = outcome.get("payload") or {}
    error = payload.get("error") or {}
    kind = error.get("kind")
    if kind == "validation":
        return None
    if payload.get("ok"):
        result = ToolOutcome.COMMITTED
    elif kind in _UNDECIDED_KINDS:
        result = ToolOutcome.UNKNOWN
    else:
        result = ToolOutcome.FAILED
    trace = outcome.get("trace") or {}
    return candidate_from_tool_outcome(
        tool_name=trace.get("name") or outcome.get("name") or "unknown",
        args=_memory_tool_args(trace.get("args") or {}), outcome=result,
        tool_call_ref=outcome.get("id") or turn_id, source=source, turn_id=turn_id)


class _EntityView:
    """Adapts a perception entity dict to the attribute access extraction expects."""

    # ``polarity`` is carried deliberately. With ``__slots__``, leaving it out does not
    # raise -- it just makes every entity look as though perception had no opinion, so
    # capture would silently fall back to reading the evidence text and the model's
    # scope-aware judgement would never be used.
    __slots__ = ("name", "value", "source_turn_id", "source_text", "polarity")

    def __init__(self, item: dict) -> None:
        self.name = item.get("name")
        self.value = item.get("value")
        self.source_turn_id = item.get("source_turn_id")
        self.source_text = item.get("source_text")
        self.polarity = item.get("polarity")


def _resolved_recall(state: dict, services: MemoryServices):
    if not services.enabled:
        return None
    identity = state.get("identity") or {}
    if identity.get("status") != "resolved" or not identity.get("customer_ref"):
        return None
    customer_ref = identity["customer_ref"]
    recall = services.recall_engine(state["call_date"])
    return customer_ref, recall


def recall_episodic_patch(state: dict, services: MemoryServices) -> dict | None:
    """Load an episodic snapshot once per (session, resolved customer) scope."""
    resolved = _resolved_recall(state, services)
    if resolved is None:
        return None
    customer_ref, recall = resolved
    episodes = recall.recent_episodes(customer_ref)
    return {
        "items": [{
            "session_id": episode.business_session_ref,
            "date": episode.call_date.isoformat(),
            "channel": episode.channel,
            "summary": episode.summary_text or "",
            "summary_state": str(episode.summary_state),
            "outcome": str(episode.outcome) if episode.outcome else None,
        } for episode in episodes],
        "sources": [episode.business_session_ref for episode in episodes],
        "snapshot_scope": {"session_id": state["session_id"],
                           "customer_ref": customer_ref},
    }


def recall_profile_patch(state: dict, services: MemoryServices) -> dict | None:
    """Refresh the profile and dated commerce snapshot for the current user turn."""
    resolved = _resolved_recall(state, services)
    if resolved is None:
        return None
    customer_ref, recall = resolved
    view = recall.profile_view(customer_ref)
    return {
        "profile": {
            "data": {
                fact.btc_export_key: {
                    "value": fact.value, "status": fact.status,
                    "confirmation": str(fact.confirmation_status),
                    "source": fact.source_ref,
                } for fact in view.facts
            },
            "customer_ref": customer_ref,
            "version": len(view.facts),
            "must_not_ask": list(view.must_not_ask),
            "stale_warnings": list(view.stale_warnings),
        },
        "commerce": {
            "quotes_history": [{
                "sku": quote.sku,
                "variant_sku": quote.variant_sku,
                "price_quoted_vnd": quote.price_quoted_vnd,
                "promo_code": quote.promo_code,
                "quoted_on": quote.quoted_on.isoformat(),
                "is_current_price": False,
            } for quote in services.store.load_quotes(customer_ref)],
            "orders": [],
            "journeys": [{
                "need_scope": journey.need_scope,
                "status": str(journey.status),
                "pending_action": journey.pending_action,
                "blocker": journey.blocker,
                "episodes": len(journey.episode_ids),
                "last_activity_at": journey.last_activity_at.isoformat(),
                "is_stale": recall.journey_is_stale(journey),
            } for journey in recall.open_journeys(customer_ref)],
        },
    }


#: How many semantic memories reach one turn. Small deliberately: these compete with the
#: structured brief for the same token budget, and a structured fact is always the better
#: use of the room because it carries a status and a source.
SEMANTIC_RECALL_LIMIT = 4

def recall_semantic_patch(state: dict, services: MemoryServices) -> dict | None:
    """Mem0 memories for this customer, or ``None`` when none may be read.

    The identity check is in ``_resolved_recall`` and is not duplicated here: an
    unresolved caller gets ``None``, which is the read gate doing its job. What this
    function adds is the second half of the gate -- a *bounded* projection, queried by
    what the turn is actually about rather than dumped wholesale.
    """
    resolved = _resolved_recall(state, services)
    if resolved is None:
        return None
    customer_ref, _ = resolved
    query = _semantic_query(state)
    items: list[dict[str, Any]] = []
    for scope in ("profile", "episodic"):
        try:
            hits = (services.semantic.search(
                        customer_ref=customer_ref, query=query, scope=scope,
                        limit=SEMANTIC_RECALL_LIMIT)
                    if query else
                    services.semantic.all_for(customer_ref=customer_ref, scope=scope,
                                              limit=SEMANTIC_RECALL_LIMIT))
        except Exception as error:
            # Recall is an enhancement over a brief that is already complete without it.
            # A vector store that is down must not take the turn with it.
            services.last_error = f"semantic_recall:{error}"
            continue
        items.extend({"text": hit.content, "scope": hit.scope,
                      "source_turn_ref": hit.source_turn_ref,
                      "memory_id": hit.memory_id} for hit in hits)
    if not items:
        return None
    return {"items": items[:SEMANTIC_RECALL_LIMIT * 2], "customer_ref": customer_ref,
            "query": query}


def _semantic_query(state: dict) -> str:
    """What this turn is about, in the words the turn itself used.

    Built from perception rather than from the raw utterance: the intent and the entity
    names are already the turn's own summary of itself, and sending the utterance would
    make the query carry whatever identifier the customer happened to say.
    """
    perception = state.get("perception") or {}
    parts = [str(perception.get("intent") or "")]
    parts.extend(str(entity.get("name") or "")
                 for entity in perception.get("entities") or [])
    return " ".join(part for part in parts if part).strip()


def recall_patch(state: dict, services: MemoryServices) -> dict | None:
    """Compatibility helper returning every memory branch available to the state."""
    profile = recall_profile_patch(state, services)
    episodic = recall_episodic_patch(state, services)
    if profile is None or episodic is None:
        return None
    return {**profile, "episodic": episodic}


def remember_turn(state: dict, services: MemoryServices) -> dict:
    """Persist what this turn produced; return the state patch, never an exception."""
    if not services.enabled:
        return {}
    try:
        return _remember(state, services)
    except Exception as error:  # noqa: BLE001 - a memory fault must not fail a turn
        services.last_error = f"{type(error).__name__}: {error}"
        return {"profile_update": {
            "patch": {"error": type(error).__name__},
            "source_turn_id": state["turn_id"], "status": "failed"}}


def _remember(state: dict, services: MemoryServices) -> dict:
    subject = subject_from_state(state)
    source = turn_source(state, services)
    # Traced before the candidates are built, so a turn that produces none still says
    # what it had to work with. "No candidates" and "candidates that were all refused"
    # are different bugs, and the return below used to make them look the same.
    capture_trace.trace_perception(state)
    capture_trace.trace_working(state)
    # Computed from the unfiltered entities, because candidates_for_turn has already
    # dropped the contested ones by the time it returns -- so the fact that there *was*
    # a conflict has to be read before the filtering, or it is lost with them.
    contested = ambiguous_keys(candidates_from_entities(
        [_EntityView(item) for item in (state.get("perception") or {}).get("entities", [])],
        source, turn_id=state["turn_id"]))
    candidates = candidates_for_turn(state, source)
    capture_trace.trace_candidates(state, candidates)
    if contested:
        capture_trace.record("ambiguous", turn_id=state.get("turn_id"),
                             canonical_keys=list(contested))
    if not candidates:
        return _patch_from(TurnWriteResult(()), state, contested)
    engine = services.write_engine(state["call_date"])
    episode = _ensure_episode(state, subject, engine) if subject.is_resolved else None
    result = engine.write_turn(candidates=candidates, subject=subject, source=source,
                               episode=episode)
    capture_trace.trace_outcomes(state, result)
    if episode is not None:
        link_journey(state, engine, episode)
    return _patch_from(result, state, contested)


def _ensure_episode(state: dict, subject: SessionSubject, engine: WriteEngine):
    """Open this session's episode if it is not open yet."""
    existing = engine.episodes.current_episode(state["session_id"])
    if existing is not None:
        return existing
    episode, _ = engine.episodes.open(
        episode_id=f"ep-{state['session_id']}", customer_ref=subject.customer_ref,
        business_session_ref=state["session_id"], channel=state["channel"],
        operation_id=f"open|{state['session_id']}")
    return episode


#: What to ask, per reason the write was put off. The agent reads ``question`` and
#: asks it, so a reason code here reaches the customer verbatim -- which is what used
#: to happen, and why a deferred change of mind was never resolved into a write.
_DEFERRAL_QUESTIONS = {
    "conflict_with_confirmed":
        "Khách đã đổi ý so với lựa chọn đã chốt trước đó. Xác nhận lại lựa chọn mới?",
    "unverified_subject":
        "Chưa xác minh được khách. Xác nhận lại thông tin định danh?",
    "needs_confirmation":
        "Thông tin này cần khách xác nhận trước khi lưu. Xác nhận lại?",
}

#: Deliberately not the reason code: an unmapped reason must still produce a sentence
#: a customer can answer, because the fallback is what a new reason code lands on.
_DEFAULT_DEFERRAL_QUESTION = "Cần xác nhận lại thông tin này với khách?"


def _question_for(reason_code: str | None) -> str:
    """A question the agent can actually ask, for a write that was put off."""
    return _DEFERRAL_QUESTIONS.get(reason_code or "", _DEFAULT_DEFERRAL_QUESTION)


def _ambiguity_items(contested: Iterable[str], state: dict) -> list[dict]:
    """Open questions for keys this turn asserted two values for.

    Dropping both is the right write and the wrong ending: it would be a second silent
    loss, which is the failure this whole investigation started from. The customer is
    the only one who can say which value they meant, so the agent is given something to
    ask.
    """
    return [{
        "id": f"ambiguous-{state['turn_id']}-{key}",
        "kind": "memory_ambiguous",
        "subject_ref": (state.get("identity") or {}).get("customer_ref") or "unverified",
        "question": _AMBIGUOUS_CHOICE_QUESTION,
        "proposed_value": None,
        "source_turn_id": state["turn_id"],
    } for key in contested]


_AMBIGUOUS_CHOICE_QUESTION = (
    "Khách nêu hai giá trị khác nhau trong cùng một lượt. Hỏi lại khách chốt giá trị nào?"
)


def _patch_from(result: TurnWriteResult, state: dict,
                contested: Iterable[str] = ()) -> dict:
    """Carry deferred candidates into pending_items and clear a settled update."""
    patch: dict[str, Any] = {}
    deferred = _ambiguity_items(contested, state) + [{
        "id": outcome.candidate_id,
        "kind": "memory_deferred",
        "subject_ref": outcome.admission.customer_ref or "unverified",
        "question": _question_for(outcome.reason_code),
        "proposed_value": None,
        "source_turn_id": state["turn_id"],
    } for outcome in result.deferred]
    existing = list(state.get("pending_items") or [])
    known = {item["id"] for item in existing}
    additions = [item for item in deferred if item["id"] not in known]
    if additions:
        patch["pending_items"] = existing + additions
    if state.get("profile_update") and result.receipts:
        patch["profile_update"] = None
    return patch


@dataclass(frozen=True)
class ErasureResult:
    """What an erasure removed, and what it could not reach."""

    customer_ref: str
    sessions: tuple[str, ...]
    before: dict[str, int]
    after: dict[str, int]
    unreachable: tuple[str, ...]

    @property
    def store_is_clear(self) -> bool:
        """Whether every count this store can see reached zero."""
        return all(count == 0 for count in self.after.values())


UNREACHABLE_COPIES: tuple[str, ...] = (
    "sqlite WAL frames not yet checkpointed",
    "database backups",
    "exported evaluation traces and logs",
    "LangGraph checkpoints in other processes",
    "the CRM seed, which can re-introduce an erased customer",
)


def erase_customer(state: dict, services: MemoryServices, *, customer_ref: str,
                   reason: str, trust_by_session: dict | None = None) -> ErasureResult:
    """Erase a customer from memory and from the working state this process holds."""
    if not services.enabled:
        return ErasureResult(customer_ref, (), {}, {}, UNREACHABLE_COPIES)
    sessions = services.store.sessions_for(customer_ref)
    before = services.store.erasure_report(customer_ref)
    services.store.erase_customer(customer_ref, reason)
    for session in sessions:
        (trust_by_session or {}).pop(session, None)
    return ErasureResult(customer_ref, sessions, before,
                         services.store.erasure_report(customer_ref),
                         UNREACHABLE_COPIES)


def close_session(state: dict, services: MemoryServices, *,
                  summary_text: str | None = None,
                  outcome: EpisodeOutcome | None = None,
                  close_mode: CloseMode = CloseMode.EXPLICIT,
                  identity_status_final: str | None = None,
                  candidate_count: int = 0) -> None:
    """Close this session's episode, or record it as orphaned."""
    if not services.enabled:
        return
    engine = services.write_engine(state["call_date"])
    episode = engine.episodes.current_episode(state["session_id"])
    if episode is None:
        status = identity_status_final or (
            (state.get("identity") or {}).get("status") or "unresolved")
        if status == "resolved":
            return
        engine.episodes.record_orphan(
            business_session_ref=state["session_id"], channel=state["channel"],
            identity_status_final=_known_status(status),
            candidate_count=candidate_count,
            turn_count=len(state.get("messages") or []))
        return
    engine.episodes.close(
        episode=episode, close_mode=close_mode,
        operation_id=f"close|{state['session_id']}",
        summary_text=summary_text, outcome=outcome,
        unresolved_items=tuple(
            item["question"] for item in (state.get("pending_items") or [])))
    _advance_journey_on_outcome(state, engine, episode, outcome)


def _advance_journey_on_outcome(state: dict, engine: WriteEngine, episode,
                                outcome: EpisodeOutcome | None) -> None:
    """Move this episode's journey as far as the recorded outcome actually proves."""
    status = _OUTCOME_STATUS.get(str(outcome)) if outcome is not None else None
    if status is None:
        return
    journey = next((j for j in engine.episodes.open_journeys(
        episode.customer_ref, limit=_JOURNEY_WINDOW)
        if episode.episode_id in j.episode_ids), None)
    if journey is None or journey.status == status:
        return
    engine.episodes.advance_journey(
        journey=journey, status=status,
        operation_id=f"journey-outcome|{journey.journey_id}|{episode.episode_id}",
        transition_source=f"episode_outcome:{episode.episode_id}:{outcome}",
        pending_action=_PENDING_ACTION.get(str(outcome)))


_PENDING_ACTION = {
    "hen_goi_lai": "Khách đang cân nhắc; tiếp nối từ lần tư vấn trước.",
    "chot_don": "Đơn chưa được xác nhận bằng công cụ; đối soát trước khi khẳng định.",
}
