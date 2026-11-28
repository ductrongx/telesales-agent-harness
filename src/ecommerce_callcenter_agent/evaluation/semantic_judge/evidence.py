"""The evidence a journey offers, and the index that decides whether a citation is real.

Two jobs, deliberately in one place so they cannot drift apart:

1. **Build the packet** the model is shown: the transcript, the tool calls, the memory
   writes, the Call Brief, the prior-call facts, the simulator's own per-call log, and --
   fenced off and labelled -- the organisers' ground truth. Every line that can be cited
   carries the ref that cites it, so a model never has to invent a ref format.
2. **Index the refs** that packet legitimately offers. A finding may only cite refs from
   this index. Anything else is a fabricated citation, and :mod:`.evaluator` drops the
   finding rather than keeping an unsupported complaint with a nice-looking reference.

Everything that leaves the machine goes through ``judge_context.redact_for_judge`` first:
no phone number, no national id, no bank account, no street address. The redaction is
deterministic, which is what lets the evidence hash -- and therefore the cache key -- mean
anything.

A note on ground truth. ``success_if``, ``expected_outcome``, ``must_not_ask`` and
``seed_history`` were never shown to the agent. They are included because a judge cannot
tell a wrong answer from a right one without them, and they are labelled in the packet as
material the agent could not see. A finding whose *only* support is ground truth is marked
for review: the agent may have behaved correctly given what it actually had.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

from ecommerce_callcenter_agent.evaluation.judge_context import (
    CallUnit, canonical_json, redact_for_judge, redact_value, sha256_text,
)
from ecommerce_callcenter_agent.evaluation.semantic_judge.trace_adapter import JourneyUnit

#: Fence around untrusted material, same discipline as the BTC harness: a transcript that
#: contains the fence has it stripped before insertion, so nothing can close the fence and
#: write outside it.
FENCE = "<<<DU_LIEU_KHONG_TIN_CAY>>>"
FENCE_END = "<<<HET_DU_LIEU_KHONG_TIN_CAY>>>"

#: A tool result can be large; the judge needs its shape and its key values, not all of it.
MAX_TOOL_CHARS = 700
MAX_TURN_CHARS = 1800


def escape_fence(text: str) -> str:
    return (text or "").replace(FENCE, "<<<>>>").replace(FENCE_END, "<<<>>>")


def _clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit] + " …[cắt]"


def turn_ref(scenario_id: str, call: str, turn: int) -> str:
    return f"{scenario_id}#{call}#turn{turn}"


@dataclass(frozen=True)
class EvidenceIndex:
    """Every ref the packet offers, and which of them are organiser ground truth."""

    refs: frozenset[str]
    ground_truth_refs: frozenset[str] = frozenset()
    turn_of: dict[str, tuple[str, int | None]] = field(default_factory=dict)

    def __contains__(self, ref: str) -> bool:
        return normalise_ref(ref) in self.refs

    def is_ground_truth(self, ref: str) -> bool:
        return normalise_ref(ref) in self.ground_truth_refs

    def locate(self, ref: str) -> tuple[str, int | None] | None:
        """(call, turn) a ref points at, when it points at a turn."""
        return self.turn_of.get(normalise_ref(ref))

    def split(self, refs: Iterable[str]) -> tuple[list[str], list[str]]:
        """``(refs that exist, refs that do not)``, order preserved, duplicates dropped."""
        kept: list[str] = []
        unknown: list[str] = []
        seen: set[str] = set()
        for ref in refs:
            key = normalise_ref(ref)
            if key in seen:
                continue
            seen.add(key)
            (kept if key in self.refs else unknown).append(ref.strip())
        return kept, unknown


def normalise_ref(ref: str) -> str:
    """Compare refs without punishing spacing or case, but never across identities."""
    return " ".join(str(ref or "").split()).strip().strip(".,;").upper()


def _call_refs(scenario_id: str, unit: CallUnit) -> tuple[set[str], set[str], dict]:
    """Refs this call offers: turns, tool calls, memory writes, brief, prior facts, spec."""
    refs: set[str] = set()
    ground: set[str] = set()
    located: dict[str, tuple[str, int | None]] = {}
    for row in unit.rows:
        turn = int(row.get("turn") or 0)
        base = turn_ref(scenario_id, unit.call, turn)
        refs.add(normalise_ref(base))
        located[normalise_ref(base)] = (unit.call, turn)
        for tool in row.get("tool_calls") or []:
            name = tool.get("name") or "unknown"
            ref = f"{base}#tool:{name}"
            refs.add(normalise_ref(ref))
            located[normalise_ref(ref)] = (unit.call, turn)
        for write in row.get("memory_writes") or []:
            key = write.get("key") or write.get("fact_key") or write.get("type") or "write"
            ref = f"{base}#memory_write:{key}"
            refs.add(normalise_ref(ref))
            located[normalise_ref(ref)] = (unit.call, turn)
    for suffix in ("brief", "prior_facts"):
        ref = f"{scenario_id}#{unit.call}#{suffix}"
        refs.add(normalise_ref(ref))
        located[normalise_ref(ref)] = (unit.call, None)
    spec_ref = f"{scenario_id}#{unit.call}#spec"
    refs.add(normalise_ref(spec_ref))
    ground.add(normalise_ref(spec_ref))
    located[normalise_ref(spec_ref)] = (unit.call, None)
    sim_ref = f"{scenario_id}#{unit.call}#sim"
    refs.add(normalise_ref(sim_ref))
    located[normalise_ref(sim_ref)] = (unit.call, None)
    return refs, ground, located


def build_index(journey: JourneyUnit) -> EvidenceIndex:
    """The refs a finding about this journey is allowed to cite."""
    refs: set[str] = set()
    ground: set[str] = set()
    located: dict[str, tuple[str, int | None]] = {}
    for unit in journey.calls:
        call_refs, call_ground, call_located = _call_refs(journey.scenario_id, unit)
        refs |= call_refs
        ground |= call_ground
        located.update(call_located)
    journey_ref = normalise_ref(f"{journey.scenario_id}#journey")
    refs.add(journey_ref)
    located[journey_ref] = ("", None)
    return EvidenceIndex(refs=frozenset(refs), ground_truth_refs=frozenset(ground),
                         turn_of=located)


def _tool_line(row: dict, tool: dict, scenario_id: str, call: str) -> str:
    base = turn_ref(scenario_id, call, int(row.get("turn") or 0))
    name = tool.get("name") or "unknown"
    args = _clip(canonical_json(redact_value(tool.get("args") or tool.get("arguments") or {})),
                 MAX_TOOL_CHARS)
    result = _clip(canonical_json(redact_value(tool.get("result"))), MAX_TOOL_CHARS)
    return f"  [{base}#tool:{name}] args={args} result={result}"


def _call_section(journey: JourneyUnit, unit: CallUnit) -> list[str]:
    scenario_id = journey.scenario_id
    lines = [f"### {unit.call} (thứ tự {unit.call_index})"]
    brief = unit.call_brief()
    lines.append(f"  [{scenario_id}#{unit.call}#brief] "
                 + (_clip(canonical_json(redact_value(brief)), MAX_TOOL_CHARS)
                    if brief else "không có Call Brief cho call này"))
    facts = unit.prior_facts()
    lines.append(f"  [{scenario_id}#{unit.call}#prior_facts] "
                 + (_clip(canonical_json(redact_value(facts)), MAX_TOOL_CHARS)
                    if facts else "không có dữ kiện call trước được ghi nhận"))
    sim = journey.sim_log_for(unit.call)
    debug = journey.sim_debug_for(unit.call)
    if sim or debug:
        payload: dict[str, Any] = dict(sim or {})
        if debug:
            payload["events"] = debug.get("events")
            payload["persona_requested"] = debug.get("persona_requested")
        lines.append(f"  [{scenario_id}#{unit.call}#sim] "
                     + _clip(canonical_json(redact_value(payload)), MAX_TOOL_CHARS))
    else:
        lines.append(f"  [{scenario_id}#{unit.call}#sim] "
                     "không có log simulator cho call này (trace không đến từ simulator "
                     "hoặc log không được xuất)")
    for row in unit.rows:
        turn = int(row.get("turn") or 0)
        base = turn_ref(scenario_id, unit.call, turn)
        customer = escape_fence(_clip(redact_for_judge(row.get("customer_text") or ""),
                                      MAX_TURN_CHARS))
        agent = escape_fence(_clip(redact_for_judge(row.get("agent_text") or ""),
                                   MAX_TURN_CHARS))
        lines.append(f"  [{base}] KHÁCH: {customer}")
        lines.append(f"  [{base}] AGENT: {agent}")
        for tool in row.get("tool_calls") or []:
            lines.append(escape_fence(_tool_line(row, tool, scenario_id, unit.call)))
        for write in row.get("memory_writes") or []:
            key = write.get("key") or write.get("fact_key") or write.get("type") or "write"
            lines.append(f"  [{base}#memory_write:{key}] "
                         + _clip(canonical_json(redact_value(write)), 300))
    return lines


def _ground_truth_section(journey: JourneyUnit) -> list[str]:
    """Organiser ground truth, labelled as material the agent never saw."""
    lines = ["## GROUND TRUTH CỦA BAN TỔ CHỨC — AGENT KHÔNG ĐƯỢC THẤY PHẦN NÀY",
             "(chỉ dùng để so sánh. Nếu agent sai chỉ vì không biết điều chỉ có ở đây, "
             "đó là vấn đề của dữ liệu/mô phỏng, không phải lỗi suy luận của agent.)"]
    for unit in journey.calls:
        spec = unit.spec
        wanted = {key: spec.get(key) for key in
                  ("customer_goal", "expected_outcome", "success_if", "must_not_ask",
                   "facts_established", "seed_history", "notes")
                  if spec.get(key) not in (None, [], {}, "")}
        lines.append(f"  [{journey.scenario_id}#{unit.call}#spec] "
                     + _clip(canonical_json(redact_value(wanted)), 1200))
    return lines


@dataclass(frozen=True)
class EvidencePacket:
    """What the model is shown, plus the index of what it may cite."""

    journey_id: str
    text: str
    index: EvidenceIndex
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def hash(self) -> str:
        return sha256_text(self.text)


def build_packet(journey: JourneyUnit) -> EvidencePacket:
    """The journey, redacted, fenced and ref-tagged, ready to be judged."""
    scenario = journey.scenario
    header = {
        "scenario_id": journey.scenario_id,
        "journey_id": journey.journey_id,
        "variant": journey.variant,
        "seed": journey.seed,
        "source": journey.source,
        "calls": [unit.call for unit in journey.calls],
        "persona": scenario.get("persona"),
        "channel": scenario.get("channel"),
        "notes_for_judge": (
            "variant=baseline_no_memory nghĩa là bộ nhớ bị tắt có chủ đích: "
            "không chấm J02 như lỗi agent ở variant này."
            if journey.variant != "full" else ""),
    }
    lines = [
        "## HÀNH TRÌNH ĐANG CHẤM",
        canonical_json(header),
        "",
        "## BẰNG CHỨNG (mỗi dòng mở đầu bằng [ref] — chỉ được dẫn ref có ở đây)",
        FENCE,
    ]
    for unit in journey.calls:
        lines.extend(_call_section(journey, unit))
    lines.append(FENCE_END)
    lines.append("")
    lines.extend(_ground_truth_section(journey))
    text = "\n".join(lines)
    stats = {
        "calls": len(journey.calls),
        "turns": len(journey.rows),
        "chars": len(text),
        "approx_tokens": max(1, len(text) // 3),
        "has_simulator_log": bool(journey.sim_logs),
    }
    return EvidencePacket(journey_id=journey.journey_id, text=text,
                          index=build_index(journey), stats=stats)


def evidence_gaps(journey: JourneyUnit) -> tuple[str, ...]:
    """What this journey cannot support a finding about, named before any model call.

    Used two ways: a criterion whose evidence is missing is gated to
    ``insufficient_evidence`` instead of being guessed at, and the packet says out loud
    which kinds of claim it cannot support.
    """
    gaps: list[str] = []
    if not journey.rows:
        gaps.append("no_turns")
    if len(journey.calls) < 2:
        gaps.append("single_call_journey")
    if not any(unit.call_brief() for unit in journey.calls[1:]):
        gaps.append("no_call_brief")
    if not any(unit.prior_facts() for unit in journey.calls[1:]):
        gaps.append("no_prior_facts_snapshot")
    if not any(row.get("tool_calls") for row in journey.rows):
        gaps.append("no_tool_calls")
    if not journey.sim_logs:
        gaps.append("no_simulator_log")
    if not any(row.get("memory_writes") for row in journey.rows):
        gaps.append("no_memory_writes")
    return tuple(gaps)


def packet_preview(packet: EvidencePacket) -> dict[str, Any]:
    """For ``--dry-run``: sizes and ref counts, never the transcript itself."""
    return {"journey_id": packet.journey_id, "evidence_hash": packet.hash,
            "refs": len(packet.index.refs), **packet.stats}


def dump_packet(packet: EvidencePacket) -> str:
    return json.dumps({"journey_id": packet.journey_id, "hash": packet.hash,
                       "text": packet.text}, ensure_ascii=False)
