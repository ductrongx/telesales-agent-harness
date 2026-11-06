"""Building ``trace_log`` rows from a turn that actually ran.

What this module fills, and from what:

| field                  | source                                      |
|------------------------|---------------------------------------------|
| ``tool_calls``         | the executed calls on ``AgentResponse``     |
| ``facts_used``         | recalled facts whose value surfaced         |
| ``memory_writes``      | committed write receipts                    |
| ``latency``            | measured around the turn                    |
| ``call_brief_latency_ms`` | measured around the brief                |
| ``customer_input_mode``| the scenario's declared mode                |

What it leaves empty, and why that is a report rather than a bug: ``questions`` and ``claims``
are not produced. Both need a per-turn classification of the agent's own Vietnamese — which
slot a question is about and whether it is open or confirming; which sentences are verifiable
claims — and the agent does not emit that today.

Guessing them with patterns would be worse than leaving them out, because the error is not
symmetric. ``repeat_question_rate`` counts redundant questions against total questions, so a
matcher that misses questions reports a *better* RQR than the run earned. A metric that
flatters itself when the detector is weak is not a measurement. So these stay empty and
:func:`unmeasured_metrics` names what cannot be computed, for the report to carry.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ecommerce_callcenter_agent.evaluation.mentions import mentioned_anywhere, tool_surfaces
from ecommerce_callcenter_agent.memory.projections import memory_writes_from
from ecommerce_callcenter_agent.memory.recall import RecalledFact

#: Metrics this adapter cannot compute, with the reason, so a report says so out loud instead
#: of printing a number nobody can defend.
UNMEASURED: dict[str, str] = {
    "repeat_question_rate": (
        "needs questions[] — per-turn slot and open/confirm classification of the agent's "
        "own text, which the agent does not emit; a weak detector would flatter this metric"),
    "hallucination_rate": (
        "needs claims[] — which sentences are verifiable claims about price, promo, stock, "
        "delivery, warranty or policy, which the agent does not emit"),
}


def unmeasured_metrics() -> dict[str, str]:
    return dict(UNMEASURED)


@dataclass
class TraceRow:
    """One graded turn. Field names and types follow ``trace_log.schema.json`` exactly."""

    run_id: str
    config: str
    scenario_id: str
    call: str
    turn: int
    customer_text: str
    agent_text: str
    tool_calls: list[dict] = field(default_factory=list)
    facts_used: list[str] = field(default_factory=list)
    memory_writes: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)
    ttft_ms: int = 0
    total_ms: int = 0
    ttfa_ms: int | None = None
    call_brief_latency_ms: int | None = None
    customer_input_mode: str | None = None

    def to_json(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "run_id": self.run_id,
            "config": self.config,
            "scenario_id": self.scenario_id,
            "call": self.call,
            "turn": self.turn,
            "customer_text": self.customer_text,
            "agent_text": self.agent_text,
            "questions": self.questions,
            "facts_used": self.facts_used,
            "claims": self.claims,
            "tool_calls": self.tool_calls,
            "memory_writes": self.memory_writes,
            "latency": {"ttft_ms": self.ttft_ms, "total_ms": self.total_ms,
                        "ttfa_ms": self.ttfa_ms},
        }
        if self.call_brief_latency_ms is not None:
            row["call_brief_latency_ms"] = self.call_brief_latency_ms
        if self.customer_input_mode is not None:
            row["customer_input_mode"] = self.customer_input_mode
        return row


def facts_used_for(recalled: Iterable[RecalledFact], *, agent_text: str,
                   tool_calls: Iterable[dict]) -> list[str]:
    """Which recalled slots actually surfaced in this turn.

    The schema's own definition: used in the dialogue or in a tool argument. Only usable facts
    are considered — a stale value the agent repeated verbatim would be a defect to report, not
    carry-over to credit, and a disputed one surfacing means the agent contradicted the
    customer.
    """
    surfaces = [agent_text, *tool_surfaces(tool_calls)]
    used: list[str] = []
    for fact in recalled:
        if not fact.is_usable:
            continue
        if fact.btc_export_key in used:
            continue
        if mentioned_anywhere(fact.value, surfaces):
            used.append(fact.btc_export_key)
    return used


def memory_writes_for(store, receipts) -> list[dict]:
    """Committed writes, projected. Separated so a caller can omit it for the baseline."""
    return memory_writes_from(store, receipts)


class TraceWriter:
    """Appends rows as JSON Lines, which is what the reference script reads.

    One row per line and flushed per row: a run that dies halfway leaves a readable prefix
    rather than a truncated JSON document, and a long run can be watched while it goes.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("w", encoding="utf-8")
        self.rows = 0

    def write(self, row: TraceRow) -> None:
        self._handle.write(json.dumps(row.to_json(), ensure_ascii=False) + "\n")
        self._handle.flush()
        self.rows += 1

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> TraceWriter:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
