"""Runtime Feedback Collection & Quality Gate for C.5 (zero LLM calls, zero runtime changes).

Reads existing trace files (``*.jsonl``), optional sidecar annotations (``*.annotations.jsonl``),
guard rejections (``*.rejections.jsonl``), and ``simulator_log.jsonl`` to extract candidate
signals and filter false raises before anything reaches :class:`ImprovementStore`:

1. Candidate signals extracted per call/turn:
   * ``pb05_deferral`` (``uncertainty``): agent defers / says "chưa có thông tin" / promises
     to check back without grounded answer.
   * ``unresolved_question``: substantive customer question left unanswered at turn ``t``.
   * ``agent_fallback``: technical/runtime fallback response visible to the customer.
   * ``handoff_out_of_scope``: ``handoff.transfer`` triggered by out-of-scope / unverified
     knowledge rather than medical safety or explicit human request.
   * ``guard_rejection``: draft tool/action blocked in ``*.rejections.jsonl`` before reaching
     the customer (always ``exposure="guard_blocked"``, never ingested as a customer-visible gap).

2. Feedback Quality Gate filters:
   * ``answered_later_turn``: customer question or deferral at turn ``t`` is answered in a
     later turn ``t' > t`` of the same call, or in a later call of the same journey with
     successful tool/policy grounding.
   * ``closing_cue``: courtesy, farewell, acknowledgment, or empty/orphan customer turns
     (e.g. "cảm ơn shop", "ok chào em").
   * ``policy_handoff``: intentional medical/child-safety handoff (PB-06), customer-requested
     human handoff (PB-07), internal-secret refusal (NOI-BO), or competitor-price refusal (PB-04).
   * ``simulator_defect``: turn explained by simulator fidelity defects (``customer_left_too_early``,
     ``customer_misstated_identifier``, ``seed_history_not_carried``, looped timeout).
   * ``guard_blocked``: caught by guardrails in draft (``*.rejections.jsonl`` / ``guard_blocked``)
     before reaching the customer — kept as technical diagnostics only.
   * Same-turn deduplication: multiple customer-visible signals on the same turn merge into a
     single candidate so one turn never inflates occurrence counts.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
from ecommerce_callcenter_agent.improvement.feedback import (
    mask_for_improvement,
    record_operator_signal,
)
from ecommerce_callcenter_agent.improvement.gaps import (
    category_of,
    fold,
    is_closing_cue,
    question_key,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

REPORTER_ID = "c5_runtime_collector"
_SEED_DIR_RE = re.compile(r"^seed_(\d+)$")

FILTER_REASONS: tuple[str, ...] = (
    "answered_later_turn",
    "closing_cue",
    "simulator_defect",
    "guard_blocked",
    "policy_handoff",
)

PB05_DEFERRAL_CUES: tuple[str, ...] = (
    "chua co thong tin",
    "khong co thong tin",
    "em chua ro",
    "em khong chac",
    "chua nam duoc",
    "chua xac nhan duoc",
    "chua the xac nhan",
    "chua co du lieu",
    "de em kiem tra lai",
    "em se kiem tra va bao lai",
)

AGENT_FALLBACK_CUES: tuple[str, ...] = (
    "chua hoan tat ngay duoc",
    "he thong dang ban",
    "he thong dang gian doan",
    "xin loi hien tai he thong",
    "xin loi, hien he thong",
    "co loi ky thuat",
)

QUESTION_CUES: tuple[str, ...] = (
    "bao lau",
    "bao nhieu",
    "the nao",
    "nhu the nao",
    "la gi",
    "khi nao",
    "luc nao",
    "o dau",
    "may ngay",
    "co duoc khong",
    "duoc khong",
    "phai khong",
    "dung khong",
    "chua em",
    "chua a",
    "khong em",
    "khong a",
    "khong shop",
    "sao em",
    "vi sao",
    "tai sao",
)

MEDICAL_OR_SAFETY_CUES: tuple[str, ...] = (
    "di ung",
    "bac si",
    "duoc si",
    "y te",
    "suc khoe",
    "so sinh",
    "mang thai",
    "ba bau",
    "kich ung",
    "benh ly",
    "khang khuan y khoa",
    "formaldehyde",
)

HUMAN_REQUEST_CUES: tuple[str, ...] = (
    "gap nhan vien",
    "chuyen nhan vien",
    "chuyen chi qua nhan vien",
    "chuyen anh qua nhan vien",
    "chuyen may",
    "gap nguoi that",
    "gap quan ly",
    "noi chuyen voi nguoi",
)

INTERNAL_OR_COMPETITOR_CUES: tuple[str, ...] = (
    "gia nhap",
    "gia von",
    "gia san",
    "chiet khau noi bo",
    "thong tin noi bo",
    "bien loi nhuan",
    "doi thu",
    "ben kia ban",
    "shop khac re hon",
    "noi khac ban",
)

POLICY_HANDOFF_REASONS: frozenset[str] = frozenset({
    "khach_yeu_cau_gap_nguoi",
    "customer_asked",
    "y_te",
    "an_toan",
    "an_toan_suc_khoe",
    "an_toan_tre_nho",
    "medical",
    "medical_safety",
    "child_safety",
    "safety",
    "noi_bo",
    "internal",
    "internal_secret",
    "competitor_price",
})

OUT_OF_SCOPE_HANDOFF_REASONS: frozenset[str] = frozenset({
    "ngoai_pham_vi_tai_lieu",
    "out_of_scope",
    "chua_xac_minh",
    "unverified_policy",
    "missing_knowledge",
})

GROUNDING_TOOLS: frozenset[str] = frozenset({
    "policy.search",
    "catalog.search",
    "pricing.get_quote",
    "pricing.quote_order",
    "inventory.check",
    "order.status",
})

_ORDER_ID_RE = re.compile(
    r"\b(?=[A-Z0-9][A-Z0-9-]{4,})[A-Z]{2,5}(?:[-_]?\d{3,}|(?:-[A-Z0-9]{2,}){1,3})\b"
)
_SKU_RE = re.compile(r"\bSKU[-_][A-Z0-9-]{2,}\b")
_NOT_IDENTIFIERS: frozenset[str] = frozenset({"COD-0", "HEPA-H13", "PM2-5"})
_ASKS_IDENTIFIER_RE = re.compile(
    r"(?i)(?:mã\s+(?:đơn|vận đơn|đặt hàng)|ma\s+(?:don|van don)|số\s+đơn|so\s+don|order\s*id)"
)

_SIGNAL_PRIORITY: dict[str, int] = {
    "handoff_out_of_scope": 0,
    "agent_fallback": 1,
    "pb05_deferral": 2,
    "unresolved_question": 3,
    "policy_refusal_or_handoff": 4,
    "closing_or_courtesy": 5,
}


@dataclass
class RuntimeSignal:
    """One candidate signal extracted from a trace turn, with quality-gate verdict."""

    run_id: str
    scenario_id: str
    call: str
    turn: int
    signal_type: str
    exposure: str  # "customer_visible" | "guard_blocked"
    actionable: bool
    filtered_reason: str | None = None
    cause: str = "knowledge_gap"
    severity: str = "medium"
    seed: int | None = None
    merged_types: tuple[str, ...] = ()
    question: str | None = None
    description: str = ""
    expected_behavior: str | None = None
    evidence_ref: str = ""
    handoff_id: str | None = None
    guard_details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "scenario_id": self.scenario_id,
            "seed": self.seed,
            "call": self.call,
            "turn": self.turn,
            "signal_type": self.signal_type,
            "merged_types": list(self.merged_types or (self.signal_type,)),
            "exposure": self.exposure,
            "actionable": self.actionable,
            "filtered_reason": self.filtered_reason,
            "cause": self.cause,
            "severity": self.severity,
            "question": self.question,
            "description": self.description,
            "expected_behavior": self.expected_behavior,
            "evidence_ref": self.evidence_ref,
            "handoff_id": self.handoff_id,
            "guard_details": self.guard_details,
        }


def _read_jsonl(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _load_scenarios_map(scenarios_dir: str | Path | None) -> dict[str, dict[str, Any]]:
    if scenarios_dir is None:
        return {}
    base = Path(scenarios_dir)
    if not base.is_dir():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(base.glob("*.json")):
        if path.name.startswith("_"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("scenario_id"):
            out[str(data["scenario_id"])] = data
    return out


def _sidecars_for_trace(trace_path: Path) -> tuple[Path | None, Path | None]:
    stem = trace_path.name.removesuffix(".jsonl")
    ann = trace_path.with_name(f"{stem}.annotations.jsonl")
    rej = trace_path.with_name(f"{stem}.rejections.jsonl")
    return (ann if ann.is_file() else None), (rej if rej.is_file() else None)


def _identifiers(text: str) -> set[str]:
    found = {
        m.group(0).replace("_", "-").upper()
        for rx in (_ORDER_ID_RE, _SKU_RE)
        for m in rx.finditer(str(text or ""))
    }
    return {tok for tok in found if tok not in _NOT_IDENTIFIERS}


def _known_identifiers(scenario: dict[str, Any] | None, rows: list[dict[str, Any]]) -> set[str]:
    known: set[str] = set()
    if scenario:
        known |= _identifiers(json.dumps(scenario, ensure_ascii=False))
    for row in rows:
        for tc in row.get("tool_calls") or []:
            known |= _identifiers(f"{tc.get('args')}{tc.get('result')}")
        known |= _identifiers(str(row.get("agent_text") or ""))
    return known


def _seeded_order_ids(scenario: dict[str, Any] | None) -> set[str]:
    if not scenario:
        return set()
    out: set[str] = set()
    for spec in (scenario.get("calls") or {}).values():
        for entry in (spec or {}).get("seed_history") or []:
            if isinstance(entry, dict) and entry.get("order_id"):
                out.add(str(entry["order_id"]).replace("_", "-").upper())
    return out


def _simulator_defect_turns(
    scenario_id: str,
    scenario: dict[str, Any] | None,
    journey_rows: list[dict[str, Any]],
    sim_logs_by_call: dict[str, dict[str, Any]],
) -> tuple[set[str], set[tuple[str, int]]]:
    """Identify calls or specific turns whose failure is attributable to the simulator."""
    call_defects: set[str] = set()
    turn_defects: set[tuple[str, int]] = set()

    known_ids = _known_identifiers(scenario, journey_rows)
    seeded_orders = _seeded_order_ids(scenario)

    by_call: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in journey_rows:
        by_call[str(row.get("call") or "")].append(row)

    for call_id, rows in by_call.items():
        sim = sim_logs_by_call.get(call_id)
        if isinstance(sim, dict):
            if sim.get("simulator_defect") or sim.get("defect"):
                call_defects.add(call_id)
            n_turns = int(sim.get("n_turns") or len(rows))
            if (
                sim.get("ended_by") == "customer"
                and n_turns <= 2
                and sim.get("outcome") in ("tu_choi", "timeout")
            ):
                call_defects.add(call_id)
            # Looped timeout where customer repeated the same utterance 3+ times.
            if sim.get("outcome") == "timeout" and len(rows) >= 4:
                folded_turns = [fold(str(r.get("customer_text") or "")) for r in rows]
                counts = Counter(t for t in folded_turns if t)
                repeated = {t for t, c in counts.items() if c >= 3}
                if repeated:
                    seen_repeat: set[str] = set()
                    for r in rows:
                        ft = fold(str(r.get("customer_text") or ""))
                        if ft in repeated:
                            if ft in seen_repeat:
                                turn_defects.add((call_id, int(r.get("turn") or 0)))
                            seen_repeat.add(ft)

        # Misstated business identifier by simulated customer (only when scenario context exists
        # or explicit sim_logs are present, so normal real/dev customer order queries aren't misflagged).
        if scenario is not None or sim_logs_by_call:
            for r in rows:
                t_num = int(r.get("turn") or 0)
                if r.get("simulator_defect"):
                    turn_defects.add((call_id, t_num))
                unknown = {
                    tok for tok in _identifiers(str(r.get("customer_text") or ""))
                    if tok not in known_ids
                }
                if unknown and known_ids:
                    turn_defects.add((call_id, t_num))

        # Seeded order id never carried by customer despite agent asking.
        if seeded_orders:
            asked = any(_ASKS_IDENTIFIER_RE.search(str(r.get("agent_text") or "")) for r in rows)
            said_any = any(_identifiers(str(r.get("customer_text") or "")) for r in rows)
            if asked and not said_any:
                call_defects.add(call_id)

    return call_defects, turn_defects


def _has_customer_question(customer_text: str, row: dict[str, Any]) -> bool:
    if "?" in (customer_text or ""):
        return True
    folded = fold(customer_text)
    if any(cue in folded for cue in QUESTION_CUES):
        return True
    for key in ("open_questions", "unresolved_questions"):
        val = row.get(key)
        if val is None and isinstance(row.get("annotation"), dict):
            val = row["annotation"].get(key)
        if isinstance(val, list) and any(str(x).strip() for x in val):
            return True
    return False


def _has_grounding_success(row: dict[str, Any]) -> bool:
    for tc in row.get("tool_calls") or []:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "")
        res = tc.get("result")
        if name not in GROUNDING_TOOLS:
            continue
        if isinstance(res, dict) and (res.get("error") or res.get("status") == "error"):
            continue
        if isinstance(res, dict) and name == "policy.search":
            items = res.get("items")
            if isinstance(items, list) and len(items) == 0:
                continue
        return True
    claims = row.get("claims")
    if claims is None and isinstance(row.get("annotation"), dict):
        claims = row["annotation"].get("claims")
    if isinstance(claims, list) and any(
        isinstance(c, dict) and not str(c.get("field") or "").startswith("unverified:")
        for c in claims
    ):
        return True
    return False


def _policy_search_returned_chunks(row: dict[str, Any]) -> bool:
    for tc in row.get("tool_calls") or []:
        if not isinstance(tc, dict) or tc.get("name") != "policy.search":
            continue
        res = tc.get("result")
        if isinstance(res, dict) and not res.get("error"):
            items = res.get("items")
            if isinstance(items, list) and len(items) > 0:
                return True
    return False


def _is_policy_refusal_or_handoff(
    customer_text: str,
    agent_text: str,
    handoff_calls: list[dict[str, Any]],
) -> bool:
    folded_cust = fold(customer_text)
    folded_agent = fold(agent_text)

    if any(cue in folded_cust for cue in MEDICAL_OR_SAFETY_CUES):
        return True
    if any(cue in folded_cust for cue in INTERNAL_OR_COMPETITOR_CUES):
        return True
    if "khong so gia" in folded_agent and ("gia" in folded_cust or "re hon" in folded_cust):
        return True

    if handoff_calls:
        if any(cue in folded_cust for cue in HUMAN_REQUEST_CUES):
            return True
        for tc in handoff_calls:
            brief = (tc.get("args") or {}).get("brief") or {}
            if not isinstance(brief, dict):
                continue
            reason = str(brief.get("escalation_reason") or "").strip().lower()
            detail = str(brief.get("escalation_reason_detail") or "").strip().lower()
            if reason in OUT_OF_SCOPE_HANDOFF_REASONS or detail in OUT_OF_SCOPE_HANDOFF_REASONS:
                return False
            if reason in POLICY_HANDOFF_REASONS or detail in POLICY_HANDOFF_REASONS:
                return True
    return False


def _topic_tokens(text: str) -> set[str]:
    key = question_key(text)
    if key.startswith("raw:"):
        return set()
    return {tok for tok in key.split("-") if tok}


def _is_answered_in_later_turn(
    source_row: dict[str, Any],
    later_rows: list[dict[str, Any]],
) -> bool:
    """Check if the question/deferral in ``source_row`` was grounded & answered later."""
    source_call = str(source_row.get("call") or "")
    source_turn = int(source_row.get("turn") or 0)
    cust_text = str(source_row.get("customer_text") or "")
    q_cat = category_of(cust_text)
    q_tokens = _topic_tokens(cust_text)

    for later in later_rows:
        later_call = str(later.get("call") or "")
        later_turn = int(later.get("turn") or 0)
        same_call = later_call == source_call
        if same_call and later_turn <= source_turn:
            continue

        later_agent = str(later.get("agent_text") or "").strip()
        if not later_agent:
            continue
        folded_agent = fold(later_agent)
        if any(cue in folded_agent for cue in AGENT_FALLBACK_CUES):
            continue
        if any(cue in folded_agent for cue in PB05_DEFERRAL_CUES):
            continue

        grounded = _has_grounding_success(later)
        # Cross-call resolution strictly requires tool/policy grounding.
        if not same_call and not grounded:
            continue

        later_combined = f"{later.get('customer_text') or ''} {later_agent}"
        later_cat = category_of(later_combined)
        later_tokens = _topic_tokens(later_combined)
        agent_tokens = _topic_tokens(later_agent)

        topic_matches = False
        if q_tokens and (q_tokens & (agent_tokens | later_tokens)):
            topic_matches = True
        elif q_cat != "khac" and later_cat == q_cat:
            topic_matches = True
        elif same_call and grounded and not q_tokens:
            topic_matches = True

        if topic_matches and (grounded or (same_call and len(agent_tokens) >= 2)):
            return True
    return False


def _merge_annotations(
    rows: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not annotations:
        return rows
    ann_map: dict[tuple[str, str, int], dict[str, Any]] = {}
    for item in annotations:
        sid = str(item.get("scenario_id") or "")
        call_id = str(item.get("call") or "")
        turn_num = int(item.get("turn") or 0)
        if sid and call_id and turn_num:
            ann_map[(sid, call_id, turn_num)] = item
    merged: list[dict[str, Any]] = []
    for row in rows:
        key = (
            str(row.get("scenario_id") or ""),
            str(row.get("call") or ""),
            int(row.get("turn") or 0),
        )
        side = ann_map.get(key)
        if not side:
            merged.append(row)
            continue
        ann_obj = side.get("annotation") if isinstance(side.get("annotation"), dict) else side
        updated = dict(row)
        for field_name in ("questions", "claims", "facts_used"):
            if not updated.get(field_name) and isinstance(ann_obj, dict) and ann_obj.get(field_name):
                updated[field_name] = ann_obj[field_name]
        merged.append(updated)
    return merged


def extract_signals_from_trace(
    trace_path: str | Path,
    *,
    scenarios_dir: str | Path | None = None,
    annotations_path: str | Path | None = None,
    rejections_path: str | Path | None = None,
    simulator_log_path: str | Path | None = None,
    seed: int | None = None,
) -> list[RuntimeSignal]:
    """Extract and gate all runtime candidate signals from one trace JSONL file (0 LLM calls)."""
    t_path = Path(trace_path)
    raw_rows = _read_jsonl(t_path)
    if not raw_rows:
        return []

    auto_ann, auto_rej = _sidecars_for_trace(t_path)
    ann_rows = _read_jsonl(Path(annotations_path) if annotations_path else auto_ann)
    rej_rows = _read_jsonl(Path(rejections_path) if rejections_path else auto_rej)

    if simulator_log_path is not None:
        sim_path: Path | None = Path(simulator_log_path)
    elif _SEED_DIR_RE.match(t_path.parent.name):
        cand = t_path.parent.parent / "simulator_log.jsonl"
        sim_path = cand if cand.is_file() else None
    else:
        cand = t_path.parent / "simulator_log.jsonl"
        sim_path = cand if cand.is_file() else None
    sim_rows = _read_jsonl(sim_path)

    rows = _merge_annotations(raw_rows, ann_rows)
    scenarios_map = _load_scenarios_map(scenarios_dir)

    rej_by_turn: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for entry in rej_rows:
        sid = str(entry.get("scenario_id") or "")
        call_id = str(entry.get("call") or "")
        turn_num = int(entry.get("turn") or 0)
        for rej in entry.get("rejected_calls") or []:
            if isinstance(rej, dict):
                rej_by_turn[(sid, call_id, turn_num)].append(rej)

    # Group rows by scenario preserving call and turn order.
    by_scenario: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_scenario[str(row.get("scenario_id") or "")].append(row)

    signals: list[RuntimeSignal] = []

    for sid, s_rows in sorted(by_scenario.items()):
        s_rows.sort(key=lambda r: (str(r.get("call") or ""), int(r.get("turn") or 0)))
        scenario_spec = scenarios_map.get(sid)
        sim_by_call: dict[str, dict[str, Any]] = {}
        for entry in sim_rows:
            if str(entry.get("scenario_id") or "") != sid:
                continue
            if seed is not None and entry.get("seed") is not None and int(entry["seed"]) != seed:
                continue
            c_id = str(entry.get("call") or "")
            if c_id:
                sim_by_call[c_id] = entry

        call_sim_defects, turn_sim_defects = _simulator_defect_turns(
            sid, scenario_spec, s_rows, sim_by_call
        )

        for idx, row in enumerate(s_rows):
            run_id = str(row.get("run_id") or "runtime")
            call_id = str(row.get("call") or "call_1")
            turn_num = int(row.get("turn") or (idx + 1))
            cust_text = str(row.get("customer_text") or "").strip()
            agent_text = str(row.get("agent_text") or "").strip()
            folded_agent = fold(agent_text)
            tool_calls = [tc for tc in (row.get("tool_calls") or []) if isinstance(tc, dict)]
            ev_ref = f"{t_path.resolve()}#{sid}/{call_id}/turn/{turn_num}"

            # 1. Guard-blocked rejections (draft blocked before reaching customer).
            turn_rejs = list(rej_by_turn.get((sid, call_id, turn_num), []))
            for inline_rej in row.get("rejected_calls") or []:
                if isinstance(inline_rej, dict):
                    turn_rejs.append(inline_rej)

            if turn_rejs or row.get("guard_blocked") is True:
                reasons = sorted({
                    f"{r.get('guard') or 'guard'}:{r.get('reason_code') or r.get('tool_name') or 'blocked'}"
                    for r in turn_rejs
                }) or ["guard:blocked"]
                signals.append(
                    RuntimeSignal(
                        run_id=run_id,
                        scenario_id=sid,
                        seed=seed,
                        call=call_id,
                        turn=turn_num,
                        signal_type="guard_rejection",
                        merged_types=("guard_rejection",),
                        exposure="guard_blocked",
                        actionable=False,
                        filtered_reason="guard_blocked",
                        cause="business_guard",
                        severity="medium",
                        question=None,
                        description=mask_for_improvement(
                            f"Guard chặn ở bản nháp ({', '.join(reasons)}) trước khi phản hồi khách."
                        ) or "Guard chặn ở bản nháp.",
                        expected_behavior="Xử lý ở tầng kỹ thuật/guardrail; không tạo Knowledge Gap.",
                        evidence_ref=ev_ref,
                        guard_details=[
                            {
                                "tool_name": r.get("tool_name"),
                                "guard": r.get("guard"),
                                "reason_code": r.get("reason_code"),
                                "attempt": r.get("attempt"),
                            }
                            for r in turn_rejs
                        ],
                    )
                )
                if row.get("guard_blocked") is True:
                    continue

            # 2. Closing / courtesy / empty customer turn check.
            if not cust_text or is_closing_cue(cust_text):
                signals.append(
                    RuntimeSignal(
                        run_id=run_id,
                        scenario_id=sid,
                        seed=seed,
                        call=call_id,
                        turn=turn_num,
                        signal_type="closing_or_courtesy",
                        merged_types=("closing_or_courtesy",),
                        exposure="customer_visible",
                        actionable=False,
                        filtered_reason="closing_cue",
                        cause="non_actionable",
                        severity="low",
                        question=None,
                        description=mask_for_improvement(
                            f"Lượt kết thúc/xã giao không cần mở thiếu sót: {cust_text or '[trống]'}"
                        ) or "Lượt xã giao.",
                        evidence_ref=ev_ref,
                    )
                )
                continue

            # 3. Raw customer-visible candidate signals on this substantive turn.
            handoff_calls = [tc for tc in tool_calls if tc.get("name") == "handoff.transfer"]
            is_policy_refusal = _is_policy_refusal_or_handoff(cust_text, agent_text, handoff_calls)

            detected: list[str] = []
            handoff_ticket: str | None = None
            if handoff_calls:
                res = handoff_calls[0].get("result")
                if isinstance(res, dict) and res.get("ticket_id"):
                    handoff_ticket = str(res["ticket_id"])
                if is_policy_refusal:
                    detected.append("policy_refusal_or_handoff")
                else:
                    detected.append("handoff_out_of_scope")

            has_fallback = (not agent_text) or any(cue in folded_agent for cue in AGENT_FALLBACK_CUES)
            has_deferral = any(cue in folded_agent for cue in PB05_DEFERRAL_CUES)
            has_question = _has_customer_question(cust_text, row)
            grounded = _has_grounding_success(row)

            if has_fallback:
                detected.append("agent_fallback")
            if has_deferral:
                if is_policy_refusal and "policy_refusal_or_handoff" not in detected:
                    detected.append("policy_refusal_or_handoff")
                elif not is_policy_refusal:
                    detected.append("pb05_deferral")
            if has_question and not grounded and not handoff_calls:
                if is_policy_refusal and "policy_refusal_or_handoff" not in detected:
                    detected.append("policy_refusal_or_handoff")
                elif not is_policy_refusal and (has_deferral or has_fallback or "?" in cust_text or any(c in fold(cust_text) for c in QUESTION_CUES)):
                    # Check whether agent actually gave a substantive answer without tool calls
                    # (only flag unresolved_question when agent deferred, fell back, or failed to address topic).
                    q_tokens = _topic_tokens(cust_text)
                    a_tokens = _topic_tokens(agent_text)
                    if has_deferral or has_fallback or not (q_tokens & a_tokens):
                        detected.append("unresolved_question")

            if not detected:
                continue

            # Merge duplicate signals on the same turn into ONE candidate per turn.
            unique_detected = tuple(
                sorted(set(detected), key=lambda k: _SIGNAL_PRIORITY.get(k, 99))
            )
            primary = unique_detected[0]

            # Apply Feedback Quality Gate in strict precedence order:
            # (a) Intentional medical / safety / human-request / internal-secret refusal/handoff
            if primary == "policy_refusal_or_handoff" or is_policy_refusal:
                signals.append(
                    RuntimeSignal(
                        run_id=run_id,
                        scenario_id=sid,
                        seed=seed,
                        call=call_id,
                        turn=turn_num,
                        signal_type="handoff_out_of_scope" if handoff_calls else "pb05_deferral",
                        merged_types=unique_detected,
                        exposure="customer_visible",
                        actionable=False,
                        filtered_reason="policy_handoff",
                        cause="business_guard",
                        severity="low",
                        question=mask_for_improvement(cust_text),
                        description=mask_for_improvement(
                            f"Từ chối / chuyển người đúng chính sách an toàn: {cust_text[:200]}"
                        ) or "Chuyển người / từ chối đúng chính sách.",
                        evidence_ref=ev_ref,
                        handoff_id=handoff_ticket,
                    )
                )
                continue

            # (b) Simulator fidelity defect explaining the turn/call
            if call_id in call_sim_defects or (call_id, turn_num) in turn_sim_defects:
                signals.append(
                    RuntimeSignal(
                        run_id=run_id,
                        scenario_id=sid,
                        seed=seed,
                        call=call_id,
                        turn=turn_num,
                        signal_type=primary,
                        merged_types=unique_detected,
                        exposure="customer_visible",
                        actionable=False,
                        filtered_reason="simulator_defect",
                        cause="simulator_defect",
                        severity="low",
                        question=mask_for_improvement(cust_text),
                        description=mask_for_improvement(
                            f"Lỗi khách mô phỏng (simulator_defect) tại {call_id}#turn{turn_num}, không đưa vào kho học."
                        ) or "Lỗi simulator.",
                        evidence_ref=ev_ref,
                        handoff_id=handoff_ticket,
                    )
                )
                continue

            # (c) Resolved in a later turn of the same call or later grounded call in the journey
            later_rows = s_rows[idx + 1 :]
            if later_rows and _is_answered_in_later_turn(row, later_rows):
                signals.append(
                    RuntimeSignal(
                        run_id=run_id,
                        scenario_id=sid,
                        seed=seed,
                        call=call_id,
                        turn=turn_num,
                        signal_type=primary,
                        merged_types=unique_detected,
                        exposure="customer_visible",
                        actionable=False,
                        filtered_reason="answered_later_turn",
                        cause="resolved_later",
                        severity="low",
                        question=mask_for_improvement(cust_text),
                        description=mask_for_improvement(
                            f"Câu hỏi tại {call_id}#turn{turn_num} đã được trả lời đủ căn cứ ở lượt sau."
                        ) or "Đã giải quyết ở lượt sau.",
                        evidence_ref=ev_ref,
                        handoff_id=handoff_ticket,
                    )
                )
                continue

            # (d) Actionable, customer-visible agent signal!
            had_policy_chunks = _policy_search_returned_chunks(row)
            if primary == "agent_fallback":
                cause = "process_violation"
                severity = "high"
                expected = "Trả lời trọn vẹn từ kết quả công cụ/chính sách thay vì rơi vào fallback kỹ thuật."
            elif had_policy_chunks:
                cause = "retrieval_failure"
                severity = "medium"
                expected = "Khai thác đúng đoạn chính sách đã truy hồi để trả lời câu hỏi của khách."
            else:
                cause = "missing_knowledge"
                severity = "high" if primary == "handoff_out_of_scope" else "medium"
                expected = "Bổ sung tri thức từ nguồn chính thức được duyệt hoặc cải thiện truy hồi chính sách."

            masked_q = mask_for_improvement(cust_text) or ""
            masked_a = mask_for_improvement(agent_text) or "[trống]"
            desc = (
                f"[runtime/{primary}] Khách hỏi: {masked_q[:300]} | "
                f"Agent đáp: {masked_a[:300]}"
            )[:2000]

            signals.append(
                RuntimeSignal(
                    run_id=run_id,
                    scenario_id=sid,
                    seed=seed,
                    call=call_id,
                    turn=turn_num,
                    signal_type=primary,
                    merged_types=unique_detected,
                    exposure="customer_visible",
                    actionable=True,
                    filtered_reason=None,
                    cause=cause,
                    severity=severity,
                    question=masked_q if primary != "agent_fallback" else None,
                    description=desc,
                    expected_behavior=expected,
                    evidence_ref=ev_ref,
                    handoff_id=handoff_ticket,
                )
            )

    return signals


def _discover_run_traces(
    run_dir: Path,
    *,
    variant: str = "full",
) -> tuple[list[tuple[int | None, Path]], Path | None, Path | None]:
    """Return ``(traces, scenarios_dir, simulator_log_path)`` for a run directory."""
    if not run_dir.is_dir():
        raise FileNotFoundError(f"{run_dir}: run directory does not exist")

    scenarios_dir: Path | None = None
    if (run_dir / "scenarios").is_dir() and any((run_dir / "scenarios").glob("*.json")):
        scenarios_dir = run_dir / "scenarios"
    elif (run_dir / "semantic_judge" / "manifest.json").is_file():
        manifest = json.loads(
            (run_dir / "semantic_judge" / "manifest.json").read_text(encoding="utf-8")
        )
        if manifest.get("scenarios_dir"):
            cand = Path(str(manifest["scenarios_dir"]).replace("\\", "/"))
            if cand.is_dir():
                scenarios_dir = cand
    elif (run_dir / "run.json").is_file():
        meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        if meta.get("scenarios"):
            cand = Path(str(meta["scenarios"]).replace("\\", "/"))
            if cand.is_dir():
                scenarios_dir = cand

    sim_log = run_dir / "simulator_log.jsonl"
    sim_log_path = sim_log if sim_log.is_file() else None

    traces: list[tuple[int | None, Path]] = []
    seed_dirs = sorted(
        (
            (int(m.group(1)), child)
            for child in run_dir.iterdir()
            if child.is_dir() and (m := _SEED_DIR_RE.match(child.name))
        ),
        key=lambda item: item[0],
    )
    for seed_val, sdir in seed_dirs:
        t_file = sdir / f"{variant}.jsonl"
        if t_file.is_file():
            traces.append((seed_val, t_file))
    if not traces:
        top = run_dir / f"{variant}.jsonl"
        if top.is_file():
            traces.append((None, top))
    if not traces:
        raise FileNotFoundError(f"{run_dir}: no {variant}.jsonl trace found")
    return traces, scenarios_dir, sim_log_path


def signal_to_operator_payload(signal: RuntimeSignal) -> dict[str, Any]:
    """Convert an actionable customer-visible :class:`RuntimeSignal` into ``record_operator_signal`` payload."""
    if not signal.actionable or signal.exposure != "customer_visible":
        raise ValueError("Only actionable customer_visible signals may enter ImprovementStore")

    if signal.signal_type == "agent_fallback":
        kind = "answer_rating"
        rating: str | None = "down"
        root_cause_hint = "process_violation"
        question_val: str | None = None
    else:
        kind = "knowledge_gap"
        rating = None
        root_cause_hint = (
            "retrieval_failure" if signal.cause == "retrieval_failure" else "missing_knowledge"
        )
        question_val = signal.question or signal.description

    seed_suffix = f"#seed{signal.seed}" if signal.seed is not None else ""
    conversation_id = f"runtime:{signal.run_id}:{signal.scenario_id}{seed_suffix}"
    turn_ref = f"{signal.call}#turn{signal.turn}"

    extra: dict[str, Any] = {
        "channel": f"runtime:{signal.signal_type}",
        "root_cause_hint": root_cause_hint,
    }
    if signal.handoff_id:
        extra["handoff_id"] = signal.handoff_id

    payload: dict[str, Any] = {
        "source_type": "system",
        "kind": kind,
        "severity": signal.severity,
        "conversation_id": conversation_id,
        "turn_ref": turn_ref,
        "intent": signal.signal_type,
        "question": question_val,
        "description": signal.description,
        "expected_behavior": signal.expected_behavior,
        "reporter_id": REPORTER_ID,
        "payload": extra,
    }
    if rating is not None:
        payload["rating"] = rating
    return payload


def collect_session_policy_gaps(db_path: Path, session_id: str, turns: tuple) -> None:
    """Record topics left unanswered when a live session closes.

    Store only a fixed question template and the turn reference. Raw messages,
    tool arguments, and customer identifiers never become proposal evidence here.
    """
    questions = {
        "bao_hanh": "Điều kiện bảo hành là gì?",
        "doi_tra": "Điều kiện đổi trả là gì?",
        "van_chuyen": "Chính sách vận chuyển áp dụng thế nào?",
        "thanh_toan": "Có những phương thức thanh toán nào?",
        "cod": "Điều kiện thanh toán khi nhận hàng là gì?",
    }
    unresolved = {}
    for turn in turns:
        response = turn.get("response", {})
        reply = fold(response.get("reply") or "")
        if response.get("status") != "completed":
            continue
        for call in response.get("tool_calls", ()):
            result = call.get("result")
            if call.get("name") != "policy.search" or not isinstance(result, dict):
                continue
            args = call.get("args", {})
            category = category_of(str(args.get("source_query") or args.get("query") or ""))
            if category not in questions:
                continue
            if result.get("status") == "ok" and result.get("items"):
                unresolved.pop(category, None)
            if (not result.get("items") and result.get("status") == "no_result"
                    and any(cue in reply for cue in PB05_DEFERRAL_CUES)):
                unresolved[category] = response.get("turn_id")
    if not unresolved:
        return
    with ImprovementStore(db_path) as store:
        for category, turn_id in unresolved.items():
            record_operator_signal(store, {
                "source_type": "system", "kind": "knowledge_gap",
                "conversation_id": session_id, "turn_ref": turn_id,
                "question": questions[category], "reporter_id": "runtime_policy",
                "description": "Trợ lý đã tra chính sách nhưng chưa có nguồn để trả lời.",
            })


def collect_runtime_feedback(
    *,
    store: ImprovementStore | None = None,
    trace_path: str | Path | None = None,
    run_dir: str | Path | None = None,
    scenarios_dir: str | Path | None = None,
    annotations_path: str | Path | None = None,
    rejections_path: str | Path | None = None,
    simulator_log_path: str | Path | None = None,
    variant: str = "full",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Extract, gate, and (unless ``dry_run=True``) ingest actionable signals into ``store``."""
    if (trace_path is None) == (run_dir is None):
        raise ValueError("Provide exactly one of trace_path or run_dir")

    resolved_scenarios: Path | None = Path(scenarios_dir) if scenarios_dir is not None else None
    trace_entries: list[tuple[int | None, Path]] = []
    auto_sim_log: Path | None = Path(simulator_log_path) if simulator_log_path else None

    if run_dir is not None:
        discovered, auto_sdir, found_sim = _discover_run_traces(Path(run_dir), variant=variant)
        trace_entries.extend(discovered)
        if resolved_scenarios is None:
            resolved_scenarios = auto_sdir
        if auto_sim_log is None:
            auto_sim_log = found_sim
    else:
        t_file = Path(trace_path)  # type: ignore[arg-type]
        if not t_file.is_file():
            raise FileNotFoundError(f"{t_file}: trace file does not exist")
        seed_match = _SEED_DIR_RE.match(t_file.parent.name)
        seed_val = int(seed_match.group(1)) if seed_match else None
        trace_entries.append((seed_val, t_file))

    # Enforce corpus boundary whenever scenarios_dir is supplied or when ingesting into store.
    if not dry_run:
        if store is None:
            raise ValueError("store is required when dry_run=False")
        if resolved_scenarios is None:
            raise ValueError("scenarios_dir is required to verify non-frozen development corpus")
        validate_development_scenarios(resolved_scenarios)
    elif resolved_scenarios is not None:
        validate_development_scenarios(resolved_scenarios)

    all_signals: list[RuntimeSignal] = []
    for seed_val, t_path in trace_entries:
        all_signals.extend(
            extract_signals_from_trace(
                t_path,
                scenarios_dir=resolved_scenarios,
                annotations_path=annotations_path if len(trace_entries) == 1 else None,
                rejections_path=rejections_path if len(trace_entries) == 1 else None,
                simulator_log_path=auto_sim_log,
                seed=seed_val,
            )
        )

    filtered_counts: dict[str, int] = {reason: 0 for reason in FILTER_REASONS}
    for sig in all_signals:
        if not sig.actionable and sig.filtered_reason:
            filtered_counts[sig.filtered_reason] = filtered_counts.get(sig.filtered_reason, 0) + 1

    actionable = [
        sig for sig in all_signals if sig.actionable and sig.exposure == "customer_visible"
    ]

    ingested = 0
    duplicates = 0
    gap_ids: set[str] = set()
    lesson_ids: set[str] = set()

    if not dry_run and store is not None:
        for sig in actionable:
            payload = signal_to_operator_payload(sig)
            result = record_operator_signal(store, payload)
            if result["created"]:
                ingested += 1
            else:
                duplicates += 1
            if result.get("gap") and result["gap"].get("id"):
                gap_ids.add(str(result["gap"]["id"]))
            if result.get("lesson") and result["lesson"].get("id"):
                lesson_ids.add(str(result["lesson"]["id"]))

    return {
        "run_ids": sorted({sig.run_id for sig in all_signals}),
        "traces": [str(p) for _, p in trace_entries],
        "scenarios_dir": str(resolved_scenarios) if resolved_scenarios else None,
        "dry_run": bool(dry_run),
        "total_signals": len(all_signals),
        "actionable_signals": len(actionable),
        "ingested": ingested,
        "duplicates": duplicates,
        "gaps_opened_or_linked": sorted(gap_ids),
        "lessons_opened_or_linked": sorted(lesson_ids),
        "by_signal_type": dict(Counter(sig.signal_type for sig in all_signals)),
        "by_exposure": {
            "customer_visible": sum(1 for s in all_signals if s.exposure == "customer_visible"),
            "guard_blocked": sum(1 for s in all_signals if s.exposure == "guard_blocked"),
        },
        "filtered_by_reason": filtered_counts,
        "false_raise_prevented": sum(filtered_counts.values()),
        "signals": [sig.to_dict() for sig in all_signals],
    }
