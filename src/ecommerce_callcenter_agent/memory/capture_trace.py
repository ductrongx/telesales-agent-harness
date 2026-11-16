"""A stage-by-stage record of why a turn did, or did not, write a memory.

Capture has five places where a perception entity can stop, and four of them are
silent by design: an entity whose ``source_turn_id`` does not match the turn is
skipped, an entity with no key spec is skipped, an event that de-duplicates is not
appended, and a quote that fails to build is dropped with a reason nobody stores.
None of them is a bug on its own. Together they mean a missing memory leaves no
trace at all, and the only evidence left is an absence -- which reads identically
whether perception never saw the value or the write engine refused it.

That ambiguity cost a whole evaluation. A three-call supersede scenario recorded one
revision instead of three, and the SQL left behind could not distinguish "the
customer never said it" from "we heard it and dropped it".

So this records the chain rather than the outcome: what perception produced, what
the working slots held, which candidates were assembled, and what each one was
decided to be. Off unless ``SUDO_CAPTURE_TRACE`` names a file, because it is
diagnostic weight on the reply path and no run should pay for it unasked.

Values are passed through the project's own masking before they are written. A
trace is a file that outlives the run and gets attached to reports, so it must not
become the one place raw customer identifiers are kept.
"""
from __future__ import annotations

import json
import os
from typing import Any

from ecommerce_callcenter_agent.guardrails.pii import safe_text

#: Resolved per call rather than at import, so a runner that sets the variable
#: between scenarios is honoured and tests can turn it on without reloading.
_ENV = "SUDO_CAPTURE_TRACE"


def enabled() -> bool:
    return bool(os.environ.get(_ENV, "").strip())


def _safe(value: Any) -> Any:
    """A value fit to write to a file that leaves the run."""
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in list(value.items())[:20]}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value[:20]]
    return safe_text(str(value))


#: Which run, arm and scenario the rows being written belong to. Set by the runner,
#: because the places that record -- capture, the order guard -- have no idea which
#: evaluation arm they are serving, and a trace that cannot tell `full` from
#: `baseline_no_memory` cannot say whether a change helped tool use or merely produced
#: more refused calls.
_context: dict[str, Any] = {}


def set_context(**fields: Any) -> None:
    """Label every subsequent row. Passing None for a field clears it."""
    for key, value in fields.items():
        if value is None:
            _context.pop(key, None)
        else:
            _context[key] = value


def record(stage: str, **fields: Any) -> None:
    """Append one stage of one turn. Never raises: a trace must not fail a turn."""
    path = os.environ.get(_ENV, "").strip()
    if not path:
        return
    try:
        # Explicit fields win: the caller knows its own turn better than the context.
        row = {"stage": stage, **{k: _safe(v) for k, v in _context.items()},
               **{k: _safe(v) for k, v in fields.items()}}
        line = json.dumps(row, ensure_ascii=False)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001 - diagnostics are never load-bearing
        return


def _effective_polarity(item: dict) -> str:
    """What capture will actually treat this value as."""
    try:
        from ecommerce_callcenter_agent.memory.extraction import entity_polarity

        class _View:
            polarity = item.get("polarity")
            source_text = item.get("source_text")

        return entity_polarity(_View())
    except Exception:  # noqa: BLE001 - a trace must never fail a turn
        return "unknown"


def trace_perception(state: dict) -> None:
    """What perception offered, and whether it is stamped for this turn.

    ``matches_turn`` is the field to read first: an entity carrying an earlier
    turn's id is dropped by every consumer downstream without comment, which is
    the failure mode this file was written for.
    """
    if not enabled():
        return
    turn_id = state.get("turn_id")
    entities = (state.get("perception") or {}).get("entities", [])
    record("perception", turn_id=turn_id, session_id=state.get("session_id"),
           entity_count=len(entities),
           entities=[{"name": item.get("name"), "value": item.get("value"),
                      "source_turn_id": item.get("source_turn_id"),
                      "matches_turn": item.get("source_turn_id") == turn_id,
                      # Both: what perception said, and what capture concluded. They
                      # differ whenever the field is absent and the evidence text is
                      # read instead, and a rejected value that still became a choice
                      # is the difference between these two columns.
                      "polarity": item.get("polarity"),
                      "effective_polarity": _effective_polarity(item)}
                     for item in entities])


def trace_working(state: dict) -> None:
    """The slots a candidate can be promoted from, with their confirmation state."""
    if not enabled():
        return
    record("working", turn_id=state.get("turn_id"),
           working={ref: {"value": slot.get("value"), "status": slot.get("status"),
                          "source_turn_id": slot.get("source_turn_id")}
                    for ref, slot in (state.get("working_slots") or {}).items()},
           confirmed=sorted((state.get("confirmed_slots") or {})))


def trace_candidates(state: dict, candidates) -> None:
    """Every candidate with the index its ``operation_id`` will carry.

    The index is recorded because it is the join between this trace and
    ``operation_ledger``: a gap in the ledger's indices is how a silently dropped
    candidate shows up in the SQL, and without the index the two cannot be lined up.
    """
    if not enabled():
        return
    record("candidates", turn_id=state.get("turn_id"), count=len(candidates),
           candidates=[{"index": index, "candidate_id": item.candidate_id,
                        "target": item.target, "canonical_key": item.canonical_key,
                        "value": item.value}
                       for index, item in enumerate(candidates)])


def trace_outcomes(state: dict, result) -> None:
    """What the engine decided, including the outcomes that persist nothing."""
    if not enabled():
        return
    rows = []
    for outcome in result.outcomes:
        receipt = outcome.receipt
        rows.append({"candidate_id": outcome.candidate_id,
                     "decision": str(outcome.admission.decision),
                     "reason_code": outcome.reason_code,
                     "committed": bool(outcome.committed),
                     "op": str(getattr(receipt, "op", None)) if receipt else None,
                     "revision": getattr(receipt, "revision", None) if receipt else None})
    record("outcomes", turn_id=state.get("turn_id"), outcomes=rows,
           events=[{"appended": bool(event.appended),
                    "reason": getattr(event, "reason_code", None)}
                   for event in result.events],
           queued=list(result.queued_semantic))
