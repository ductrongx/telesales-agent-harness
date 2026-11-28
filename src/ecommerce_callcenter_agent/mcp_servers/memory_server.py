"""Memory MCP server: publish long-term memory over stdio, for callers outside the harness.

**Every tool here is trusted-only.** Each one takes a ``customer_ref`` and acts on that
person's memory, so a model that could call them could read or write someone else's. They are
published with ``visibility: "trusted"`` and the MCP client refuses a trusted tool without a
``TrustedContext`` the host supplies; nothing in this module appears in a model's tool list.

**This server does not authenticate its caller — CD-01B.** It believes the ``customer_ref`` it
is given. That is the M1 decision recorded in ``docs/MEMORY.md`` §7, and it is why
the harness keeps admission (L3) on its own side of this boundary: L3 needs session trust —
the PII vault and the resolved identity — which exists only inside the harness process and
deliberately never crosses an MCP call. Anyone standing this server up somewhere a hostile
caller can reach must put authorization in front of it.

**What is on which side.** L3 (admission: verify the subject, filter forbidden data, mint the
write key) stays in the harness. L4 (reconcile against the stored row) and L5 (persist) are
here, together, because they cannot be separated: L4 has to read the current revision and
decide atomically with the write, so a server exposing only L5 would force the reconciliation
into a different transaction from the write it depends on.

**Two guards are repeated here on purpose.** The value is checked again for raw identifiers
and for mask tokens, and the key is checked again against the registry. A caller reaching this
server has not necessarily passed through the harness's L3 — that is what "does not
authenticate its caller" means — and a mask token stored here would be meaningless outside the
vault that minted it.

stdout belongs to the JSON-RPC transport. Nothing here prints; logging goes to stderr.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field, ValidationError

from ecommerce_callcenter_agent.memory.admission import AdmissionGuard, SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.episode import EpisodeService
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, EventKind, MemoryCandidate, WriteReceipt,
)
from ecommerce_callcenter_agent.memory.profile import ProfileService
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

LOGGER = logging.getLogger(__name__)

SERVER_NAME = "memory"

#: Where the SQLite file lives. A separate process cannot inherit the harness's store, so the
#: path is configuration. No default inside the repository tree: a server that silently
#: created its own empty database somewhere would look like a customer with no history.
DB_PATH_ENV = "MEMORY_DB_PATH"

#: Published name -> business name for the trace, matching the commerce server's convention.
BUSINESS: dict[str, str] = {
    "memory_read_profile": "memory.read_profile",
    "memory_read_brief": "memory.read_brief",
    "memory_write_fact": "memory.write_fact",
    "memory_open_episode": "memory.open_episode",
    "memory_append_event": "memory.append_event",
    "memory_close_episode": "memory.close_episode",
    "memory_receipt": "memory.receipt",
    "memory_erase": "memory.erase",
}

#: All of them. Listed rather than derived, so adding a tool forces a decision about it.
TRUSTED: frozenset[str] = frozenset(BUSINESS)

mcp = FastMCP(SERVER_NAME)

_STORE: SqliteMemoryStore | None = None


def configure_logging() -> None:
    """Send every log record to stderr, so stdout carries only protocol frames."""
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.environ.get("MEMORY_MCP_LOG_LEVEL", "INFO").upper())


def store() -> SqliteMemoryStore:
    """The one store this process owns, opened on first use and migrated.

    One connection per process, because SQLite allows a single writer and this server is that
    writer. Opened lazily so importing the module for a test does not create a file.

    This is also why every tool below is ``async``. FastMCP runs a synchronous tool on a
    worker thread, and a ``sqlite3`` connection may only be used from the thread that opened
    it — so synchronous tools would fail on the first call with "SQLite objects created in a
    thread can only be used in that same thread". Coroutines run on the event loop's own
    thread, so the connection is always used where it was created.

    The blocking reads and writes therefore happen on the loop thread. That is the right
    trade here rather than a compromise: the operations are local SQLite calls measured in
    milliseconds, and this server is the single writer, so serialising them is the behaviour
    the storage engine requires anyway.
    """
    global _STORE
    if _STORE is None:
        path = os.environ.get(DB_PATH_ENV)
        if not path:
            raise ToolError(
                f"configuration_error: set {DB_PATH_ENV} to the memory database path; "
                "this server will not invent one, because an empty database looks exactly "
                "like a customer with no history")
        from ecommerce_callcenter_agent.catalog.provider import active_catalog, catalog_db_path

        _STORE = SqliteMemoryStore(catalog_db_path(Path(path), active_catalog()))
        _STORE.migrate()
    return _STORE


def set_store(instance: SqliteMemoryStore | None) -> None:
    """Install a store directly, for tests that drive this module in process."""
    global _STORE
    _STORE = instance


# --------------------------------------------------------------------------- helpers

def business_date(value: str) -> date:
    """Parse the caller's business date strictly.

    Strict because every validity question is asked against it: a date read loosely would
    silently shift which facts count as fresh.
    """
    try:
        return BusinessClock.from_iso(value).call_date
    except ValueError as error:
        raise ToolError(f"invalid_argument: call_date must be YYYY-MM-DD ({error})") from error


def non_blank(value: str, name: str) -> str:
    if not value or not value.strip():
        raise ToolError(f"invalid_argument: {name} must not be blank")
    return value


def subject_for(customer_ref: str, confirmed_slots: list[str] | None) -> SessionSubject:
    """Build the subject from what the caller claims.

    The claim is taken at face value, which is the documented M1 position. It is isolated in
    this one function so that adding verification later has a single place to go.
    """
    return SessionSubject(
        status="resolved", customer_ref=non_blank(customer_ref, "customer_ref"),
        confirmed_slots=frozenset(confirmed_slots or ()))


def receipt_json(receipt: WriteReceipt | None) -> dict[str, Any]:
    if receipt is None:
        return {"commit_status": "no_op", "reason_code": "nothing_to_write"}
    return receipt.model_dump(mode="json")


def _source(session_ref: str, turn_ref: str | None, call_date: date,
            btc_call_ref: str | None) -> TurnSource:
    return TurnSource(
        business_session_ref=non_blank(session_ref, "session_ref"),
        source_turn_ref=turn_ref or session_ref, call_date=call_date,
        btc_call_ref=btc_call_ref)


# --------------------------------------------------------------------------- reads

@mcp.tool(
    name="memory_read_profile",
    description=(
        "TRUSTED PATH ONLY. Return every stored fact for one customer, each labelled 'usable', "
        "'stale' or 'disputed' against the given call_date. Stale rows ARE returned on purpose: "
        "a value past its validity window is still something the customer said, so the agent "
        "must confirm it rather than ask openly. A disputed row is one the customer denied; its "
        "value is present but must not be acted on. The result is personal data."
    ),
    meta={"visibility": "trusted", "business_name": "memory.read_profile"},
    tags={"trusted", "memory"},
)
async def memory_read_profile(
    customer_ref: Annotated[str, Field(description="Verified customer id")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
) -> dict[str, Any]:
    engine = RecallEngine(store(), BusinessClock(business_date(call_date)))
    view = engine.profile_view(non_blank(customer_ref, "customer_ref"))
    return {
        "customer_ref": customer_ref,
        "facts": [{
            "canonical_key": fact.canonical_key,
            "btc_export_key": fact.btc_export_key,
            "value": fact.value,
            "status": fact.status,
            "confirmation": str(fact.confirmation_status),
            "valid_until": fact.valid_until.isoformat() if fact.valid_until else None,
            "source_ref": fact.source_ref,
        } for fact in view.facts],
        "must_not_ask": list(view.must_not_ask),
        "stale_warnings": list(view.stale_warnings),
        "open_questions": list(view.open_questions),
    }


@mcp.tool(
    name="memory_read_brief",
    description=(
        "TRUSTED PATH ONLY. Build the call brief for a returning customer: previous sessions, "
        "last session summary and outcome, products advised with the price the customer was "
        "told, open blockers, and the slots that must not be asked about openly. "
        "customer_phone is supplied by the caller and is never read from memory, which stores "
        "no phone number. Promo validity and inventory are refreshed for call_date at brief "
        "build time and included in latency_ms. The result is personal data."
    ),
    meta={"visibility": "trusted", "business_name": "memory.read_brief"},
    tags={"trusted", "memory"},
)
async def memory_read_brief(
    customer_ref: Annotated[str, Field(description="Verified customer id")],
    customer_phone: Annotated[str, Field(description="Phone from the trusted region")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
    customer_name: Annotated[str | None, Field(description="Name, if known")] = None,
) -> dict[str, Any]:
    engine = RecallEngine(store(), BusinessClock(business_date(call_date)))
    return engine.call_brief(
        customer_ref=non_blank(customer_ref, "customer_ref"),
        customer_phone=non_blank(customer_phone, "customer_phone"),
        customer_name=customer_name)


@mcp.tool(
    name="memory_receipt",
    description=(
        "TRUSTED PATH ONLY. Look up what a past write actually did, by its operation_id. For "
        "the case where the caller never saw the answer: a client timeout proves nothing about "
        "whether the transaction committed, so ask rather than retrying blind. Returns null if "
        "the operation was never recorded."
    ),
    meta={"visibility": "trusted", "business_name": "memory.receipt"},
    tags={"trusted", "memory"},
)
async def memory_receipt(
    operation_id: Annotated[str, Field(description="The id the write was sent with")],
) -> dict[str, Any] | None:
    receipt = store().receipt_for(non_blank(operation_id, "operation_id"))
    return receipt.model_dump(mode="json") if receipt else None


# --------------------------------------------------------------------------- writes

@mcp.tool(
    name="memory_write_fact",
    description=(
        "TRUSTED PATH ONLY. Reconcile one profile fact against what is stored and persist the "
        "decision in a single transaction. Returns a receipt naming the op actually chosen: "
        "'create' when nothing was stored, 'promote' when the same value arrives at a higher "
        "confirmation, 'supersede' when the value differs, 'no_op' when the store already says "
        "this, or 'defer' when the new value contradicts one the customer confirmed and is "
        "still valid. Replaying the same turn is safe and writes nothing twice."
    ),
    meta={"visibility": "trusted", "business_name": "memory.write_fact"},
    tags={"trusted", "memory"},
)
async def memory_write_fact(
    customer_ref: Annotated[str, Field(description="Verified customer id")],
    canonical_key: Annotated[str, Field(description="Registry key, e.g. trait.room_area_m2")],
    value: Annotated[Any, Field(description="The value, in its own JSON type")],
    session_ref: Annotated[str, Field(description="Business session reference")],
    operation_id: Annotated[str, Field(description="Caller-chosen id, for receipt lookup")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
    turn_ref: Annotated[str | None, Field(description="Turn reference")] = None,
    source_text: Annotated[str | None, Field(description="Masked excerpt, may be dropped")] = None,
    confirmed: Annotated[bool, Field(description="Whether the customer confirmed it")] = False,
    btc_call_ref: Annotated[str | None, Field(description="Trace locator, e.g. call_1")] = None,
) -> dict[str, Any]:
    day = business_date(call_date)
    source = _source(session_ref, turn_ref, day, btc_call_ref)
    guard = AdmissionGuard(store(), BusinessClock(day))
    try:
        candidate = MemoryCandidate(
            candidate_id=f"{session_ref}|{turn_ref or session_ref}|{canonical_key}",
            target="profile_fact", canonical_key=non_blank(canonical_key, "canonical_key"),
            value=value, proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(source_text), times=source.times(),
            actor_kind="customer")
    except ValidationError as error:
        raise ToolError(f"invalid_argument: {error.errors()[0]['msg']}") from error

    # Repeated on purpose: a caller here has not necessarily passed the harness's L3, which is
    # what "does not authenticate its caller" means. Admission re-checks the registry, the
    # value type, the allowed source kinds, raw identifiers and mask tokens.
    admitted = guard.admit(candidate, subject_for(
        customer_ref, [canonical_key] if confirmed else None))
    if str(admitted.decision) != "accept":
        return {"commit_status": "rejected", "op": str(admitted.decision),
                "reason_code": admitted.reason_code}

    service = ProfileService(store(), BusinessClock(day))
    decision = service.decide(
        customer_ref=admitted.customer_ref, canonical_key=canonical_key, value=value,
        confirmation_status=admitted.confirmation_status, provenance=candidate.provenance,
        times=candidate.times, operation_id=non_blank(operation_id, "operation_id"),
        evidence=(source.evidence(text=source_text),), btc_call_ref=btc_call_ref)
    receipt = service.apply(decision)
    answer = receipt_json(receipt)
    answer["op"] = str(decision.op)
    if receipt is None:
        answer["reason_code"] = decision.reason_code
    return answer


@mcp.tool(
    name="memory_open_episode",
    description=(
        "TRUSTED PATH ONLY. Open the episode for a session, or return the one already open. "
        "One session is one episode. Requires a verified customer: an episode is where turn "
        "content accumulates, so opening one for an unidentified caller would attach the "
        "conversation to a guess."
    ),
    meta={"visibility": "trusted", "business_name": "memory.open_episode"},
    tags={"trusted", "memory"},
)
async def memory_open_episode(
    customer_ref: Annotated[str, Field(description="Verified customer id")],
    session_ref: Annotated[str, Field(description="Business session reference")],
    channel: Annotated[str, Field(description="hotline|chat_fanpage|zalo_oa|web_chat|other")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
    btc_call_ref: Annotated[str | None, Field(description="Trace locator")] = None,
) -> dict[str, Any]:
    service = EpisodeService(store(), BusinessClock(business_date(call_date)))
    try:
        episode, receipt = service.open(
            episode_id=f"ep-{non_blank(session_ref, 'session_ref')}",
            customer_ref=non_blank(customer_ref, "customer_ref"),
            business_session_ref=session_ref, channel=channel,
            operation_id=f"open|{session_ref}", btc_call_ref=btc_call_ref)
    except Exception as error:  # noqa: BLE001 - reported as a tool error, never raised raw
        raise ToolError(f"invalid_argument: {error}") from error
    return {"episode_id": episode.episode_id, "status": str(episode.status),
            "receipt": receipt_json(receipt)}


@mcp.tool(
    name="memory_append_event",
    description=(
        "TRUSTED PATH ONLY. Append one event to a session's episode. Kinds: tool_confirmed, "
        "tool_unknown, commitment, follow_up, handoff, objection, preference_confirmed, "
        "preference_changed, quote_issued, fact_disputed. A timeout is 'tool_unknown', never a "
        "confirmation: the result is undecided, not failed. Re-appending the same event in the "
        "same turn writes nothing."
    ),
    meta={"visibility": "trusted", "business_name": "memory.append_event"},
    tags={"trusted", "memory"},
)
async def memory_append_event(
    session_ref: Annotated[str, Field(description="Business session reference")],
    kind: Annotated[str, Field(description="Event kind")],
    actor_kind: Annotated[str, Field(description="customer|agent|tool|system")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
    operation_id: Annotated[str, Field(description="Caller-chosen id")],
    payload: Annotated[dict[str, Any] | None, Field(description="Masked context")] = None,
    turn_ref: Annotated[str | None, Field(description="Turn reference")] = None,
    tool_call_ref: Annotated[str | None, Field(description="The tool call it came from")] = None,
    tool_outcome: Annotated[str | None, Field(description="committed|unknown|failed")] = None,
) -> dict[str, Any]:
    day = business_date(call_date)
    service = EpisodeService(store(), BusinessClock(day))
    episode = service.current_episode(non_blank(session_ref, "session_ref"))
    if episode is None:
        raise ToolError(
            "invalid_argument: no episode for this session; call memory_open_episode first")
    source = _source(session_ref, turn_ref, day, episode.btc_call_ref)
    try:
        provenance = (source.tool_result(tool_call_ref=tool_call_ref,
                                         outcome=tool_outcome)
                      if tool_call_ref else source.speech(None))
        result = service.append(
            episode=episode, kind=EventKind(kind), actor_kind=actor_kind,
            payload=payload or {}, provenance=provenance, times=source.times(),
            operation_id=non_blank(operation_id, "operation_id"))
    except Exception as error:  # noqa: BLE001 - reported as a tool error, never raised raw
        raise ToolError(f"invalid_argument: {error}") from error
    return {"appended": result.appended, "reason_code": result.reason_code,
            "seq": result.event.seq if result.event else None,
            "receipt": receipt_json(result.receipt)}


@mcp.tool(
    name="memory_close_episode",
    description=(
        "TRUSTED PATH ONLY. Close a session's episode. summary_state follows close_mode, not "
        "the presence of text: a 'timeout' close yields 'provisional', because a chat that "
        "stopped mid-sentence has no finished account of itself. summary_text must be 20..800 "
        "characters, which is the handoff brief's own bound, so a summary outside it is "
        "refused rather than stored and failing validation later."
    ),
    meta={"visibility": "trusted", "business_name": "memory.close_episode"},
    tags={"trusted", "memory"},
)
async def memory_close_episode(
    session_ref: Annotated[str, Field(description="Business session reference")],
    call_date: Annotated[str, Field(description="Business date, YYYY-MM-DD")],
    close_mode: Annotated[str, Field(description="explicit|handoff|speaker_changed|timeout")],
    summary_text: Annotated[str | None, Field(description="Masked summary, 20..800")] = None,
    outcome: Annotated[str | None, Field(
        description="hen_goi_lai|chot_don|tu_choi|chuyen_may|khac")] = None,
    unresolved_items: Annotated[list[str] | None, Field(description="Open items")] = None,
) -> dict[str, Any]:
    service = EpisodeService(store(), BusinessClock(business_date(call_date)))
    episode = service.current_episode(non_blank(session_ref, "session_ref"))
    if episode is None:
        raise ToolError("invalid_argument: no episode for this session")
    try:
        closed, receipt = service.close(
            episode=episode, close_mode=CloseMode(close_mode),
            operation_id=f"close|{session_ref}", summary_text=summary_text,
            outcome=EpisodeOutcome(outcome) if outcome else None,
            unresolved_items=tuple(unresolved_items or ()))
    except Exception as error:  # noqa: BLE001 - reported as a tool error, never raised raw
        raise ToolError(f"invalid_argument: {error}") from error
    return {"episode_id": closed.episode_id, "summary_state": str(closed.summary_state),
            "receipt": receipt_json(receipt)}


@mcp.tool(
    name="memory_erase",
    description=(
        "TRUSTED PATH ONLY. Erase one customer's memory and report what is left, per table. "
        "Covers the rows this store owns, including the evidence excerpts. The operation ledger "
        "is redacted rather than deleted, so a replayed write finds its receipt instead of "
        "resurrecting the erased fact. It does NOT and CANNOT clear the caller's PII vault, "
        "graph checkpoints in other processes, WAL frames, backups, exported traces, or the CRM "
        "seed that can re-introduce the customer; 'unreachable' lists those."
    ),
    meta={"visibility": "trusted", "business_name": "memory.erase"},
    tags={"trusted", "memory"},
)
async def memory_erase(
    customer_ref: Annotated[str, Field(description="Verified customer id")],
    reason: Annotated[str, Field(description="Why, recorded on the deletion marker")],
) -> dict[str, Any]:
    from ecommerce_callcenter_agent.agent.memory import MemoryServices, erase_customer

    db = store()
    customer = non_blank(customer_ref, "customer_ref")
    result = erase_customer({}, MemoryServices(store=db), customer_ref=customer,
                            reason=non_blank(reason, "reason"))
    return {
        "customer_ref": customer, "sessions": list(result.sessions),
        "before": result.before, "after": result.after,
        "store_is_clear": result.store_is_clear,
        # Named rather than claimed: this process cannot reach any of them, and the caller's
        # vault is on the other side of this boundary.
        "unreachable": list(result.unreachable) + [
            "the calling process's PII vault and graph checkpoints"],
    }


def main() -> None:
    configure_logging()
    LOGGER.info("serving %d trusted memory tools over stdio: %s",
                len(BUSINESS), ", ".join(sorted(BUSINESS)))
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
