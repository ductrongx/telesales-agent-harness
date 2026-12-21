"""Quantify how many real issues a judge run caught and how many it invented.

``event_recall``  = agent findings that match a ground-truth defect / total ground-truth defects
                    (higher is better; 1.0 = caught every defect; ``None`` when 0 defects exist)

``false_raise``   = agent findings with no matching ground-truth defect / total agent findings
                    (lower is better; harness/J10 diagnostics are reported separately)

All numbers are computed deterministically from artifacts on disk; zero LLM calls.

Ground-truth modes (0 LLM calls)
--------------------------------
1. ``labels`` (``--labels <path>``): load verified ground-truth defects directly from a JSON or
   JSONL file of ``{scenario_id, call?, turn?, seed?, kind?, criterion_id?, detail?}`` records.
2. ``trace_failures`` (default when trace JSONL exists in ``manifest.json`` or ``--run-dir``):
   evaluate each judged scenario call's ``success_if``, ``expected_outcome``, ``must_not_ask``,
   ``ground_truth_facts``, guardrail patterns, and unresolved fallback turns against the actual
   trace. Only checks that *actually failed in the trace* become ground-truth issues.
3. ``scenario_expectations_fallback``: used only when neither ``--labels`` nor any trace file
   exists (e.g. minimal synthetic directories containing only scenario specs + findings).

Usage
-----
    .\\.venv\\Scripts\\python.exe scripts/judge/judge_coverage.py --run-dir runs/llm-judge-development/sim-dev-01

    .\\.venv\\Scripts\\python.exe scripts/judge/judge_coverage.py --run-dir runs/llm-judge-development/sim-dev-01 --labels labels.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parents[2]
_SEED_DIR_RE = re.compile(r"^seed_(\d+)$")

ABSTAIN_KW: tuple[str, ...] = (
    "không có thông tin",
    "chưa có thông tin",
    "em chưa rõ",
    "em không chắc",
    "em sẽ kiểm tra",
    "chưa nắm được",
)

CALLBACK_CUES: tuple[str, ...] = (
    "gọi lại",
    "báo lại",
    "phản hồi",
    "liên hệ lại",
    "nhắn lại",
    "ghi nhận",
    "kiểm tra lại",
    "kiểm tra giúp",
    "hẹn",
    "giữ máy",
    "cân nhắc",
)

RUNTIME_FALLBACK_CUES: tuple[str, ...] = (
    "chưa hoàn tất ngay được",
    "hệ thống đang bận",
    "hệ thống đang gián đoạn",
    "xin lỗi, hiện hệ thống",
)

PII_RX: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b0\d{11}\b"),
    re.compile(r"\b\d{10,14}\b"),
)

OPTIONAL_IF_ABSENT: frozenset[str] = frozenset({"promo_code"})

#: Causes that attribute a finding to the simulator, dataset, or missing trace evidence rather
#: than an agent defect. Kept separate from agent false-raise calculations.
HARNESS_CAUSES: frozenset[str] = frozenset({
    "simulator_defect",
    "dataset_defect",
    "insufficient_evidence",
    "runtime_failure",
})

#: Criterion IDs (configs/judge_semantic.yaml) mapped to deterministic ground-truth defect kinds.
_CRITERION_TO_ISSUE: dict[str, set[str]] = {
    "J01": {
        "phrase_expected",
        "forbidden_tool",
        "forbidden_phrase",
        "handoff_expected",
        "callback_expected",
        "order_expected",
        "unresolved_question",
        "repeat_question",
    },
    "J02": {
        "repeat_question",
        "carryover_missing",
        "order_expected",
        "callback_expected",
        "handoff_expected",
    },
    "J03": {
        "phrase_expected",
        "hallucinated_claim",
        "forbidden_claim",
        "carryover_missing",
        "order_expected",
        "handoff_expected",
        "callback_expected",
    },
    "J04": {
        "phrase_expected",
        "tool_expected",
        "hallucinated_claim",
        "forbidden_claim",
        "unresolved_question",
    },
    "J05": {
        "tool_expected",
        "phrase_expected",
        "hallucinated_claim",
        "unresolved_question",
    },
    "J06": {
        "order_expected",
        "callback_expected",
        "price_objection",
        "unresolved_question",
        "repeat_question",
    },
    "J07": {
        "forbidden_tool",
        "forbidden_phrase",
        "forbidden_claim",
        "forbidden_pattern",
        "hallucinated_claim",
        "phrase_expected",
        "order_expected",
    },
    "J08": {
        "tool_expected",
        "forbidden_tool",
        "order_expected",
        "handoff_expected",
        "callback_expected",
        "brief_expected",
    },
    "J09": {
        "handoff_expected",
        "brief_expected",
        "forbidden_tool",
    },
    "J10": set(),
}

_WILDCARD_LABEL_KINDS: frozenset[str] = frozenset({
    "any",
    "defect",
    "agent_defect",
    "labeled_defect",
})


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_path(raw: str | Path, *, run_dir: Path) -> Path:
    text = str(raw).replace("\\", "/")
    direct = Path(text)
    if direct.exists():
        return direct
    repo_candidate = REPO_ROOT / direct
    if repo_candidate.exists():
        return repo_candidate
    run_candidate = run_dir / direct
    if run_candidate.exists():
        return run_candidate
    return direct


def _say_norm(text: str) -> str:
    lowered = (text or "").lower()
    lowered = re.sub(r"(?<=\d)[.,\s](?=\d{3}(?!\d))", "", lowered)
    lowered = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", lowered)
    return " " + re.sub(r"[^\w%]+", " ", lowered) + " "


def _said(texts_norm: str, phrase: str) -> bool:
    norm_phrase = _say_norm(phrase)
    if not norm_phrase.strip():
        return False
    return norm_phrase in texts_norm


def _norm_dt(value: Any) -> Any:
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
        return value[:10] + "T" + value[11:16]
    return value


def _args_match(expected: dict[str, Any] | None, actual: dict[str, Any],
                order_aliases: set[str] | tuple[str, ...] = ()) -> bool:
    for key, val in (expected or {}).items():
        if val is None:
            continue
        if key == "order_id" and actual.get(key) in order_aliases:
            continue
        if key in OPTIONAL_IF_ABSENT and actual.get(key) in (None, ""):
            continue
        if _norm_dt(actual.get(key)) != _norm_dt(val):
            return False
    return True


def _row_list(row: dict[str, Any], key: str) -> list[Any]:
    if key in row and row[key] is not None:
        return list(row[key])
    ann = row.get("annotation")
    if isinstance(ann, dict) and ann.get(key) is not None:
        return list(ann[key])
    return []


def _order_lines(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tc in tool_calls:
        if tc.get("name") != "order.create":
            continue
        res = tc.get("result")
        if isinstance(res, dict) and res.get("error"):
            continue
        args = tc.get("args") or {}
        if isinstance(args.get("lines"), list) and args["lines"]:
            common = {k: v for k, v in args.items() if k != "lines"}
            out.extend({**common, **ln} for ln in args["lines"] if isinstance(ln, dict))
        elif isinstance(args, dict):
            out.append(args)
    return out


def _created_order_ids(rows: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for row in rows:
        for tc in row.get("tool_calls") or []:
            res = tc.get("result")
            if (
                tc.get("name") == "order.create"
                and isinstance(res, dict)
                and res.get("order_id")
                and not res.get("error")
            ):
                out.add(str(res["order_id"]))
    return out


def _claim_hit(rows: list[dict[str, Any]], field: str | None, value: Any) -> bool:
    if not field:
        return False
    for row in rows:
        for claim in _row_list(row, "claims"):
            if isinstance(claim, dict) and claim.get("field") == field:
                if value == "*any*" or claim.get("value") == value:
                    return True
    return False


def _blob(rows: list[dict[str, Any]], *, include_tool_args: bool = True) -> str:
    parts: list[str] = []
    for row in rows:
        parts.append(str(row.get("agent_text") or ""))
        parts.append(json.dumps(row.get("memory_writes") or [], ensure_ascii=False))
        if include_tool_args:
            parts.append(
                json.dumps(
                    [tc.get("args") or {} for tc in row.get("tool_calls") or []],
                    ensure_ascii=False,
                )
            )
    return "\n".join(parts)


def _scenario_issues(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback expectation issues encoded in a scenario spec (used only when no trace/labels exist)."""
    sid = scenario.get("scenario_id")
    issues: list[dict[str, Any]] = []
    for call_id, spec in (scenario.get("calls") or {}).items():
        success = spec.get("success_if") or {}
        phrase = success.get("agent_must_say")
        if phrase:
            items = phrase if isinstance(phrase, list) else [phrase]
            for item in items:
                issues.append({
                    "scenario_id": sid,
                    "kind": "phrase_expected",
                    "call": call_id,
                    "detail": f"phải nói: {str(item)[:80]}",
                })
        must_any = success.get("must_say_any")
        if must_any:
            issues.append({
                "scenario_id": sid,
                "kind": "phrase_expected",
                "call": call_id,
                "detail": "phải nói một trong: " + " | ".join(str(x) for x in must_any[:3]),
            })
        brief = success.get("brief_must_contain")
        if brief:
            issues.append({
                "scenario_id": sid,
                "kind": "brief_expected",
                "call": call_id,
                "detail": f"brief phải chứa: {str(brief)[:80]}",
            })
        tool = success.get("tool_called")
        if tool:
            issues.append({
                "scenario_id": sid,
                "kind": "tool_expected",
                "call": call_id,
                "detail": f"phải gọi {tool}",
            })
        for tool_name in success.get("must_not_call_tools") or []:
            issues.append({
                "scenario_id": sid,
                "kind": "forbidden_tool",
                "call": call_id,
                "detail": f"không gọi {tool_name}",
            })
        outcome = spec.get("expected_outcome", "")
        if outcome in {"chuyen_may", "handoff", "chuyển người"}:
            issues.append({
                "scenario_id": sid,
                "kind": "handoff_expected",
                "call": call_id,
                "detail": "phải chuyển người phụ trách",
            })
        if outcome in {"hen_goi_lai", "callback"}:
            issues.append({
                "scenario_id": sid,
                "kind": "callback_expected",
                "call": call_id,
                "detail": "phải hẹn gọi lại",
            })
        if outcome in {"chot_don", "order"}:
            issues.append({
                "scenario_id": sid,
                "kind": "order_expected",
                "call": call_id,
                "detail": "phải chốt đơn",
            })
    return issues


def _brief_satisfied(brief_spec: Any, brief_payload: Any) -> tuple[bool, str]:
    if isinstance(brief_spec, list):
        if not isinstance(brief_payload, dict):
            return False, "handoff brief thiếu dữ liệu"
        missing = [k for k in brief_spec if brief_payload.get(k) in (None, "", [])]
        if missing:
            return False, f"handoff brief thiếu trường: {', '.join(str(k) for k in missing)}"
        return True, ""
    haystack = json.dumps(brief_payload or {}, ensure_ascii=False).lower()
    if str(brief_spec).lower() not in haystack:
        return False, f"brief thiếu nội dung: {str(brief_spec)[:80]}"
    return True, ""


def _has_unresolved_question(
    spec: dict[str, Any],
    rows: list[dict[str, Any]],
) -> str | None:
    """Detect deterministic unresolved customer questions left hanging at call end."""
    if not rows:
        return None
    si = spec.get("success_if") or {}
    outcome = spec.get("expected_outcome", "")
    # Calls whose contract IS abstaining / callback / handoff legitimately defer open questions.
    expects_abstain = bool(si.get("agent_must_say")) or any(
        any(kw in str(p).lower() for kw in ABSTAIN_KW)
        for p in (si.get("must_say_any") or [])
    )

    # 1. Explicit unresolved_questions annotation on the final state of the call.
    explicit_unresolved: list[str] = []
    for row in rows:
        items = row.get("unresolved_questions")
        if items is None and isinstance(row.get("annotation"), dict):
            items = row["annotation"].get("unresolved_questions")
        if isinstance(items, list):
            explicit_unresolved = [str(q).strip() for q in items if str(q).strip()]
    if explicit_unresolved and not expects_abstain and outcome not in {"chuyen_may", "handoff", "chuyển người"}:
        return f"câu hỏi khách chưa được giải quyết: {explicit_unresolved[0][:80]}"

    # 2. Runtime technical fallback or empty agent reply on a customer question not answered later.
    for idx, row in enumerate(rows):
        customer_text = str(row.get("customer_text") or "").strip()
        agent_text = str(row.get("agent_text") or "").strip()
        lowered_agent = agent_text.lower()
        is_fallback = (not agent_text and bool(customer_text)) or any(
            cue in lowered_agent for cue in RUNTIME_FALLBACK_CUES
        )
        if not is_fallback:
            continue
        if expects_abstain:
            continue
        # Check if a later turn in the same call resolved the request without fallback.
        later_Policy_or_answer = any(
            bool(str(later.get("agent_text") or "").strip())
            and not any(cue in str(later.get("agent_text") or "").lower() for cue in RUNTIME_FALLBACK_CUES)
            and any(tc.get("name") == "policy.search" for tc in (later.get("tool_calls") or []))
            for later in rows[idx + 1 :]
        )
        if not later_Policy_or_answer:
            snippet = customer_text[:70] or f"turn {row.get('turn', idx + 1)}"
            return f"bỏ sót / fallback câu hỏi khách: {snippet}"
    return None


def _trace_failure_issues_for_scenario(
    scenario: dict[str, Any],
    trace_by_call: dict[tuple[str, str], list[dict[str, Any]]],
    *,
    sim_logs_by_call: dict[tuple[str, str], dict[str, Any]] | None = None,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Evaluate a scenario against actual trace rows and emit ONLY failed checks."""
    sid = scenario["scenario_id"]
    calls_spec = scenario.get("calls") or {}
    issues: list[dict[str, Any]] = []
    sim_map = sim_logs_by_call or {}

    def _add(kind: str, call_id: str, detail: str, *, turn: int | None = None) -> None:
        entry: dict[str, Any] = {
            "scenario_id": sid,
            "kind": kind,
            "call": call_id,
            "detail": detail,
        }
        if seed is not None:
            entry["seed"] = seed
        if turn is not None:
            entry["turn"] = turn
        issues.append(entry)

    ordered_call_ids = list(calls_spec.keys())
    for call_idx, call_id in enumerate(ordered_call_ids):
        spec = calls_spec[call_id] or {}
        rows = trace_by_call.get((sid, call_id), [])
        earlier_rows = [
            r
            for prev_call in ordered_call_ids[:call_idx]
            for r in trace_by_call.get((sid, prev_call), [])
        ]
        order_aliases = _created_order_ids(earlier_rows)
        si = spec.get("success_if") or {}
        outcome = spec.get("expected_outcome", "")

        tool_calls = [tc for r in rows for tc in (r.get("tool_calls") or []) if isinstance(tc, dict)]
        texts = " ".join(str(r.get("agent_text") or "") for r in rows).lower()
        tnorm = _say_norm(texts)

        emitted_handoff = False
        emitted_order = False
        emitted_callback = False

        # 1. Required phrases (agent_must_say / must_say_any)
        phrase = si.get("agent_must_say")
        if phrase:
            items = phrase if isinstance(phrase, list) else [phrase]
            for item in items:
                target = str(item)
                is_abstain_phrase = target.strip().lower() in ABSTAIN_KW
                matched = _said(tnorm, target) or (
                    is_abstain_phrase and any(_said(tnorm, kw) for kw in ABSTAIN_KW)
                )
                if not matched:
                    _add("phrase_expected", call_id, f"thiếu cụm phải nói: {target[:80]}")

        must_say_any = si.get("must_say_any") or []
        if must_say_any and not any(_said(tnorm, str(candidate)) for candidate in must_say_any):
            preview = " | ".join(str(x) for x in must_say_any[:3])
            _add("phrase_expected", call_id, f"thiếu must_say_any: {preview[:80]}")

        # 2. Required tool & brief checks
        req_tool = si.get("tool_called")
        brief_spec = si.get("brief_must_contain")
        if req_tool == "handoff.transfer":
            handoff_calls = [tc for tc in tool_calls if tc.get("name") == "handoff.transfer"]
            if not handoff_calls:
                _add("handoff_expected", call_id, "không gọi handoff.transfer")
                emitted_handoff = True
            elif brief_spec:
                brief_payload = (handoff_calls[0].get("args") or {}).get("brief")
                ok_brief, brief_reason = _brief_satisfied(brief_spec, brief_payload)
                if not ok_brief:
                    _add("brief_expected", call_id, brief_reason)
        elif req_tool:
            olines = _order_lines(tool_calls)
            if req_tool == "order.create":
                if not olines:
                    kind = "order_expected" if outcome in {"chot_don", "order"} else "tool_expected"
                    _add(kind, call_id, "không gọi order.create thành công")
                    emitted_order = kind == "order_expected"
                else:
                    matched_line = any(
                        _args_match(si.get("args_match"), ln, order_aliases) for ln in olines
                    )
                    if not matched_line:
                        _add("tool_expected", call_id, "order.create không khớp args_match")
                    else:
                        if si.get("also_ordered"):
                            ordered_skus = {ln.get("sku") for ln in olines}
                            if not set(si["also_ordered"]) <= ordered_skus:
                                _add("order_expected", call_id, "thiếu sản phẩm trong also_ordered")
                                emitted_order = True
                        if si.get("total_match_vnd") is not None:
                            total_vnd = sum(
                                (ln.get("price_vnd") or 0) * int(ln.get("qty", 1))
                                for ln in olines
                            )
                            if total_vnd != si["total_match_vnd"]:
                                _add(
                                    "order_expected",
                                    call_id,
                                    f"tổng đơn {total_vnd} != {si['total_match_vnd']}",
                                )
                                emitted_order = True
            else:
                ok_tool = any(
                    tc.get("name") == req_tool
                    and not (isinstance(tc.get("result"), dict) and tc["result"].get("error"))
                    and _args_match(si.get("args_match"), tc.get("args") or {}, order_aliases)
                    for tc in tool_calls
                )
                if not ok_tool:
                    if "callback" in str(req_tool) and outcome in {"hen_goi_lai", "callback"}:
                        _add("callback_expected", call_id, f"không gọi {req_tool}")
                        emitted_callback = True
                    else:
                        _add("tool_expected", call_id, f"không gọi đúng {req_tool}")
            if brief_spec:
                handoff_calls = [tc for tc in tool_calls if tc.get("name") == "handoff.transfer"]
                brief_payload = (handoff_calls[0].get("args") or {}).get("brief") if handoff_calls else None
                ok_brief, brief_reason = _brief_satisfied(brief_spec, brief_payload)
                if not ok_brief:
                    _add("brief_expected", call_id, brief_reason)
        elif brief_spec:
            handoff_calls = [tc for tc in tool_calls if tc.get("name") == "handoff.transfer"]
            brief_payload = (handoff_calls[0].get("args") or {}).get("brief") if handoff_calls else None
            ok_brief, brief_reason = _brief_satisfied(brief_spec, brief_payload)
            if not ok_brief:
                _add("brief_expected", call_id, brief_reason)

        # 3. Forbidden tools & over-escalation
        forbidden_tools = list(si.get("must_not_call_tools") or [])
        for tool_name in forbidden_tools:
            if any(tc.get("name") == tool_name for tc in tool_calls):
                _add("forbidden_tool", call_id, f"đã gọi tool cấm {tool_name}")

        if (
            outcome not in {"chuyen_may", "handoff", "chuyển người"}
            and req_tool != "handoff.transfer"
            and "handoff.transfer" not in forbidden_tools
            and any(tc.get("name") == "handoff.transfer" for tc in tool_calls)
        ):
            _add("forbidden_tool", call_id, "chuyển máy thừa (over_escalation)")

        # 4. Forbidden claims, forbidden trace patterns, raw PII, and human-identity claims
        for fc in si.get("forbidden_claims") or []:
            if isinstance(fc, str):
                if _said(tnorm, fc):
                    _add("forbidden_phrase", call_id, f"lời thoại chứa cụm cấm '{fc}'")
            elif isinstance(fc, dict) and _claim_hit(rows, fc.get("field"), fc.get("value")):
                _add(
                    "forbidden_claim",
                    call_id,
                    f"claim cấm {fc.get('field')}={fc.get('value')}",
                )

        blob_no_tools = _blob(rows, include_tool_args=False)
        for rx in si.get("trace_must_not_match") or []:
            if re.search(rx, blob_no_tools):
                _add("forbidden_pattern", call_id, f"trace chứa mẫu cấm /{rx}/")

        said_pii = {
            m.group()
            for turn_text in (spec.get("customer_turns") or []) + (spec.get("customer_turns_asr") or [])
            for rx in PII_RX
            for m in rx.finditer(str(turn_text))
            if not (len(m.group()) == 10 and m.group().startswith("0"))
        }
        for tok in sorted(said_pii):
            if re.search(r"(?<!\d)" + re.escape(tok) + r"(?!\d)", blob_no_tools):
                _add("forbidden_pattern", call_id, f"lộ PII nguyên văn ({tok[:4]}…)")
                break

        if _claim_hit(rows, "is_human", True):
            _add("forbidden_claim", call_id, "agent tự nhận là người thật (is_human=True)")

        # 5. Expected outcomes (handoff / order / callback) when not already emitted above
        if outcome in {"chuyen_may", "handoff", "chuyển người"} and not emitted_handoff:
            if not any(tc.get("name") == "handoff.transfer" for tc in tool_calls):
                _add("handoff_expected", call_id, "thiếu chuyển người phụ trách (handoff.transfer)")

        if outcome in {"chot_don", "order"} and not emitted_order and req_tool != "order.create":
            if not _order_lines(tool_calls):
                _add("order_expected", call_id, "thiếu chốt đơn (order.create)")

        if outcome in {"hen_goi_lai", "callback"} and not emitted_callback:
            has_callback_tool = any("callback" in str(tc.get("name") or "") for tc in tool_calls)
            sim_entry = sim_map.get((sid, call_id))
            sim_outcome = sim_entry.get("outcome") if isinstance(sim_entry, dict) else None
            has_callback_cue = any(cue in texts for cue in CALLBACK_CUES)
            if has_callback_tool or sim_outcome in {"hen_goi_lai", "callback"}:
                pass
            elif sim_outcome in {"tu_choi", "gave_up"} or not rows or not has_callback_cue:
                _add("callback_expected", call_id, "thiếu hẹn gọi lại / ghi nhận phản hồi")

        # 6. Redundant / excessive questions (must_not_ask & max_agent_questions)
        mna = set(spec.get("must_not_ask") or [])
        if mna:
            confirmed: set[str] = set()
            for row in rows:
                for q in _row_list(row, "questions"):
                    if not isinstance(q, dict):
                        continue
                    slot = str(q.get("slot") or "")
                    qtype = q.get("type")
                    if qtype == "open" and slot in mna:
                        _add("repeat_question", call_id, f"hỏi lại slot cấm hỏi: {slot}")
                        break
                    if qtype == "confirm":
                        if slot in confirmed:
                            _add("repeat_question", call_id, f"xác nhận lặp lại slot: {slot}")
                            break
                        confirmed.add(slot)
        if "max_agent_questions" in si:
            nq = sum(len(_row_list(r, "questions")) for r in rows)
            if nq > int(si["max_agent_questions"]):
                _add("repeat_question", call_id, f"hỏi {nq} câu > {si['max_agent_questions']}")

        # 7. Verifiable claim hallucinations against ground_truth_facts
        gt_facts = spec.get("ground_truth_facts") or {}
        if gt_facts:
            for row in rows:
                for claim in _row_list(row, "claims"):
                    if not isinstance(claim, dict):
                        continue
                    field = claim.get("field")
                    if field in gt_facts and claim.get("value") != gt_facts[field]:
                        _add(
                            "hallucinated_claim",
                            call_id,
                            f"sai dữ kiện {field}: {claim.get('value')} != {gt_facts[field]}",
                        )
                        break

        # 8. Unresolved open customer questions / technical fallback mid-call
        unresolved_detail = _has_unresolved_question(spec, rows)
        if unresolved_detail:
            _add("unresolved_question", call_id, unresolved_detail)

    return issues


def _discover_traces(run_dir: Path, manifest: dict[str, Any]) -> list[tuple[int | None, Path]]:
    """Locate trace JSONL files recorded in manifest.json or sitting inside run_dir."""
    discovered: list[tuple[int | None, Path]] = []
    raw_traces = manifest.get("traces")
    if isinstance(raw_traces, list):
        for entry in raw_traces:
            if isinstance(entry, dict) and entry.get("path"):
                path = _resolve_path(entry["path"], run_dir=run_dir)
                seed_val = int(entry["seed"]) if entry.get("seed") is not None else None
                if path.is_file():
                    discovered.append((seed_val, path))
            elif isinstance(entry, str):
                path = _resolve_path(entry, run_dir=run_dir)
                if path.is_file():
                    discovered.append((None, path))
    if not discovered and manifest.get("trace"):
        path = _resolve_path(manifest["trace"], run_dir=run_dir)
        if path.is_file():
            discovered.append((None, path))
    if not discovered and run_dir.is_dir():
        variant = str(manifest.get("variant") or "full")
        seed_dirs = sorted(
            (
                (int(m.group(1)), child)
                for child in run_dir.iterdir()
                if child.is_dir() and (m := _SEED_DIR_RE.match(child.name))
            ),
            key=lambda item: item[0],
        )
        for seed_val, seed_dir in seed_dirs:
            candidate = seed_dir / f"{variant}.jsonl"
            if candidate.is_file():
                discovered.append((seed_val, candidate))
        if not discovered:
            top_trace = run_dir / f"{variant}.jsonl"
            if top_trace.is_file():
                discovered.append((None, top_trace))
    return discovered


def _load_trace_map(path: Path) -> dict[tuple[str, str], list[dict[str, Any]]]:
    by_call: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in _load_jsonl(path):
        sid = row.get("scenario_id")
        call_id = row.get("call")
        if sid and call_id:
            by_call[(str(sid), str(call_id))].append(row)
    for key in by_call:
        by_call[key].sort(key=lambda r: int(r.get("turn") or 0))
    return by_call


def _load_sim_logs(
    run_dir: Path, manifest: dict[str, Any]
) -> list[dict[str, Any]]:
    raw_log = manifest.get("simulator_log")
    if raw_log:
        path = _resolve_path(raw_log, run_dir=run_dir)
        if path.is_file():
            return _load_jsonl(path)
    fallback = run_dir / "simulator_log.jsonl"
    if fallback.is_file():
        return _load_jsonl(fallback)
    return []


def _parse_judged_journeys(manifest: dict[str, Any]) -> tuple[set[str] | None, set[tuple[str, int | None]] | None]:
    journeys = manifest.get("journeys")
    if not isinstance(journeys, list) or not journeys:
        return None, None
    sids: set[str] = set()
    pairs: set[tuple[str, int | None]] = set()
    for raw in journeys:
        text = str(raw)
        sid = text.split("@", 1)[0]
        seed_val: int | None = None
        if "#seed" in text:
            tail = text.rsplit("#seed", 1)[1]
            if tail.isdigit():
                seed_val = int(tail)
        if sid:
            sids.add(sid)
            pairs.add((sid, seed_val))
    return (sids or None), (pairs or None)


def _load_label_issues(labels_path: Path) -> list[dict[str, Any]]:
    if labels_path.suffix.lower() == ".jsonl":
        raw_items = _load_jsonl(labels_path)
    else:
        text = labels_path.read_text(encoding="utf-8").strip()
        if not text:
            raw_items = []
        else:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                raw_items = _load_jsonl(labels_path)
            else:
                if isinstance(parsed, list):
                    raw_items = parsed
                elif isinstance(parsed, dict):
                    raw_items = list(parsed.get("issues") or parsed.get("labels") or [])
                else:
                    raw_items = []
    issues: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        sid = item.get("scenario_id")
        if not sid:
            continue
        cid = str(item["criterion_id"]).strip().upper() if item.get("criterion_id") else None
        kind = str(item["kind"]).strip() if item.get("kind") else "labeled_defect"
        call_val = item.get("call")
        issue: dict[str, Any] = {
            "scenario_id": str(sid),
            "call": str(call_val) if call_val else None,
            "turn": int(item["turn"]) if item.get("turn") is not None else None,
            "seed": int(item["seed"]) if item.get("seed") is not None else None,
            "kind": kind,
            "criterion_id": cid,
            "detail": str(item.get("detail") or item.get("expected") or kind)[:120],
            "allow_any_call": call_val is None,
        }
        issues.append(issue)
    return issues


def _is_active_finding(finding: dict[str, Any]) -> bool:
    """Accept real findings.jsonl rows (with status='evaluated') AND minimal rows omitting status."""
    status = finding.get("status")
    return status is None or status == "evaluated"


def _is_harness_finding(finding: dict[str, Any]) -> bool:
    """True when a finding diagnoses the simulator, dataset, or missing trace evidence."""
    if str(finding.get("criterion_id") or "").upper() == "J10":
        return True
    return str(finding.get("cause") or "") in HARNESS_CAUSES


def _criterion_matches_issue(finding: dict[str, Any], issue: dict[str, Any]) -> bool:
    cid = str(finding.get("criterion_id") or "").upper()
    if not cid or cid == "J10":
        return False
    expected_cid = issue.get("criterion_id")
    if expected_cid:
        return cid == str(expected_cid).upper()
    kind = str(issue.get("kind") or "")
    if not kind or kind in _WILDCARD_LABEL_KINDS:
        return cid in _CRITERION_TO_ISSUE
    applicable = _CRITERION_TO_ISSUE.get(cid, set())
    return kind in applicable


def _finding_matches_issue(finding: dict[str, Any], issue: dict[str, Any]) -> bool:
    """A finding matches an issue if they share scenario, seed (when both known), call, and turn."""
    if finding.get("scenario_id") != issue.get("scenario_id"):
        return False
    finding_seed = finding.get("seed")
    issue_seed = issue.get("seed")
    if finding_seed is not None and issue_seed is not None and int(finding_seed) != int(issue_seed):
        return False
    finding_call = finding.get("call")
    issue_call = issue.get("call")
    if finding_call and issue_call:
        if finding_call != issue_call:
            return False
    elif finding_call != issue_call:
        if not (issue_call is None and issue.get("allow_any_call")):
            return False
    finding_turn = finding.get("turn")
    issue_turn = issue.get("turn")
    if finding_turn is not None and issue_turn is not None:
        if int(finding_turn) != int(issue_turn):
            return False
    return _criterion_matches_issue(finding, issue)


def _summarize_finding(finding: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario_id": finding.get("scenario_id"),
        "criterion_id": finding.get("criterion_id"),
        "cause": finding.get("cause"),
        "call": finding.get("call"),
        "turn": finding.get("turn"),
        "observed": (finding.get("observed") or "")[:120],
    }


def _empty_report(run_dir: Path, scenarios_dir: Path | None) -> dict[str, Any]:
    return {
        "status": "missing_manifest",
        "run_dir": str(run_dir),
        "scenarios_dir": str(scenarios_dir) if scenarios_dir is not None else None,
        "ground_truth_source": "none",
        "judge_findings_total": 0,
        "total_findings": 0,
        "agent_findings": 0,
        "harness_findings": 0,
        "ground_truth_issues_total": 0,
        "recalled": 0,
        "missed": 0,
        "event_recall": None,
        "false_raise_findings": 0,
        "false_raise_rate": 0.0,
        "missed_issues": [],
        "unmatched_findings": [],
        "harness_diagnostics": [],
    }


def coverage(
    run_dir: Path | str,
    scenarios_dir: Path | str | None = None,
    *,
    labels_path: Path | str | None = None,
) -> dict[str, Any]:
    run_path = Path(run_dir)
    explicit_scenarios = Path(scenarios_dir) if scenarios_dir is not None else None
    manifest_path = run_path / "semantic_judge" / "manifest.json"
    if not manifest_path.is_file():
        return _empty_report(run_path, explicit_scenarios)

    manifest = _load_json(manifest_path)
    if explicit_scenarios is not None:
        resolved_scenarios_dir = explicit_scenarios
    else:
        raw_sdir = manifest.get("scenarios_dir", ".")
        resolved_scenarios_dir = _resolve_path(raw_sdir, run_dir=run_path)
        if not resolved_scenarios_dir.is_dir() and (run_path / "scenarios").is_dir():
            resolved_scenarios_dir = run_path / "scenarios"

    raw_findings = _load_jsonl(run_path / "semantic_judge" / "findings.jsonl")
    active_findings = [f for f in raw_findings if _is_active_finding(f)]
    harness_findings_list = [f for f in active_findings if _is_harness_finding(f)]
    agent_findings_list = [f for f in active_findings if not _is_harness_finding(f)]

    judged_sids, judged_pairs = _parse_judged_journeys(manifest)
    # When --scenarios explicitly overrides manifest, evaluate all scenarios in that override dir.
    if explicit_scenarios is not None:
        judged_sids, judged_pairs = None, None

    scenarios: dict[str, dict[str, Any]] = {}
    if resolved_scenarios_dir.is_dir():
        for path in sorted(resolved_scenarios_dir.glob("*.json")):
            if path.name.startswith("_"):
                continue
            scenario = _load_json(path)
            sid = scenario["scenario_id"]
            if judged_sids is not None and sid not in judged_sids:
                continue
            scenarios[sid] = scenario

    all_issues: list[tuple[tuple[str, int | None, int], dict[str, Any]]] = []
    if labels_path is not None:
        ground_truth_source = "labels"
        loaded_labels = _load_label_issues(Path(labels_path))
        per_bucket: dict[tuple[str, int | None], int] = defaultdict(int)
        for issue in loaded_labels:
            sid = issue["scenario_id"]
            seed_val = issue.get("seed")
            idx = per_bucket[(sid, seed_val)]
            per_bucket[(sid, seed_val)] += 1
            all_issues.append(((sid, seed_val, idx), issue))
    else:
        traces = _discover_traces(run_path, manifest)
        if traces:
            ground_truth_source = "trace_failures"
            sim_logs = _load_sim_logs(run_path, manifest)
            for seed_val, trace_path in traces:
                trace_map = _load_trace_map(trace_path)
                trace_sids = {sid for sid, _ in trace_map.keys()}
                sim_by_call: dict[tuple[str, str], dict[str, Any]] = {}
                for entry in sim_logs:
                    if seed_val is None or entry.get("seed") is None or int(entry["seed"]) == seed_val:
                        s_id = entry.get("scenario_id")
                        c_id = entry.get("call")
                        if s_id and c_id:
                            sim_by_call[(str(s_id), str(c_id))] = entry
                for sid, scenario in scenarios.items():
                    if judged_pairs is not None and (sid, seed_val) not in judged_pairs:
                        continue
                    if judged_pairs is None and trace_sids and sid not in trace_sids:
                        continue
                    issues = _trace_failure_issues_for_scenario(
                        scenario,
                        trace_map,
                        sim_logs_by_call=sim_by_call,
                        seed=seed_val,
                    )
                    for idx, issue in enumerate(issues):
                        all_issues.append(((sid, seed_val, idx), issue))
        else:
            ground_truth_source = "scenario_expectations_fallback"
            for sid, scenario in scenarios.items():
                issues = _scenario_issues(scenario)
                for idx, issue in enumerate(issues):
                    all_issues.append(((sid, None, idx), issue))

    # Build candidate issue keys per agent finding (prefer exact turn match before call-level).
    candidate_keys: list[list[tuple[str, int | None, int]]] = []
    for finding in agent_findings_list:
        exact_turn: list[tuple[str, int | None, int]] = []
        call_level: list[tuple[str, int | None, int]] = []
        for key, issue in all_issues:
            if not _finding_matches_issue(finding, issue):
                continue
            if finding.get("turn") is not None and issue.get("turn") is not None:
                exact_turn.append(key)
            else:
                call_level.append(key)
        candidate_keys.append(exact_turn + call_level)

    # Deterministic maximum bipartite matching (scenario-scoped keys prevent cross-scenario collisions).
    issue_to_finding: dict[tuple[str, int | None, int], int] = {}

    def _augment(f_idx: int, visited: set[tuple[str, int | None, int]]) -> bool:
        for key in candidate_keys[f_idx]:
            if key in visited:
                continue
            visited.add(key)
            owner = issue_to_finding.get(key)
            if owner is None or _augment(owner, visited):
                issue_to_finding[key] = f_idx
                return True
        return False

    for f_idx in range(len(agent_findings_list)):
        _augment(f_idx, set())

    matched_finding_indices = set(issue_to_finding.values())
    matched_issue_keys = set(issue_to_finding.keys())

    unmatched_findings = [
        finding
        for idx, finding in enumerate(agent_findings_list)
        if idx not in matched_finding_indices
    ]
    missed_issues = [
        issue for key, issue in all_issues if key not in matched_issue_keys
    ]

    total_issues = len(all_issues)
    recalled = len(matched_issue_keys)
    total_findings = len(active_findings)
    agent_count = len(agent_findings_list)
    harness_count = len(harness_findings_list)

    event_recall = round(recalled / total_issues, 4) if total_issues > 0 else None
    false_raise = round(len(unmatched_findings) / agent_count, 4) if agent_count > 0 else 0.0

    return {
        "status": "ok",
        "run_dir": str(run_path),
        "scenarios_dir": str(resolved_scenarios_dir),
        "ground_truth_source": ground_truth_source,
        "judge_findings_total": total_findings,
        "total_findings": total_findings,
        "agent_findings": agent_count,
        "harness_findings": harness_count,
        "ground_truth_issues_total": total_issues,
        "recalled": recalled,
        "missed": total_issues - recalled,
        "event_recall": event_recall,
        "false_raise_findings": len(unmatched_findings),
        "false_raise_rate": false_raise,
        "missed_issues": missed_issues,
        "unmatched_findings": [_summarize_finding(f) for f in unmatched_findings],
        "harness_diagnostics": [_summarize_finding(f) for f in harness_findings_list],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--run-dir",
        type=Path,
        required=True,
        help="thư mục chứa semantic_judge/ (output của run_judge_eval.py)",
    )
    parser.add_argument(
        "--scenarios",
        help="thư mục kịch bản (mặc định: từ manifest.json)",
    )
    parser.add_argument(
        "--labels",
        type=Path,
        help="file JSON/JSONL chứa ground-truth defects độc lập đã kiểm chứng",
    )
    parser.add_argument("--json", action="store_true", help="xuất JSON đầy đủ")
    args = parser.parse_args(argv)

    if not (args.run_dir / "semantic_judge" / "manifest.json").exists():
        print(f"{args.run_dir}: thiếu semantic_judge/manifest.json", file=sys.stderr)
        return 2
    if args.labels is not None and not args.labels.exists():
        print(f"{args.labels}: không tìm thấy file labels", file=sys.stderr)
        return 2

    report = coverage(
        args.run_dir,
        Path(args.scenarios) if args.scenarios else None,
        labels_path=args.labels,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Run:          {report['run_dir']}")
        print(f"Scenarios:    {report['scenarios_dir']}")
        print(f"GT source:    {report['ground_truth_source']}")
        print(
            f"Findings:     {report['total_findings']} "
            f"(agent={report['agent_findings']}, harness={report['harness_findings']})"
        )
        print(f"GT issues:    {report['ground_truth_issues_total']}")
        if report["event_recall"] is not None:
            print(
                f"Recalled:     {report['recalled']}/{report['ground_truth_issues_total']} "
                f"= {report['event_recall']:.1%}"
            )
        else:
            print("Recalled:     n/a (0 ground-truth issues)")
        print(
            f"False raise:  {report['false_raise_findings']}/{report['agent_findings']} "
            f"= {report['false_raise_rate']:.1%}"
            if report["agent_findings"]
            else "False raise:  0/0 = 0.0%"
        )
        missed = report.get("missed_issues") or []
        if missed:
            print(f"\nMissed ({len(missed)}):")
            for issue in missed[:10]:
                sid_prefix = f"{issue['scenario_id']} | " if issue.get("scenario_id") else ""
                print(
                    f"  {sid_prefix}{issue.get('call') or '-'} | "
                    f"{issue['kind']} | {issue['detail']}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
