"""The agent's side of the memory boundary: graph state in, memory calls out.

This module depends on ``memory`` and not the other way round, deliberately. The memory
package knows nothing about ``AgentState``, LangGraph or this project's node names, so it can
be tested without a graph and reused by the evaluation harness and the MCP adapter without
dragging the agent in.

Four things it is responsible for, and one it refuses:

* **Building the subject.** ``SessionSubject`` is assembled from ``state["identity"]`` —
  which the identity node wrote from a CRM lookup — and never from perception. A model that
  could name the customer could name someone else's.
* **Collecting candidates.** Perception entities from this turn, plus one event per tool that
  actually ran. Nothing from earlier turns: those were already offered when they happened.
* **Reading the brief** into ``retrieval_context``, where the existing private-context
  invalidation already covers it: an identity boundary resets that group, so a brief about
  the previous caller cannot survive a speaker change.
* **Recording a failed write** in ``profile_update``, which exists in state for exactly this.
  A write that did not land leaves the turn successful and the fact pending.

What it refuses: it never lets a memory failure fail a turn. The reply is already correct and
already sent; losing a remembered fact is a smaller harm than losing the answer, and the
design makes the retry the next session close rather than this request.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import TurnWriteResult, WriteEngine
from ecommerce_callcenter_agent.memory.extraction import (
    candidate_from_tool_outcome, candidates_from_entities,
)
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, JourneyStatus, MemoryCandidate,
    ToolOutcome,
)
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore

#: Tool error kinds that leave the outcome genuinely undecided rather than failed. The tool
#: contract is explicit that a timeout means "not known", and the difference decides whether
#: the next session has to reconcile an order that may already exist.
_UNDECIDED_KINDS = frozenset({"timeout", "transport"})


@dataclass
class MemoryServices:
    """A store and the engines over it, held per process rather than per turn.

    Carried on the runtime context beside ``crm_client``, not in graph state: the store owns a
    live SQLite connection, and a checkpointer would try to serialise it.

    ``enabled`` exists so the baseline condition the evaluation needs — an agent with no
    memory at all — is a flag rather than a second code path. A disabled service answers
    every read with nothing and drops every write, which is what "no memory" means.
    """

    store: MemoryStore
    enabled: bool = True
    #: Set when a write fails, so the operator sees it without reading the ledger.
    last_error: str | None = field(default=None, repr=False)

    def clock(self, call_date: date | str) -> BusinessClock:
        """A clock for one turn's business day.

        Built per turn from the request, never from ``datetime.now``: replaying a 2026-10-15
        scenario must classify an eight-month-old address as stale whatever today is.
        """
        if isinstance(call_date, str):
            return BusinessClock.from_iso(call_date)
        return BusinessClock(call_date)

    def write_engine(self, call_date: date | str) -> WriteEngine:
        return WriteEngine(self.store, self.clock(call_date))

    def recall_engine(self, call_date: date | str) -> RecallEngine:
        return RecallEngine(self.store, self.clock(call_date))


def subject_from_state(state: dict) -> SessionSubject:
    """Build the verified subject from resolved identity.

    ``confirmed_slots`` is translated from the agent's working state, where the keys are the
    slot names the conversation uses, into the canonical keys the registry knows. A slot the
    registry does not recognise is dropped rather than guessed at: confirmation is the
    permission to act on a value, so inventing one is the expensive kind of wrong.
    """
    identity = state.get("identity") or {}
    status = identity.get("status") or "unresolved"
    if status != "resolved" or not identity.get("customer_ref"):
        # SessionSubject refuses to carry a customer alongside an unresolved status, which is
        # what stops a guess from becoming an attribution.
        return SessionSubject(status=_known_status(status))
    return SessionSubject(
        status="resolved", customer_ref=identity["customer_ref"],
        confirmed_slots=_confirmed_canonical_keys(state))


def _known_status(status: str) -> str:
    """Collapse any non-failure status to ``unresolved``.

    Reached only when identity cannot be acted on; "resolved" arrives only without a customer
    reference, which is nothing to attribute a fact to. ``close_session`` filters a genuinely
    resolved session out first, where the collapse would be a false record, not a default.
    """
    return status if status in ("unresolved", "not_found", "ambiguous", "error") \
        else "unresolved"


def _confirmed_canonical_keys(state: dict) -> frozenset[str]:
    from ecommerce_callcenter_agent.memory import keys

    canonical = set()
    for slot in (state.get("confirmed_slots") or {}):
        # "product:SKU-AP-X/color" -> "color". The scope says which product or order the
        # confirmation belongs to; only the trailing name can match a registry key. Without
        # a scope separator the whole ref is the name, less any visibility prefix --
        # ``rpartition`` would otherwise hand back the ref unchanged and match nothing.
        name = slot.rpartition("/")[2] if "/" in slot else slot.split(":", 1)[-1]
        spec = keys.spec_for_export(name) or keys.spec_for_entity(name)
        if spec is not None:
            canonical.add(spec.canonical_key)
    return frozenset(canonical)


def turn_source(state: dict, services: MemoryServices) -> TurnSource:
    """Where this turn's observations came from.

    ``btc_call_ref`` is left unset here. It is a locator into an evaluation trace, not a
    property of a live session, and the evaluation adapter supplies it; inventing one from the
    session id would put a fabricated locator in front of a grader.
    """
    return TurnSource(
        business_session_ref=state["session_id"],
        source_turn_ref=state["turn_id"],
        call_date=services.clock(state["call_date"]).call_date)


def candidates_for_turn(state: dict, source: TurnSource) -> tuple[MemoryCandidate, ...]:
    """Everything this turn proposes: perception entities and tools that ran.

    Tools are read from two places on purpose. ``tool_outcomes`` is the better source -- it
    carries the call id and the error kind, which is what separates a timeout from a failure
    -- but ``observe`` clears the group once it has published the tool messages, and this
    runs after the graph has finished. Without the ``tool_calls`` fallback no tool event ever
    reached an episode, even though the mapping for them was in place.
    """
    perception = state.get("perception") or {}
    entities = [_EntityView(item) for item in perception.get("entities", [])]
    entities.extend(_views_for_newly_confirmed(state, entities))
    proposals = list(candidates_from_entities(entities, source, turn_id=state["turn_id"]))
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


#: An episode outcome is the host's record of how a call ended, so it is evidence a journey
#: may move on. Two statuses are deliberately unreachable from here:
#:
#: * ``CALLBACK_SCHEDULED`` would need ``schedule.callback`` to have confirmed an appointment.
#:   "Em gọi lại chị sau" is a promise, and recording a promise as a booked slot is how a
#:   customer ends up waiting for a call nothing scheduled.
#: * ``ORDERED`` would need ``order.create``. The commerce server publishes neither tool, so
#:   ``chot_don`` maps to ``ORDERING`` -- the conversation reached that point, the order did
#:   not. The distinction is the one the brief cares about most.
_OUTCOME_STATUS = {
    "hen_goi_lai": JourneyStatus.WAITING_DECISION,
    "tu_choi": JourneyStatus.DECLINED,
    "chot_don": JourneyStatus.ORDERING,
}


def need_scope_for(state: dict) -> str | None:
    """Which need this session is about, or ``None`` when there is no evidence yet.

    The evidence is the product the conversation is *about*, which is a different question
    from whether the customer may be acted upon. ``confirmed`` is permission to act; a need
    scope only has to say what the call concerns, and a product the customer named -- with the
    verbatim quote working memory stores beside it -- says that.

    This was ``confirmed`` only, and over the seven public scenarios it opened **no journeys at
    all**: real customers say "chị muốn hỏi máy lọc không khí cho phòng ngủ", not "chị lấy
    SKU-AP-X". Requiring a decision verb beside a named SKU made the feature unreachable
    outside its own tests.

    What it still refuses is the thing rule A is about: with no product identified, the
    episode is left unlinked rather than joined to a guess. A customer asking about a new
    purifier while chasing an old order has two needs, and merging them on ``customer_ref``
    alone would answer each with the other's history.

    **The identifier has to come from a tool.** Keying on the product name perception emits
    was tried and split a single need in two: across the public scenarios one scenario's two
    calls produced ``product:AirPure X`` and ``product:Máy lọc không khí AirPure X``, which is
    the same purifier under two names. A transcribed name is not an identifier. A sku a
    commerce tool accepted is, and one was available in every call of every scenario.
    """
    skus = {sku for sku in (
        (trace.get("args") or {}).get("sku") for trace in state.get("tool_calls") or [])
        if isinstance(sku, str) and sku}
    if len(skus) != 1:
        # A turn that priced two products has not identified a need, and taking the last
        # lookup was wrong: observed on a real call, the agent priced AirPure Y, then Xiaomi
        # 4 Lite, then checked stock on both, so "last" was the product the customer did not
        # choose -- and the callback outcome landed on it. Lookup order inside a turn says
        # nothing about what was chosen, so an ambiguous turn identifies nothing and the next
        # unambiguous one does.
        return None
    return f"product:{skus.pop()}"


def link_journey(state: dict, engine: WriteEngine, episode) -> None:
    """Attach this episode to the journey continuing the same need, opening one if needed.

    Matched on ``need_scope`` and nothing else, so two open needs stay two journeys.
    ``attach_episode`` returns the journey unchanged when the link already exists, which is
    what makes a replayed turn harmless.

    Opening a journey does not advance it: a new need starts at ``consulting`` whatever the
    conversation later decides, and only an outcome the host recorded moves it.
    """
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


#: Wide enough to find a second open need, matching the window the call brief is given.
_JOURNEY_WINDOW = 8


def _slug(scope: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in scope).strip("-")


def quote_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """A quote for every price this turn's reply actually told the customer.

    Three things have to line up, and the middle one is the whole point:

    1. A pricing lookup succeeded this turn, so there is a figure with commerce behind it.
    2. **The reply states that figure.** Calling ``pricing.get_quote`` is not quoting. The
       graded slot is the price the customer heard, and a lookup nobody voiced would let a
       later call claim it told them something it never said.
    3. The caller is resolved, so the quote has an owner. Admission enforces that.

    The provenance is ``AGENT_CLAIM``, which is not a convention here: ``MemoryCandidate``
    refuses an agent claim aimed at ``profile_fact``, so this cannot drift into the profile
    and become a standing price. ``promo_code`` travels on the same row, because the promotion
    is a condition of that price rather than a separate fact.
    """
    from ecommerce_callcenter_agent.agent.working import says_amount

    reply = _reply_text(state)
    if not reply:
        return []
    candidates = []
    for index, (price, data, trace) in enumerate(_priced_lookups(state)):
        sentence = says_amount(reply, price)
        if sentence is None:
            # Looked up but not said. Nothing was communicated, so nothing is recorded.
            continue
        sku = data.get("sku")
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
                # Only promotions in force on the business date. The tool reports expired and
                # ineligible ones separately so they can be explained, not applied.
                "promo_code": applied[0] if applied else None,
                "promo_conditions": {"applied_promos": applied},
                "source_tool_trace": trace,
                "delivery_evidence": {"turn_ref": state["turn_id"],
                                      "source_text": sentence},
            }))
    return candidates


def _reply_text(state: dict) -> str:
    """What the agent said this turn, as the customer received it.

    ``final_response`` rather than the last message: it is the text the output guard passed
    and the runtime returned, so it is the only string we know the customer was given.
    """
    reply = state.get("final_response")
    return reply if isinstance(reply, str) else ""


def _priced_lookups(state: dict):
    """Successful pricing results from this turn, as ``(price, data, trace)``.

    Read from ``tool_calls``, which survives the turn; ``tool_outcomes`` is cleared by
    ``observe`` long before remembering runs.
    """
    for trace in state.get("tool_calls") or []:
        if trace.get("name") != "pricing.get_quote" or "result" not in trace:
            continue
        data = trace.get("result")
        price = data.get("final_price_vnd") if isinstance(data, dict) else None
        if isinstance(price, int) and not isinstance(price, bool) and price >= 0:
            yield price, data, {"name": trace["name"], "args": trace.get("args") or {}}


def _views_for_newly_confirmed(state: dict, entities: list) -> list[_EntityView]:
    """Re-propose a value the customer confirmed in *this* turn.

    A confirmation usually arrives a turn after the value does: the customer says "bản màu
    trắng", the agent asks, and the customer answers "đúng rồi". By then perception has no
    colour entity to offer, so without this the stored fact would stay ``stated`` for ever
    and the confirmation would exist only in working memory.

    Re-proposing it lets admission do the promotion, from the subject's confirmed slots --
    the same single route as before, with no second way to reach ``confirmed``. The evidence
    carried is the slot's own, which is the agent's question and the customer's answer.
    """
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
            # No quote, no candidate. A fact whose provenance cannot be shown is one a
            # grader cannot check, and extraction refuses it anyway.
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
    """An event for a tool recorded in ``tool_calls``, where only the shape says what happened.

    A trace holds ``result`` when the call succeeded and omits it otherwise, and it carries no
    error kind, so a refused call cannot be told from a timed-out one. The absent case is
    therefore recorded as ``UNKNOWN`` rather than ``FAILED``: the tool contract is explicit
    that no result does not prove the operation did not happen, and claiming a failure we did
    not observe is the error that matters. Validation failures never produce a trace at all.

    The reference is positional because the trace schema forbids an id. It is stable for a
    turn, so a replayed turn proposes the same candidate rather than a second one.
    """
    name = trace.get("name")
    if not isinstance(name, str) or not name:
        return None
    outcome = ToolOutcome.COMMITTED if "result" in trace else ToolOutcome.UNKNOWN
    return candidate_from_tool_outcome(
        tool_name=name, args=trace.get("args") or {}, outcome=outcome,
        tool_call_ref=f"{turn_id}#{index}", source=source, turn_id=turn_id)


def _candidate_for_outcome(outcome: dict, source: TurnSource,
                           turn_id: str) -> MemoryCandidate | None:
    payload = outcome.get("payload") or {}
    error = payload.get("error") or {}
    kind = error.get("kind")
    if kind == "validation":
        # The call was refused before it ran, so nothing happened to remember.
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
        args=trace.get("args") or {}, outcome=result,
        tool_call_ref=outcome.get("id") or turn_id, source=source, turn_id=turn_id)


class _EntityView:
    """Adapts a perception entity dict to the attribute access extraction expects.

    A small shim rather than importing the agent's ``Entity`` model into memory: the state
    group holds plain dicts after a checkpoint round trip, and the extraction layer should not
    have to know which of the two it was handed.
    """

    __slots__ = ("name", "value", "source_turn_id", "source_text")

    def __init__(self, item: dict) -> None:
        self.name = item.get("name")
        self.value = item.get("value")
        self.source_turn_id = item.get("source_turn_id")
        self.source_text = item.get("source_text")


# --------------------------------------------------------------------------- read

def recall_patch(state: dict, services: MemoryServices) -> dict | None:
    """The ``retrieval_context`` groups memory can fill, or ``None`` when it cannot.

    Returns ``None`` for an unresolved caller and for a disabled service, so the retrieval
    node keeps its existing "not configured" answer rather than reporting an empty success.
    The difference matters: an empty profile for a customer we have never met is a fact, while
    an empty profile because nobody wired memory up is a defect.
    """
    if not services.enabled:
        return None
    identity = state.get("identity") or {}
    if identity.get("status") != "resolved" or not identity.get("customer_ref"):
        return None
    customer_ref = identity["customer_ref"]
    recall = services.recall_engine(state["call_date"])
    view = recall.profile_view(customer_ref)
    episodes = recall.recent_episodes(customer_ref)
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
            # The number of facts, not a row version: there is no single revision for a whole
            # profile, and reporting one would invite callers to compare across customers.
            "version": len(view.facts),
            "must_not_ask": list(view.must_not_ask),
            "stale_warnings": list(view.stale_warnings),
        },
        "commerce": {
            # Every entry carries the day it was quoted, and nothing here is today's price.
            # That is what lets a returning caller be told "hôm đó bên em báo chị X" without
            # the agent being able to repeat X as the current offer.
            "quotes_history": [{
                "sku": quote.sku,
                "variant_sku": quote.variant_sku,
                "price_quoted_vnd": quote.price_quoted_vnd,
                "promo_code": quote.promo_code,
                "quoted_on": quote.quoted_on.isoformat(),
                "is_current_price": False,
            } for quote in services.store.load_quotes(customer_ref)],
            "orders": [],
            # The two most recent open needs, which is the window the call brief gets. Each
            # says whether it has gone quiet: a need nobody has touched for a quarter is
            # history to re-confirm, not a live intention to resume.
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
        "episodic": {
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
        },
    }


# --------------------------------------------------------------------------- write

def remember_turn(state: dict, services: MemoryServices) -> dict:
    """Persist what this turn produced; return the state patch, never an exception.

    The reply has already been validated and is about to be returned. A memory fault here is
    recorded in ``profile_update`` as pending and retried at session close; failing the turn
    over it would trade a correct answer for a stored fact, which is the wrong way round.
    """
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
    candidates = candidates_for_turn(state, source)
    if not candidates:
        return {}
    engine = services.write_engine(state["call_date"])
    episode = _ensure_episode(state, subject, engine) if subject.is_resolved else None
    result = engine.write_turn(candidates=candidates, subject=subject, source=source,
                               episode=episode)
    if episode is not None:
        # After the writes, so a product confirmed in this very turn is already in state.
        link_journey(state, engine, episode)
    return _patch_from(result, state)


def _ensure_episode(state: dict, subject: SessionSubject, engine: WriteEngine):
    """Open this session's episode if it is not open yet.

    Keyed on ``business_session_ref``, so a second call returns the first episode rather than
    a duplicate. Only reached for a resolved caller: an episode is where turn content
    accumulates, and the unresolved case records counts instead.
    """
    existing = engine.episodes.current_episode(state["session_id"])
    if existing is not None:
        return existing
    episode, _ = engine.episodes.open(
        episode_id=f"ep-{state['session_id']}", customer_ref=subject.customer_ref,
        business_session_ref=state["session_id"], channel=state["channel"],
        operation_id=f"open|{state['session_id']}")
    return episode


def _patch_from(result: TurnWriteResult, state: dict) -> dict:
    """Carry deferred candidates into ``pending_items`` and clear a settled update.

    A deferred candidate is one the store refused to decide — an unresolved caller, or a value
    contradicting something the customer confirmed. Both mean "ask again", and
    ``pending_items`` is where the agent already keeps that kind of question.
    """
    patch: dict[str, Any] = {}
    deferred = [{
        "id": outcome.candidate_id,
        "kind": "memory_deferred",
        "subject_ref": outcome.admission.customer_ref or "unverified",
        "question": outcome.reason_code or "cần xác nhận lại",
        "proposed_value": None,
        "source_turn_id": state["turn_id"],
    } for outcome in result.deferred]
    existing = list(state.get("pending_items") or [])
    known = {item["id"] for item in existing}
    additions = [item for item in deferred if item["id"] not in known]
    if additions:
        # Only when something is actually new. Writing the key with unchanged contents would
        # bump the state group on every retry of a turn that defers the same candidate.
        patch["pending_items"] = existing + additions
    if state.get("profile_update") and result.receipts:
        # The pending write from an earlier turn has now landed.
        patch["profile_update"] = None
    return patch


@dataclass(frozen=True)
class ErasureResult:
    """What an erasure removed, and what it could not reach.

    ``unreachable`` is populated, not empty. Naming the copies this process cannot touch is
    the difference between an erasure and a claim about one, and the design is explicit that
    the strongest claim this layer may make is that its own rows are gone.
    """

    customer_ref: str
    sessions: tuple[str, ...]
    before: dict[str, int]
    after: dict[str, int]
    unreachable: tuple[str, ...]

    @property
    def store_is_clear(self) -> bool:
        """Whether every count this store can see reached zero.

        ``operation_ledger`` is excluded: its rows are redacted rather than deleted, so a
        replayed write finds its receipt instead of resurrecting the fact, and the count that
        matters there is how many still name the customer — which is what the report shows.
        """
        return all(count == 0 for count in self.after.values())


#: Copies of a customer's data this process cannot remove, named so an erasure report cannot
#: be mistaken for a guarantee. Each belongs to a different owner, per the design's §10.3.
UNREACHABLE_COPIES: tuple[str, ...] = (
    "sqlite WAL frames not yet checkpointed",
    "database backups",
    "exported evaluation traces and logs",
    "LangGraph checkpoints in other processes",
    "the CRM seed, which can re-introduce an erased customer",
)


def erase_customer(state: dict, services: MemoryServices, *, customer_ref: str,
                   reason: str, trust_by_session: dict | None = None) -> ErasureResult:
    """Erase a customer from memory and from the working state this process holds.

    Three layers, because they have three different owners and only two are provable here:

    1. The store's own rows, which :meth:`erase_customer` removes in one transaction.
    2. The per-session PII vault, which holds the raw identifiers the masking tokens resolve
       to. The design records that these vaults are never evicted and calls it a conflict
       with the erasure commitment; an explicit erasure is exactly the moment to drop them,
       even though a general eviction policy is still someone else's work.
    3. Everything else, which is listed rather than claimed.

    The sessions are read before the delete, since afterwards nothing says which they were.
    """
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
    """Close this session's episode, or record it as orphaned.

    Called by the host, because nothing in this runtime knows when a session ended: a hotline
    call ends when the line drops and a chat after thirty idle minutes, and neither signal
    reaches a request/response API. Leaving it to an explicit call keeps that gap visible
    instead of inferring an end from the last turn, which would close a session the customer
    is still thinking about.
    """
    if not services.enabled:
        return
    engine = services.write_engine(state["call_date"])
    episode = engine.episodes.current_episode(state["session_id"])
    if episode is None:
        status = identity_status_final or (
            (state.get("identity") or {}).get("status") or "unresolved")
        if status == "resolved":
            # A known caller who said nothing worth storing is not an orphan: that table is
            # for sessions whose caller was never identified, and its CHECK has no
            # 'resolved' value, so filing one there rewrote the status into a false record.
            # Nothing is stored instead, so the call does not reach a later brief.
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
    """Move this episode's journey as far as the recorded outcome actually proves.

    Closing an episode never closes the journey. A call ending is not a need ending: the
    customer who said "để chị hỏi chồng" has an open need and a finished call, and that is
    precisely the pair the journey exists to hold across sessions.

    An outcome with no mapping leaves the status alone. ``khac`` and ``chuyen_may`` say
    nothing about the need -- one is a catch-all and the other is about who is serving it.
    """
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


#: What the next call has to pick up, for the outcomes that leave something open.
_PENDING_ACTION = {
    "hen_goi_lai": "Khách đang cân nhắc; tiếp nối từ lần tư vấn trước.",
    "chot_don": "Đơn chưa được xác nhận bằng công cụ; đối soát trước khi khẳng định.",
}
