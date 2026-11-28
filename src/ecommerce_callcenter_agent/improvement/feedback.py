"""Evidence-backed adapters from BTC traces and the existing reference scorer."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from ecommerce_callcenter_agent.improvement.models import FeedbackEvent
from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, now_iso


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _event_id(source: str, run: str, scenario: str, call: str, signal: str) -> tuple[str, str]:
    key = "|".join((source, run, scenario, call, signal))
    return "fb_" + hashlib.sha256(key.encode()).hexdigest()[:20], key


def load_trace(path: str | Path) -> tuple[list[dict], dict[tuple[str, str], list[dict]]]:
    raw = Path(path).read_bytes()
    rows = []
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        required = ("run_id", "config", "scenario_id", "call", "turn", "tool_calls")
        if any(key not in row for key in required):
            raise ValueError(f"Trace line {number} is missing BTC evidence fields")
        rows.append(row)
        grouped[(row["scenario_id"], row["call"])].append(row)
    if not rows:
        raise ValueError("Trace contains no rows")
    return rows, grouped


def ingest_feedback(store: ImprovementStore, trace_path: str | Path,
                    scenarios_path: str | Path, report_path: str | Path,
                    *, run_id: str | None = None,
                    synthetic_authorized: bool = False,
                    require_opt_in: bool = False) -> dict:
    """Ingest business outcomes and per-call grades without changing scorer formulas."""
    trace_path, scenarios_path, report_path = map(Path, (trace_path, scenarios_path, report_path))
    if not all(path.is_file() for path in (trace_path, report_path)) or not scenarios_path.is_dir():
        raise ValueError("Trace, evaluator report, and scenario directory must exist")
    if require_opt_in:
        from ecommerce_callcenter_agent.improvement.governance import check_synthetic_opt_in

        check_synthetic_opt_in(
            synthetic_authorized=synthetic_authorized,
            scenarios_dir=scenarios_path,
        )
    else:
        validate_development_scenarios(scenarios_path)
    from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation
    trace_errors = validate_evaluation(scenarios_path, trace_path, config="full")
    if trace_errors:
        raise ValueError("BTC trace validation failed: " + "; ".join(trace_errors[:5]))
    _, calls = load_trace(trace_path)
    trace_run_ids = {row["run_id"] for rows in calls.values() for row in rows}
    if run_id is not None and trace_run_ids != {run_id}:
        raise ValueError("Requested run id does not exactly match the trace")
    scenarios = {}
    for file in sorted(scenarios_path.glob("*.json")):
        if not file.name.startswith("_"):
            scenario = json.loads(file.read_text(encoding="utf-8"))
            scenarios[scenario["scenario_id"]] = scenario
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    if not report.get("system") or not isinstance(report.get("n_scenarios"), int):
        raise ValueError("Evaluator report is missing the reference evaluator output")
    if report["n_scenarios"] != len(scenarios):
        raise ValueError("Evaluator report scenario count does not match the supplied scenario set")
    # The reference scorer's per-call predicate is the evaluator adapter. It is reused as-is.
    from evals.reference_eval import (
        check_call, evaluate, load_scenarios as load_scored_scenarios,
        load_trace as load_scored_trace,
    )
    scored_system = evaluate(load_scored_scenarios(str(scenarios_path)),
                             load_scored_trace(str(trace_path)))
    if report["system"] != scored_system:
        raise ValueError("Evaluator report does not match the supplied trace and scenario set")

    inserted = {"call_outcome": 0, "auto_eval": 0, "duplicates": 0}
    report_hash = _digest(report_bytes)
    report_ref = str(report_path.resolve())
    for (scenario_id, call), rows in sorted(calls.items()):
        rows.sort(key=lambda row: row["turn"])
        run_ids = {row["run_id"] for row in rows}
        configs = {row["config"] for row in rows}
        if len(run_ids) != 1 or len(configs) != 1:
            raise ValueError(f"Inconsistent trace provenance for {scenario_id}/{call}")
        run_id = next(iter(run_ids))
        orders = [
            (row, tc) for row in rows for tc in row.get("tool_calls", [])
            if tc.get("name") == "order.create"
        ]
        callbacks = [
            (row, tc) for row in rows for tc in row.get("tool_calls", [])
            if tc.get("name") == "schedule.callback"
        ]
        outcomes = []
        for row, tool in orders:
            result = tool.get("result")
            if isinstance(result, dict) and result.get("error"):
                value = "failed"
            elif (isinstance(result, dict) and isinstance(result.get("order_id"), str)
                  and result["order_id"].strip()):
                value = "confirmed"
            else:
                value = "unknown"
            # Only store the outcome; never persist raw arguments or business results.
            outcomes.append((row, "order_placed", value))
        for row, tool in callbacks:
            result = tool.get("result")
            if isinstance(result, dict) and result.get("error"):
                value = "failed"
            elif (isinstance(result, dict) and isinstance(result.get("callback_id"), str)
                  and result["callback_id"].strip()):
                value = "confirmed"
            else:
                value = "unknown"
            outcomes.append((row, "callback_scheduled", value))
        for row, signal, value in outcomes:
            event_id, dedupe = _event_id("call_outcome", run_id, scenario_id, call,
                                         f"{signal}:{value}:{row['turn']}")
            event = FeedbackEvent(
                id=event_id, source_type="call_outcome", run_id=run_id,
                scenario_id=scenario_id, call=call, turn=row["turn"],
                signal_name=signal, signal_value=value,
                evidence_ref=f"{trace_path.resolve()}#{scenario_id}/{call}/turn/{row['turn']}",
                evidence_hash=_digest(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()),
                payload={"tool": "order.create" if signal == "order_placed" else "schedule.callback",
                         "config": next(iter(configs))},
                dedupe_key=dedupe, created_at=now_iso())
            added = store.ingest_feedback(event)
            inserted["call_outcome"] += int(added)
            inserted["duplicates"] += int(not added)
        scenario = scenarios.get(scenario_id)
        spec = (scenario or {}).get("calls", {}).get(call)
        if spec is None or not spec.get("success_if"):
            continue
        passed, reasons = check_call(spec, rows)
        if passed is None:
            continue
        event_id, dedupe = _event_id("auto_eval", run_id, scenario_id, call,
                                     f"task_success:{bool(passed)}")
        event = FeedbackEvent(
            id=event_id, source_type="auto_eval", run_id=run_id,
            scenario_id=scenario_id, call=call, turn=None,
            signal_name="task_success", signal_value="pass" if passed else "fail",
            evidence_ref=(f"{trace_path.resolve()}#{scenario_id}/{call}/all-turns"
                          f";report={report_ref}"),
            evidence_hash=report_hash,
            payload={"reasons": [re.sub(r"\s+", " ", str(reason))[:180] for reason in reasons],
                     "config": next(iter(configs)),
                     "scorer": "evals.reference_eval.check_call"},
            dedupe_key=dedupe, created_at=now_iso())
        added = store.ingest_feedback(event)
        inserted["auto_eval"] += int(added)
        inserted["duplicates"] += int(not added)
    return {**inserted, "run_ids": sorted(trace_run_ids),
            "scenario_calls": len(calls), "feedback_total": inserted["call_outcome"] + inserted["auto_eval"]}



# ─────────────────────────── nguồn phản hồi của người vận hành ───────────────────────────
# Dòng tín hiệu thứ hai của C.5: nhân viên bấm 👍/👎 trên gợi ý, báo thiếu tri thức, hoặc
# ghi nhận khách phải nhắc lại. Khác các hàm phía trên, nó không đến từ một lần chạy bộ
# đánh giá mà từ vận hành thật, nên bằng chứng của nó là một hội thoại.

#: Thay cho token nội bộ: kho cải tiến không giữ vault nào, nên một token ở đây sẽ mãi mãi
#: không giải được. Hiển thị đúng điều đó thay vì để người đọc tưởng còn tra lại được.
MASKED = "[đã ẩn]"

#: Tên khách do NGƯỜI THỨ BA nhắc tới: "khách tên Lan", "tên khách là Lan", "KH tên Lan".
#: Guardrail của chat cố tình chỉ bắt lúc khách tự giới thiệu ("em tên là ..."), vì ở màn
#: hội thoại che quá tay sẽ xoá mất lời của chính khách. Kho cải tiến thì ngược lại: dữ
#: liệu ở đây là tri thức dùng cho mọi khách và không bao giờ giải mã lại được, nên biên
#: này che mạnh hơn, và che thừa một cái tên không làm mất thông tin nghiệp vụ nào.
#: Một cái tên: tối đa ba từ viết hoa (lối viết tên người Việt), hoặc đúng một từ thường.
#: Giới hạn đó giữ cho phần nghiệp vụ phía sau không bị che oan ("KH tên Lan muốn đổi size").
#: ``(?-i:…)`` là bắt buộc: cả mẫu bật IGNORECASE, mà khi đó ``[A-ZÀ-Ỹ]`` khớp luôn chữ
#: thường, nên "KH tên Lan muốn đổi" từng bị che tới ba từ thay vì một cái tên.
_NAME = (r"(?:(?-i:[A-ZÀ-Ỹ][^\s,.;:!?]*(?:\s+[A-ZÀ-Ỹ][^\s,.;:!?]*){0,2})"
         r"|[^\s,.;:!?]+)")
_WHO = r"(?:khách\s+hàng|khách|kh\b|chị|anh|cô|chú|bác|bạn)"
_THIRD_PARTY_NAME = re.compile(
    rf"(?i)\b{_WHO}\s+t[êe]n(?:\s+(?:là|la))?\s+(?P<name>{_NAME})")
#: "tên khách là Lan", "tên của khách: Lan".
_NAMED_CUSTOMER = re.compile(
    rf"(?i)\bt[êe]n\s+(?:của\s+)?{_WHO}\s*(?:là|la)?\s*[:：]?\s*(?P<name>{_NAME})")


def mask_for_improvement(text: str | None) -> str | None:
    """Che PII trước khi một chữ nào của vận hành đi vào kho cải tiến.

    Dùng lại đúng bộ nhận dạng của guardrail chat (số điện thoại, CCCD, số tài khoản, tên
    và địa chỉ có nhãn), rồi thay token bằng một dấu trung tính. Chiều đi một phía: kho này
    không có vault, nên không có đường quay lại giá trị gốc kể cả khi có người muốn.
    """
    if text is None:
        return None
    from ecommerce_callcenter_agent.guardrails.pii import PIIVault, protect_for_storage, TOKEN

    # protect_for_storage chạy redact tới điểm bất động, nên một nhãn không che được nhãn
    # phía sau nó trong cùng câu.
    redacted = protect_for_storage(PIIVault(), str(text))
    for pattern in (_NAMED_CUSTOMER, _THIRD_PARTY_NAME):
        redacted = pattern.sub(
            lambda found: found.group(0)[:found.start("name") - found.start()] + MASKED, redacted)
    return TOKEN.sub(MASKED, redacted).strip()


def operator_dedupe_key(*, source_type: str, kind: str, conversation_id: str | None,
                        turn_ref: str | None, body: str) -> str:
    """Hai lần gửi cùng một quan sát là một bản ghi.

    Khóa gồm cả nội dung đã che: nhân viên bấm 👎 hai lần trên cùng một lượt không tạo hai
    việc, nhưng một nhận xét khác trên cùng lượt đó vẫn là một thông tin mới.
    """
    material = "|".join((source_type, kind, conversation_id or "-", turn_ref or "-",
                         _digest(body.encode("utf-8"))))
    return "op_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def build_operator_feedback(payload: dict) -> "OperatorFeedback":
    """Một phản hồi đã che PII, đã có khóa chống trùng, sẵn sàng để lưu."""
    from ecommerce_callcenter_agent.improvement.models import OperatorFeedback

    description = mask_for_improvement(payload.get("description")) or ""
    question = mask_for_improvement(payload.get("question"))
    expected = mask_for_improvement(payload.get("expected_behavior"))
    conversation_id = payload.get("conversation_id")
    turn_ref = payload.get("turn_ref")
    source_type = payload.get("source_type") or "staff"
    kind = payload["kind"]
    evidence_ref = (f"conversation:{conversation_id}" + (f"#turn:{turn_ref}" if turn_ref else "")
                    if conversation_id else "operator_report")
    dedupe = operator_dedupe_key(source_type=source_type, kind=kind,
                                 conversation_id=conversation_id, turn_ref=turn_ref,
                                 body="\u0000".join((question or "", description,
                                                     expected or "", payload.get("rating") or "")))
    stamp = now_iso()
    # ``judge_provenance``: phản hồi do LLM judge sinh ra phải mang theo nguồn gốc của nó
    # (finding id, tiêu chí, ref bằng chứng, model và version rubric). Không có nó thì một
    # dòng trong danh sách việc không nói được nó từ đâu ra, và người duyệt không kiểm lại
    # được. Vẫn là allowlist: khóa nào không có ở đây thì không vào kho.
    extra = {key: value for key, value in (payload.get("payload") or {}).items()
             if key in ("root_cause_hint", "channel", "handoff_id", "suggestion_id",
                        "judge_provenance")}
    return OperatorFeedback(
        id=dedupe.replace("op_", "fb_op_", 1),
        source_type=source_type, kind=kind, rating=payload.get("rating"),
        severity=payload.get("severity") or "medium",
        conversation_id=conversation_id, turn_ref=turn_ref,
        intent=payload.get("intent"), question=question, description=description,
        expected_behavior=expected, reporter_id=payload.get("reporter_id") or "unknown",
        status="pending", evidence_ref=evidence_ref, payload=extra,
        dedupe_key=dedupe, created_at=stamp, updated_at=stamp)


def record_operator_signal(store: ImprovementStore, payload: dict,
                           *, synthetic_authorized: bool = False,
                           require_opt_in: bool = False) -> dict:
    """Lưu một phản hồi và gom nó vào thiếu hụt tri thức nếu nó thực sự mở ra một gap.

    Trả về cả phản hồi và gap (nếu có) để giao diện thấy ngay hệ quả của việc mình vừa gửi,
    thay vì phải tin rằng ở đâu đó có một việc đã được tạo.
    """
    if require_opt_in:
        from ecommerce_callcenter_agent.improvement.governance import check_synthetic_opt_in

        check_synthetic_opt_in(synthetic_authorized=synthetic_authorized)

    from ecommerce_callcenter_agent.improvement.gaps import gap_from_feedback
    from ecommerce_callcenter_agent.improvement.lessons import lesson_from_feedback

    feedback = build_operator_feedback(payload)
    created, stored = store.record_operator_feedback(feedback)
    if stored.get("tombstoned"):
        return {"created": False, "feedback": stored, "gap": None, "lesson": None, "tombstoned": True}
    gap = gap_from_feedback(stored)
    linked = None
    if gap is not None and created:
        linked = store.upsert_gap(gap, evidence=("operator_feedback", stored["id"]))
        stored = store.set_feedback_status(stored["id"], "linked")
    elif gap is not None:
        # Gửi lại đúng một phản hồi không phải là một lần gặp mới: đọc lại gap đang có chứ
        # không tăng số lần gặp, nếu không một lần bấm lặp sẽ tự nâng mức nghiêm trọng.
        try:
            linked = store.gap(gap.id)
        except KeyError:
            linked = store.upsert_gap(gap, evidence=("operator_feedback", stored["id"]))
    # Vòng Reflection đi song song với vòng Knowledge Gap, trên những loại phản hồi mà
    # thêm tài liệu không sửa được: khách phải nhắc lại, trả lời sai, phải chuyển người.
    lesson, learned = None, lesson_from_feedback(stored)
    if learned is not None and created:
        lesson = store.upsert_lesson(learned, evidence=("operator_feedback", stored["id"]))
        if linked is None:
            stored = store.set_feedback_status(stored["id"], "linked")
    elif learned is not None:
        try:
            lesson = store.lesson(learned["id"])
        except KeyError:
            lesson = None
    return {"created": created, "feedback": stored, "gap": linked, "lesson": lesson}
