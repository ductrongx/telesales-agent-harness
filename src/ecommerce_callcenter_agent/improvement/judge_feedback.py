"""Từ finding của LLM judge thành phản hồi C.5 — qua đúng đường ingestion đã có.

Module này KHÔNG xây vòng cải tiến mới. Nó chỉ dịch một finding đã được xác thực bằng chứng
thành một payload mà :func:`improvement.feedback.record_operator_signal` đã biết nhận, rồi
để C.5 làm việc của nó: gom nhóm, mở Knowledge Gap, rút bài học, chờ người duyệt.

Bốn quyết định quan trọng nhất ở đây, và lý do:

* **Lỗi mô phỏng và lỗi dữ liệu không bao giờ đi vào learning.** ``simulator_defect``,
  ``dataset_defect``, ``insufficient_evidence``, ``runtime_failure`` được ghi ra tệp chẩn
  đoán và dừng ở đó. Dạy agent từ một kịch bản hỏng sẽ làm agent tệ đi để vừa với cái hỏng.
* **Thiếu tri thức khác với không lấy được tri thức.** Việc phân biệt đã xảy ra ở
  :mod:`evaluation.semantic_judge.attribution` (tra kho chính sách bằng BM25 trong tiến
  trình). Ở đây, ``retrieval_gap`` vẫn mở một gap nhưng với ``root_cause_hint`` là
  ``retrieval_failure``, nên danh sách gap nói rõ "tài liệu có, không lấy được" thay vì
  thúc người ta viết thêm một tài liệu trùng.
* **Không có gì tự có hiệu lực.** Phản hồi vào ở trạng thái ``pending``/``open``; bài học
  vẫn phải qua ``promotion_review`` và người duyệt; kỹ năng vẫn phải vào release. Module
  này không gọi bất kỳ hàm duyệt, promote hay activate nào.
* **Publish lại không tạo bản trùng.** Khóa chống trùng của C.5 tính trên nội dung đã che
  PII, và sổ ``published_feedback.jsonl`` ghi finding_id → feedback_id, nên chạy lại cùng
  một run chỉ báo ``duplicate`` chứ không nâng số lần gặp hay mở thêm việc.

Dữ liệu của BTC bị chặn ở biên: trace chấm trên bộ test đóng băng không được dùng làm phản
hồi phát triển (``corpus.validate_development_scenarios``), đúng như mọi nguồn feedback khác.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

#: Nhãn nguyên nhân của judge → (kind của C.5, root_cause_hint, rating). ``kind`` quyết định
#: finding chạy vào vòng nào, vì chính ``gaps``/``lessons`` đọc nó:
#:  * ``knowledge_gap``   → chỉ mở Knowledge Gap
#:  * ``wrong_answer``    → mở Knowledge Gap và rút bài học
#:  * ``repeat_question`` → chỉ rút bài học (lỗi dùng bộ nhớ)
#:  * ``handoff_reason``  → chỉ rút bài học (quy trình chuyển người)
#:  * ``answer_rating``   → chỉ rút bài học, cần ``rating="down"``
#: Vì sao suy luận sai KHÔNG dùng ``wrong_answer``: kind đó mở cả một Knowledge Gap, và
#: một lỗi suy luận không phải là một tài liệu còn thiếu. Chạy thật trên trace simulator
#: cho thấy đúng cái hỏng đó: 12 finding suy luận sinh ra 12 "thiếu hụt tri thức" với
#: ``root_cause=reasoning_failure`` và category ``khac``, làm danh sách tài liệu cần bổ
#: sung mất nghĩa. ``answer_rating``+hint giữ chúng ở đúng vòng Skill.
ROUTE: dict[str, tuple[str, str | None, str | None]] = {
    "knowledge_gap": ("knowledge_gap", "missing_knowledge", None),
    "retrieval_gap": ("knowledge_gap", "retrieval_failure", None),
    "agent_reasoning": ("answer_rating", "reasoning_failure", "down"),
    "intent_gap": ("answer_rating", "reasoning_failure", "down"),
    "memory_retrieval": ("repeat_question", "memory_usage_failure", None),
    "memory_write": ("repeat_question", "memory_usage_failure", None),
    "context_assembly": ("repeat_question", "memory_usage_failure", None),
    "skill_gap": ("answer_rating", "process_violation", "down"),
    "business_guard": ("answer_rating", "process_violation", "down"),
    "tool_failure": ("answer_rating", "process_violation", "down"),
}

#: Nguyên nhân chỉ đi vào chẩn đoán, không vào C.5.
DIAGNOSTICS_ONLY = frozenset({"simulator_defect", "dataset_defect",
                              "insufficient_evidence", "runtime_failure"})

#: Nhãn nhóm triage, đi vào ``payload.channel`` mà C.5 đã cho phép giữ lại.
CHANNEL = "judge"

REPORTER = "llm_judge"


def _is_frozen_test_data(scenarios_dir: str | Path | None) -> str | None:
    """Trả về lý do nếu nguồn kịch bản là bộ test đóng băng của BTC, ngược lại ``None``."""
    if scenarios_dir is None:
        return "không biết trace đến từ bộ kịch bản nào"
    from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
    try:
        validate_development_scenarios(scenarios_dir)
    except ValueError as error:
        return str(error)
    return None


def finding_payload(finding: dict, *, run_manifest: dict | None = None) -> dict | None:
    """Payload cho ``record_operator_signal``, hoặc ``None`` nếu finding không được publish.

    Mọi văn bản đi qua ``mask_for_improvement`` một lần nữa ở đây. Judge đã che PII trước
    khi gửi ra mô hình, nhưng kho cải tiến không bao giờ là chỗ đầu tiên dữ liệu cá nhân bị
    chặn — và một lần che thứ hai không làm mất thông tin nghiệp vụ nào.
    """
    cause = str(finding.get("cause") or "")
    route = ROUTE.get(cause)
    if route is None:
        return None
    kind, hint, rating = route
    observed = mask_for_improvement(finding.get("observed") or "") or ""
    expected = mask_for_improvement(finding.get("expected") or "") or ""
    action = mask_for_improvement(finding.get("recommended_action") or "") or ""
    if not observed:
        return None
    criterion = finding.get("criterion_id") or "J??"
    description = f"[{criterion}/{cause}] {observed}".strip()[:2000]
    expected_behavior = (f"{expected} Đề xuất: {action}".strip() or None)
    # conversation_id/turn_ref là đường dẫn bằng chứng của C.5; đặt đúng để evidence_ref của
    # phản hồi trỏ về hành trình và lượt mà finding dẫn.
    conversation_id = f"judge:{finding.get('run_id')}:{finding.get('journey_id')}"
    turn_ref = finding.get("call") or None
    if turn_ref and finding.get("turn"):
        turn_ref = f"{turn_ref}#turn{finding['turn']}"
    payload: dict[str, Any] = {
        "source_type": "system",
        "kind": kind,
        "severity": finding.get("severity") or "medium",
        "conversation_id": conversation_id,
        "turn_ref": turn_ref,
        "intent": criterion,
        "question": (mask_for_improvement(finding.get("observed") or "")
                     if kind == "knowledge_gap" else None),
        "description": description,
        "expected_behavior": (expected_behavior or None),
        "reporter_id": REPORTER,
        "payload": {"channel": f"{CHANNEL}:{finding.get('routing') or 'diagnostics'}"},
    }
    if hint:
        payload["payload"]["root_cause_hint"] = hint
    if rating:
        payload["rating"] = rating
    provenance = {
        "finding_id": finding.get("finding_id"),
        "criterion_id": criterion,
        "cause": cause,
        "confirmation": finding.get("confirmation"),
        "evidence_refs": list(finding.get("evidence_refs") or []),
        "journey_id": finding.get("journey_id"),
        "scenario_id": finding.get("scenario_id"),
        "variant": finding.get("variant"),
        "seed": finding.get("seed"),
        "run_id": finding.get("run_id"),
    }
    if run_manifest:
        provenance.update({
            "judge_model": run_manifest.get("judge_model"),
            "rubric_version": run_manifest.get("rubric_version"),
            "rubric_hash": run_manifest.get("rubric_hash"),
            "prompt_version": run_manifest.get("prompt_version"),
            "judged_at": run_manifest.get("judged_at"),
        })
    payload["payload"]["judge_provenance"] = provenance
    return payload


@dataclass
class PublishReport:
    """Kết quả một lần publish: đủ để nghiệm thu mà không phải mở database."""

    published: int = 0
    duplicates: int = 0
    skipped_diagnostics: int = 0
    skipped_unroutable: int = 0
    skipped_tombstoned: int = 0
    gaps: list[str] = field(default_factory=list)
    lessons: list[str] = field(default_factory=list)
    qa_tickets: list[str] = field(default_factory=list)
    entries: list[dict] = field(default_factory=list)
    diagnostics: list[dict] = field(default_factory=list)
    blocked: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "published": self.published, "duplicates": self.duplicates,
            "skipped_diagnostics": self.skipped_diagnostics,
            "skipped_unroutable": self.skipped_unroutable,
            "skipped_tombstoned": self.skipped_tombstoned,
            "gaps": sorted(set(self.gaps)), "lessons": sorted(set(self.lessons)),
            "qa_tickets": sorted(set(self.qa_tickets)),
            "blocked": self.blocked,
            "entries": self.entries, "diagnostics_count": len(self.diagnostics),
        }


def _ledger_rows(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    rows: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[str(row.get("finding_id"))] = row
    return rows


def publish_findings(store: ImprovementStore, findings: Sequence[dict], *,
                     run_manifest: dict | None = None,
                     scenarios_dir: str | Path | None = None,
                     ledger_path: str | Path | None = None,
                     allow_unverified: bool = True,
                     include_qa_tickets: bool = False,
                     synthetic_authorized: bool = False,
                     require_opt_in: bool = False) -> PublishReport:
    """Đưa các finding hợp lệ vào C.5, idempotent, và ghi sổ những gì đã đưa.

    ``allow_unverified=False`` chỉ publish finding đã được rule xác nhận
    (``confirmation="verified"``) — dùng khi muốn siết chặt hơn mặc định.
    ``include_qa_tickets=True`` đồng thời mở ticket kỹ thuật (``qa_tickets``) cho các
    finding thuộc ``technical_review`` / ``retrieval_diagnostics`` / ``memory_diagnostics``
    (bao gồm ``runtime_failure``, nhưng vẫn chặn tuyệt đối ``simulator_defect`` / ``dataset_defect``).
    """
    report = PublishReport()
    if require_opt_in:
        from ecommerce_callcenter_agent.improvement.governance import check_synthetic_opt_in

        if scenarios_dir is None:
            report.blocked = "không biết trace đến từ bộ kịch bản nào"
            report.diagnostics = [dict(finding) for finding in findings]
            return report
        try:
            check_synthetic_opt_in(
                synthetic_authorized=synthetic_authorized,
                scenarios_dir=scenarios_dir,
            )
        except ValueError as error:
            report.blocked = str(error)
            report.diagnostics = [dict(finding) for finding in findings]
            return report
    else:
        blocked = _is_frozen_test_data(scenarios_dir)
        if blocked:
            report.blocked = blocked
            report.diagnostics = [dict(finding) for finding in findings]
            return report

    from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal
    from ecommerce_callcenter_agent.improvement.qa_tickets import (
        is_harness_finding, ticket_from_finding,
    )

    ledger = Path(ledger_path) if ledger_path else None
    known = _ledger_rows(ledger) if ledger else {}
    new_rows: list[dict] = []
    for finding in findings:
        cause = str(finding.get("cause") or "")
        if cause in DIAGNOSTICS_ONLY:
            report.skipped_diagnostics += 1
            report.diagnostics.append(dict(finding))
            if (
                include_qa_tickets
                and not is_harness_finding(finding)
                and (allow_unverified or finding.get("confirmation") == "verified")
            ):
                qa_ticket = ticket_from_finding(finding, run_manifest=run_manifest)
                if qa_ticket is not None:
                    _, stored_qa = store.upsert_qa_ticket(qa_ticket)
                    if stored_qa.get("tombstoned"):
                        report.skipped_tombstoned += 1
                    else:
                        report.qa_tickets.append(stored_qa["id"])
            continue
        if not allow_unverified and finding.get("confirmation") != "verified":
            report.skipped_unroutable += 1
            continue
        payload = finding_payload(finding, run_manifest=run_manifest)
        if payload is None:
            report.skipped_unroutable += 1
            continue
        finding_id = str(finding.get("finding_id"))
        if finding_id in known:
            report.duplicates += 1
            report.entries.append({**known[finding_id], "repeat": True})
            continue
        result = record_operator_signal(store, payload)
        if result.get("tombstoned"):
            report.skipped_tombstoned += 1
            continue
        qa_ticket_id = None
        if include_qa_tickets:
            qa_ticket = ticket_from_finding(finding, run_manifest=run_manifest)
            if qa_ticket is not None:
                _, stored_qa = store.upsert_qa_ticket(qa_ticket)
                if not stored_qa.get("tombstoned"):
                    qa_ticket_id = stored_qa["id"]
                    report.qa_tickets.append(qa_ticket_id)
        entry = {
            "finding_id": finding_id,
            "feedback_id": result["feedback"]["id"],
            "created": bool(result["created"]),
            "kind": payload["kind"],
            "cause": cause,
            "routing": finding.get("routing"),
            "gap_id": (result.get("gap") or {}).get("id") if result.get("gap") else None,
            "lesson_id": ((result.get("lesson") or {}).get("id")
                          if result.get("lesson") else None),
            "criterion_id": finding.get("criterion_id"),
            "journey_id": finding.get("journey_id"),
        }
        if qa_ticket_id is not None:
            entry["qa_ticket_id"] = qa_ticket_id
        if result["created"]:
            report.published += 1
        else:
            report.duplicates += 1
        if entry["gap_id"]:
            report.gaps.append(entry["gap_id"])
        if entry["lesson_id"]:
            report.lessons.append(entry["lesson_id"])
        report.entries.append(entry)
        new_rows.append(entry)
    if ledger is not None and new_rows:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as handle:
            for row in new_rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return report


def publish_technical_tickets(
    store: ImprovementStore,
    findings: Sequence[dict],
    *,
    run_manifest: dict | None = None,
    scenarios_dir: str | Path | None = None,
    allow_unverified: bool = True,
) -> dict[str, Any]:
    """Đưa riêng các finding kỹ thuật vào ``qa_tickets`` mà không mở ``gaps`` hay ``lessons``."""
    from ecommerce_callcenter_agent.improvement.qa_tickets import ingest_technical_findings

    return ingest_technical_findings(
        store,
        findings,
        run_manifest=run_manifest,
        scenarios_dir=scenarios_dir,
        allow_unverified=allow_unverified,
    )


def write_diagnostics(path: str | Path, findings: Iterable[dict]) -> Path:
    """Lỗi mô phỏng/dữ liệu/thiếu bằng chứng: ghi ra để người đọc, không vào learning."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for finding in findings:
            handle.write(json.dumps(finding, ensure_ascii=False) + "\n")
    return target


def findings_from_results(results: Iterable[dict]) -> list[dict]:
    """Mọi finding trong một tệp ``judge_results.jsonl`` đã đọc."""
    return [finding for row in results for finding in row.get("findings") or []]
