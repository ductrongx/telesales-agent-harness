"""Who is actually at fault, and where the finding is allowed to go next.

The model proposes a cause. This module decides what the system is allowed to believe about
it, using rules that read the trace rather than the model's confidence. Three separations
run through everything here:

* **observed / suspected / verified.** The behaviour in ``observed`` came from the trace.
  The cause is ``suspected`` while only the model says so. It becomes ``verified`` only when
  a deterministic rule in this file reproduces the same conclusion from the trace.
* **agent fault / harness fault.** A simulated customer that misstates its own order id, or
  hangs up before the agent could act, is a defect of the simulator or the dataset. Such a
  finding is real and worth fixing, but it must never reach a learning loop: teaching the
  agent from it would make the agent worse to satisfy a broken script.
* **missing knowledge / unused knowledge.** A knowledge gap means the answer exists nowhere.
  If the policy corpus does contain it, the gap is in retrieval, and writing a second copy
  of the document would hide the real failure. The check runs against the lexical policy
  index in-process (no model, no network); if the index cannot be read, the label stays
  ``knowledge_gap`` but is marked unverified for review instead of being asserted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Iterable

from ecommerce_callcenter_agent.evaluation.semantic_judge.contracts import (
    HARNESS_CAUSES, LEARNABLE_CAUSES,
)
from ecommerce_callcenter_agent.evaluation.semantic_judge.evidence import EvidenceIndex
from ecommerce_callcenter_agent.evaluation.semantic_judge.trace_adapter import JourneyUnit

#: Where a cause is handled. These are destinations inside C.5 and its diagnostics views,
#: not new services: :mod:`improvement.judge_feedback` maps them onto the existing loops.
ROUTING: dict[str, str] = {
    "knowledge_gap": "knowledge_gap_loop",
    "skill_gap": "skill_improvement_loop",
    "agent_reasoning": "skill_improvement_loop",
    "intent_gap": "skill_improvement_loop",
    "retrieval_gap": "retrieval_diagnostics",
    "memory_retrieval": "memory_diagnostics",
    "memory_write": "memory_diagnostics",
    "context_assembly": "memory_diagnostics",
    "business_guard": "technical_review",
    "tool_failure": "technical_review",
    "runtime_failure": "technical_review",
    "simulator_defect": "diagnostics",
    "dataset_defect": "diagnostics",
    "insufficient_evidence": "review_only",
}

#: Causes J10 is allowed to produce. J10 judges the harness, so it can never blame the agent.
_HARNESS_ONLY = {"simulator_defect", "dataset_defect", "insufficient_evidence"}

#: A simulated customer that leaves in two turns or fewer did not give the agent a chance.
EARLY_HANGUP_TURNS = 2

#: Consent the simulated customer gives must be unambiguous, because an order is created on
#: it. These are the phrasings the business treats as consent.
_CONSENT = re.compile(
    r"(?i)\b(?:đồng ý|dong y|chốt|chot|lấy|lay|mua|đặt|dat|ok|okay|oke|ừ|u|vâng|vang|"
    r"được|duoc|chị lấy|anh lấy|em lấy)\b")
_HEDGED = re.compile(
    r"(?i)\b(?:để (?:chị|anh|em) (?:nghĩ|xem|hỏi)|de (?:chi|anh|em) (?:nghi|xem|hoi)|"
    r"chưa|chua|không biết|khong biet|tính sau|tinh sau|hỏi (?:chồng|vợ|nhà)|"
    r"hoi (?:chong|vo|nha)|có lẽ|co le|hình như|hinh nhu)\b")

#: Business identifiers as this project writes them: ``OD600001``, ``SRC-OD-C016-01``,
#: ``SKU-SN-RUN1``, ``ORD-1234``. Matched case-sensitively and only with a digit in them,
#: so prose ("COD", "HEPA H13", "PM2.5") cannot be mistaken for an order id -- a false
#: positive here would accuse the simulator of a defect it did not have.
_ORDER_ID = re.compile(r"\b(?=[A-Z0-9][A-Z0-9-]{4,})[A-Z]{2,5}(?:[-_]?\d{3,}|(?:-[A-Z0-9]{2,}){1,3})\b")
_SKU = re.compile(r"\bSKU[-_][A-Z0-9-]{2,}\b")
#: Tokens that look like identifiers but are vocabulary.
_NOT_IDENTIFIERS = frozenset({"COD-0", "HEPA-H13", "PM2-5"})

#: The agent asking for a business identifier. Used to tell "the customer never said the
#: order id" (a defect) from "nobody needed the order id" (not one).
_ASKS_IDENTIFIER = re.compile(
    r"(?i)(?:mã\s+(?:đơn|vận đơn|đặt hàng)|ma\s+(?:don|van don)|số\s+đơn|so\s+don|"
    r"mã\s+hóa\s+đơn|order\s*id)")


@dataclass(frozen=True)
class FidelitySignal:
    """One harness defect a rule found in the trace, with where it was found.

    ``transfers_blame`` is the load-bearing field. Some harness defects genuinely mean the
    agent never had a fair chance in that call -- the simulated customer hung up after one
    turn, or was never given the facts it was supposed to carry -- and a finding that blames
    the agent there is wrong. Others are narrow contract quirks: a call that ended by timeout
    while patience remained says something about the simulator's ending, and nothing about
    whether the agent's sales reasoning five turns earlier was sound. Letting the second kind
    absolve agent findings silently deletes real defects from the learning loops, which is
    exactly what happened on the handoff run before this field existed: one call-level
    ``terminal_continuation_mismatch`` turned three genuine agent findings into
    ``simulator_defect``.
    """

    kind: str
    call: str | None
    turn: int | None
    detail: str
    evidence_refs: tuple[str, ...]
    cause: str = "simulator_defect"
    severity: str = "medium"
    #: May this signal move blame off the agent for a finding it merely shares a call with?
    transfers_blame: bool = False


def _identifiers(text: str) -> set[str]:
    """Business identifiers in a piece of text, normalised for comparison."""
    found = {match.group(0).replace("_", "-").upper()
             for pattern in (_ORDER_ID, _SKU)
             for match in pattern.finditer(str(text or ""))}
    return {item for item in found if item not in _NOT_IDENTIFIERS}


def _scenario_identifiers(journey: JourneyUnit) -> set[str]:
    """Identifiers the customer may legitimately say: those the scenario established, those
    a tool returned, and those the agent itself said (repeating the agent is not a defect).
    Anything else out of a simulated customer's mouth was invented by the simulator."""
    known: set[str] = set()
    for unit in journey.calls:
        known |= _identifiers(f"{unit.spec}{unit.scenario.get('crm_seed') or ''}")
    for row in journey.rows:
        for tool in row.get("tool_calls") or []:
            known |= _identifiers(f"{tool.get('args')}{tool.get('result')}")
        known |= _identifiers(row.get("agent_text") or "")
    return known


def _seeded_facts(journey: JourneyUnit) -> list[dict]:
    seeded: list[dict] = []
    for unit in journey.calls:
        for entry in unit.spec.get("seed_history") or []:
            if isinstance(entry, dict):
                seeded.append(entry)
    return seeded


def fidelity_signals(journey: JourneyUnit) -> tuple[FidelitySignal, ...]:
    """Harness defects this journey shows, found by rule and citable in the trace.

    Each one answers a question the plan asks of the simulator: did the customer carry the
    facts the seed gave them, did they state identifiers correctly, did they stay in the
    call long enough for the agent to act, was their consent unambiguous, did the persona
    hold, and did a terminal call continue when the contract says it should not.
    """
    signals: list[FidelitySignal] = []
    known = _scenario_identifiers(journey)
    seeded = _seeded_facts(journey)
    for unit in journey.calls:
        call_ref = f"{journey.scenario_id}#{unit.call}"
        sim = journey.sim_log_for(unit.call)
        debug = journey.sim_debug_for(unit.call)

        # Said an identifier the scenario never established.
        for row in unit.rows:
            unknown = {item for item in _identifiers(row.get("customer_text") or "")
                       if item not in known}
            if unknown:
                signals.append(FidelitySignal(
                    kind="customer_misstated_identifier", call=unit.call,
                    transfers_blame=True,
                    turn=int(row.get("turn") or 0),
                    detail=("khách mô phỏng nói mã không có trong kịch bản hay dữ liệu "
                            f"công cụ: {sorted(unknown)}"),
                    evidence_refs=(f"{call_ref}#turn{row.get('turn')}",
                                   f"{call_ref}#spec")))

        # Facts the seed gave the customer that the customer then could not produce. Only
        # counted when the agent actually asked for the identifier and no customer turn in
        # the call ever states one: a customer who says "đôi RunLite" instead of its SKU is
        # talking like a person, not failing to carry a fact, and flagging that would blame
        # the simulator for every normal sentence.
        seeded_ids = {str(entry.get("order_id") or "").replace("_", "-").upper()
                      for entry in seeded if entry.get("order_id")}
        if seeded_ids:
            asked = any(_ASKS_IDENTIFIER.search(row.get("agent_text") or "")
                        for row in unit.rows)
            said = any(_identifiers(row.get("customer_text") or "") for row in unit.rows)
            if asked and not said:
                signals.append(FidelitySignal(
                    kind="seed_history_not_carried", call=unit.call, turn=None,
                    transfers_blame=True,
                    detail=("agent hỏi mã đơn nhưng khách mô phỏng không đưa ra mã nào, "
                            f"dù seed_history đã cấp: {sorted(seeded_ids)}"),
                    evidence_refs=(f"{call_ref}#spec", f"{call_ref}#turn1"),
                    severity="medium"))

        # Left before the agent could act.
        if sim:
            turns = int(sim.get("n_turns") or 0)
            if (sim.get("ended_by") == "customer" and turns <= EARLY_HANGUP_TURNS
                    and sim.get("outcome") in ("tu_choi", "timeout")):
                signals.append(FidelitySignal(
                    kind="customer_left_too_early", call=unit.call, turn=None,
                    transfers_blame=True,
                    detail=(f"khách mô phỏng kết thúc sau {turns} lượt với outcome "
                            f"{sim.get('outcome')}"),
                    evidence_refs=(f"{call_ref}#sim",), severity="high"))
            if sim.get("outcome") == "timeout" and sim.get("ended_by") == "timeout":
                patience = list(sim.get("patience_trace") or [])
                if patience and patience[-1] > 0:
                    signals.append(FidelitySignal(
                        kind="terminal_continuation_mismatch", call=unit.call, turn=None,
                        detail=("call kết thúc bằng timeout trong khi kiên nhẫn còn lại "
                                f"{patience[-1]}: không khớp contract kết thúc"),
                        evidence_refs=(f"{call_ref}#sim",), severity="low"))

        # Consent the business acts on, phrased ambiguously.
        expects_order = "order.create" in str(unit.spec.get("success_if") or "")
        if expects_order:
            consenting = [row for row in unit.rows
                          if _CONSENT.search(row.get("customer_text") or "")]
            hedged = [row for row in consenting
                      if _HEDGED.search(row.get("customer_text") or "")]
            if consenting and len(hedged) == len(consenting):
                signals.append(FidelitySignal(
                    kind="ambiguous_consent", call=unit.call,
                    transfers_blame=True,
                    turn=int(hedged[0].get("turn") or 0),
                    detail="lời đồng thuận của khách mô phỏng vừa đồng ý vừa do dự trong "
                           "cùng một câu, trong khi kịch bản chờ order.create",
                    evidence_refs=(f"{call_ref}#turn{hedged[0].get('turn')}",
                                   f"{call_ref}#spec")))

        # Persona drift: the scenario asked for one persona, the simulator used another.
        if debug:
            requested = debug.get("persona_requested")
            used = debug.get("persona_id")
            if requested and used and requested != used:
                signals.append(FidelitySignal(
                    kind="persona_mismatch", call=unit.call, turn=None,
                    detail=f"kịch bản yêu cầu persona {requested}, simulator dùng {used}",
                    evidence_refs=(f"{call_ref}#sim",), severity="low"))
    return tuple(signals)


# --------------------------------------------------------------------------------------
# Knowledge gap vs retrieval gap
# --------------------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _policy_index_available() -> bool:
    try:
        from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_INDEX  # noqa: F401
        return True
    except Exception:  # pragma: no cover - import guard
        return False


@lru_cache(maxsize=512)
def _policy_hits(question: str) -> tuple[int, tuple[str, ...], bool]:
    """``(hits, chunk ids, check ran)`` for a question, over the lexical policy index.

    Lexical and in-process on purpose: the question is deciding whether a document exists
    at all, which does not need an embedding model, and a judge run must not depend on one
    being downloadable.
    """
    if not _policy_index_available():
        return 0, (), False
    try:
        from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_INDEX, ensure_policy_index
        from ecommerce_callcenter_agent.rag.policy_payload import local_bm25_search

        ensure_policy_index(DEFAULT_INDEX)
        payload = local_bm25_search(
            {"query": question, "source_query": question,
             "call_date": date.today().isoformat(), "scope": "general"},
            DEFAULT_INDEX)
    except Exception:
        return 0, (), False
    items = payload.get("items") or []
    return len(items), tuple(str(item.get("chunk_id")) for item in items[:3]), True


def knowledge_check(question: str) -> dict[str, Any]:
    """Does the policy corpus already answer this? Used to tell the two gaps apart."""
    hits, chunks, ran = _policy_hits(" ".join(str(question or "").split())[:300])
    return {"ran": ran, "hits": hits, "chunks": list(chunks)}


# --------------------------------------------------------------------------------------
# The decision
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Attribution:
    cause: str
    confirmation: str
    routing: str
    severity: str
    review_required: bool
    notes: tuple[str, ...]
    learnable: bool


def _matching_signal(signals: Iterable[FidelitySignal], call: str | None,
                     turn: int | None, *, for_blame_transfer: bool
                     ) -> FidelitySignal | None:
    """The harness defect at this place, if any.

    ``for_blame_transfer`` narrows it twice over: the signal must be one that is allowed to
    move blame at all, and a turn-level signal must be at this very turn. A signal that is
    not allowed to transfer blame is still returned for the other caller, so the finding can
    carry a note saying the harness also misbehaved in this call.
    """
    exact: FidelitySignal | None = None
    loose: FidelitySignal | None = None
    for signal in signals:
        if for_blame_transfer and not signal.transfers_blame:
            continue
        if call and signal.call and signal.call != call:
            continue
        if signal.turn is not None and turn is not None and signal.turn != turn:
            continue
        if signal.turn is not None and turn is not None and signal.turn == turn:
            exact = exact or signal
        else:
            loose = loose or signal
    return exact or loose


def attribute(*, criterion_id: str, suspected_cause: str, severity: str,
              journey: JourneyUnit, index: EvidenceIndex, evidence_refs: Iterable[str],
              call: str | None, turn: int | None, observed: str, expected: str,
              signals: Iterable[FidelitySignal] = ()) -> Attribution:
    """Turn a model-proposed cause into what the system is allowed to act on."""
    notes: list[str] = []
    cause = suspected_cause
    confirmation = "suspected"
    refs = list(evidence_refs)
    signals = tuple(signals)

    # 1. A criterion that judges the harness cannot blame the agent, whatever the model said.
    if criterion_id == "J10" and cause not in _HARNESS_ONLY:
        notes.append(f"J10 chỉ chấm harness; nhãn {cause!r} bị chuyển thành simulator_defect")
        cause = "simulator_defect"

    # 2. Support that exists only in organiser ground truth is not evidence about the agent.
    if refs and all(index.is_ground_truth(ref) for ref in refs):
        notes.append("mọi ref chỉ nằm trong ground truth, không có bằng chứng hành vi của "
                     "agent trong trace")
        cause = "insufficient_evidence"

    # 3. Memory switched off by design is not a memory failure.
    if journey.variant != "full" and cause in ("memory_retrieval", "memory_write",
                                               "context_assembly"):
        notes.append(f"variant {journey.variant} tắt bộ nhớ có chủ đích; không tính là lỗi "
                     "bộ nhớ của agent")
        cause = "insufficient_evidence"

    # 4. A rule that found a harness defect at this place verifies a harness finding; and a
    #    harness defect that genuinely robbed the agent of its chance moves the blame. Those
    #    are two different thresholds, and the second one is deliberately narrow: see
    #    ``FidelitySignal.transfers_blame``.
    any_signal = _matching_signal(signals, call, turn, for_blame_transfer=False)
    if any_signal is not None and cause in ("simulator_defect", "dataset_defect"):
        confirmation = "verified"
        notes.append(f"rule xác nhận: {any_signal.kind} — {any_signal.detail}")
        severity = any_signal.severity if any_signal.severity else severity
    elif cause in LEARNABLE_CAUSES:
        blame = _matching_signal(signals, call, turn, for_blame_transfer=True)
        if blame is not None:
            # The harness misbehaved in a way that explains this very finding. The agent does
            # not get the blame for that.
            notes.append(f"harness có lỗi ngay tại chỗ này ({blame.kind}: {blame.detail}); "
                         f"không quy lỗi cho agent")
            cause = blame.cause
            confirmation = "verified"
        elif any_signal is not None:
            # The harness also misbehaved in this call, but not in a way that explains this
            # finding. Say so and leave the finding where it belongs.
            notes.append(f"call này cũng có vấn đề về harness ({any_signal.kind}), nhưng nó "
                         f"không giải thích được finding này nên lỗi vẫn thuộc agent")

    # 5. Missing knowledge only if the corpus really is missing it.
    if cause == "knowledge_gap":
        check = knowledge_check(f"{observed} {expected}")
        if check["ran"] and check["hits"]:
            notes.append("tài liệu chính sách đã có nội dung liên quan "
                         f"({', '.join(check['chunks'])}); đây là retrieval_gap, không phải "
                         "thiếu tri thức")
            cause = "retrieval_gap"
            confirmation = "verified"
        elif check["ran"]:
            notes.append("tra cứu lexical trên kho chính sách không ra tài liệu liên quan")
            confirmation = "verified"
        else:
            notes.append("không kiểm tra được kho chính sách; giữ nhãn knowledge_gap nhưng "
                         "chưa xác minh")

    routing = ROUTING.get(cause, "review_only")
    learnable = cause in LEARNABLE_CAUSES and cause not in HARNESS_CAUSES
    review_required = True
    return Attribution(cause=cause, confirmation=confirmation, routing=routing,
                       severity=severity, review_required=review_required,
                       notes=tuple(notes), learnable=learnable)


def signal_findings(journey: JourneyUnit) -> tuple[dict, ...]:
    """Fidelity signals as finding-shaped dicts, so a run reports them even with no model.

    These are rule findings, not model findings: a judge run that never reaches a provider
    still tells the truth about the harness.
    """
    return tuple({
        "criterion_id": "J10",
        "call": signal.call,
        "turn": signal.turn,
        "observed": signal.detail,
        "expected": "khách mô phỏng và dữ liệu kịch bản phải theo đúng spec của simulator",
        "evidence_refs": list(signal.evidence_refs),
        "suspected_cause": signal.cause,
        "severity": signal.severity,
        "recommended_action": "sửa kịch bản hoặc rule của simulator; không đưa vào learning",
        "kind": signal.kind,
    } for signal in fidelity_signals(journey))
