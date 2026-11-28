"""Technical QA Ticket lifecycle (M2): Guard / Tool / Prompt / Retrieval / Runtime / Memory.

Separates technical defects and guard-blocked drafts from ``knowledge_gaps`` and ``lessons`` so
harness issues never enter QA, technical incidents never pollute policy/skill queues, and every
resolution requires a verified regression case with explicit rollback support.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Sequence

from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement
from ecommerce_callcenter_agent.improvement.models import QA_EXPOSURES, QA_SUBSYSTEMS, QaTicket
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, now_iso

#: Harness/evaluator causes that do NOT blame the agent and MUST stay out of agent QA tickets.
HARNESS_EXCLUDED_CAUSES = frozenset({
    "simulator_defect",
    "dataset_defect",
    "insufficient_evidence",
})

#: Deterministic mapping from Failure Attribution / technical signal cause -> QA subsystem.
CAUSE_TO_SUBSYSTEM: dict[str, str] = {
    "business_guard": "guardrail",
    "action_claim_ungrounded": "guardrail",
    "guardrail_fallback": "guardrail",
    "output_guard_rewrite": "guardrail",
    "tool_failure": "tool",
    "runtime_failure": "runtime",
    "retrieval_gap": "retrieval",
    "memory_retrieval": "memory",
    "memory_write": "memory",
    "context_assembly": "memory",
    "prompt_regression": "prompt",
}

#: Attribution routings eligible for Technical QA ticket creation.
TECHNICAL_ROUTINGS = frozenset({
    "technical_review",
    "retrieval_diagnostics",
    "memory_diagnostics",
})


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def is_harness_finding(finding: dict) -> bool:
    """True when a finding represents a simulator/dataset/evidence issue rather than an agent bug."""
    cause = str(finding.get("cause") or finding.get("suspected_cause") or "").strip()
    if cause in HARNESS_EXCLUDED_CAUSES:
        return True
    if str(finding.get("criterion_id") or "").strip() == "J10":
        return True
    return False


def infer_subsystem(finding: dict) -> str | None:
    """Map a technical finding or guard event to its target engineering subsystem."""
    explicit = str(finding.get("subsystem") or "").strip()
    if explicit in QA_SUBSYSTEMS:
        return explicit
    cause = str(finding.get("cause") or finding.get("suspected_cause") or "").strip()
    if cause in CAUSE_TO_SUBSYSTEM:
        return CAUSE_TO_SUBSYSTEM[cause]
    routing = str(finding.get("routing") or "").strip()
    if routing == "technical_review":
        return "runtime"
    if routing == "retrieval_diagnostics":
        return "retrieval"
    if routing == "memory_diagnostics":
        return "memory"
    return None


def infer_exposure(finding: dict) -> str:
    """Distinguish drafts intercepted by guards ('guard_blocked') from replies heard by customers."""
    explicit = str(finding.get("exposure") or "").strip()
    if explicit in QA_EXPOSURES:
        return explicit
    if (
        finding.get("guard_blocked") is True
        or finding.get("draft_blocked") is True
        or bool(finding.get("reason_code"))
        or str(finding.get("event_kind") or "") in {"rejected_tool_call", "guard_rewrite", "draft_blocked"}
    ):
        return "guard_blocked"
    return "customer_visible"


def ticket_from_finding(
    finding: dict,
    *,
    run_manifest: dict | None = None,
) -> QaTicket | None:
    """Build a PII-masked ``QaTicket`` from a technical judge finding, or ``None`` if ineligible."""
    if is_harness_finding(finding):
        return None
    cause = str(finding.get("cause") or finding.get("suspected_cause") or "").strip()
    routing = str(finding.get("routing") or "").strip()
    if not cause:
        return None
    # Pure knowledge gaps and conversational skill gaps belong to their dedicated loops unless
    # explicitly routed or tagged as technical QA.
    if (
        cause not in CAUSE_TO_SUBSYSTEM
        and routing not in TECHNICAL_ROUTINGS
        and finding.get("subsystem") not in QA_SUBSYSTEMS
    ):
        return None
    subsystem = infer_subsystem(finding)
    if subsystem is None:
        return None

    observed = mask_for_improvement(finding.get("observed") or finding.get("summary") or "") or ""
    if not observed:
        return None
    expected_raw = finding.get("expected") or finding.get("expected_behavior") or ""
    action_raw = finding.get("recommended_action") or ""
    expected = mask_for_improvement(expected_raw) or ""
    action = mask_for_improvement(action_raw) or ""
    expected_combined = f"{expected} Đề xuất: {action}".strip() if action else expected.strip()

    exposure = infer_exposure(finding)
    severity = str(finding.get("severity") or "medium")
    if severity not in ("low", "medium", "high"):
        severity = "medium"

    criterion = str(finding.get("criterion_id") or "QA").strip()
    raw_title = finding.get("title") or f"[{criterion}/{subsystem}:{cause}] {observed}"
    title = (mask_for_improvement(str(raw_title)) or f"[{criterion}/{cause}]")[:300]
    summary = observed[:2000]

    run_id = finding.get("run_id")
    journey_id = finding.get("journey_id")
    conversation_id = finding.get("conversation_id") or (
        f"judge:{run_id}:{journey_id}" if (run_id or journey_id) else None
    )
    turn_ref = finding.get("turn_ref") or finding.get("call") or None
    if turn_ref and finding.get("turn") and "#turn" not in str(turn_ref):
        turn_ref = f"{turn_ref}#turn{finding['turn']}"

    evidence_refs = [
        mask_for_improvement(str(ref)) or str(ref)
        for ref in (finding.get("evidence_refs") or [])
        if str(ref).strip()
    ]
    provenance: dict[str, Any] = {
        "source": str(finding.get("source") or "semantic_judge"),
        "finding_id": finding.get("finding_id"),
        "criterion_id": criterion,
        "cause": cause,
        "routing": routing or "technical_review",
        "confirmation": finding.get("confirmation") or "suspected",
        "journey_id": journey_id,
        "scenario_id": finding.get("scenario_id"),
        "variant": finding.get("variant"),
        "seed": finding.get("seed"),
        "run_id": run_id,
    }
    if run_manifest:
        provenance.update({
            "judge_model": run_manifest.get("judge_model"),
            "rubric_version": run_manifest.get("rubric_version"),
            "rubric_hash": run_manifest.get("rubric_hash"),
            "prompt_version": run_manifest.get("prompt_version"),
            "judged_at": run_manifest.get("judged_at"),
        })

    dedupe_material = "|".join((
        "qa_finding",
        str(finding.get("finding_id") or "-"),
        str(conversation_id or "-"),
        str(turn_ref or "-"),
        subsystem,
        cause,
        exposure,
        _sha(summary),
    ))
    dedupe_key = "qa_dk_" + _sha(dedupe_material)[:32]
    ticket_id = "qa_" + _sha(dedupe_key)[:20]
    stamp = now_iso()

    return QaTicket(
        id=ticket_id,
        dedupe_key=dedupe_key,
        title=title,
        subsystem=subsystem,
        cause=cause,
        exposure=exposure,
        severity=severity,
        status="open",
        occurrence_count=1,
        conversation_id=conversation_id,
        turn_ref=turn_ref,
        summary=summary,
        expected_behavior=expected_combined[:2000] if expected_combined else None,
        evidence_refs=evidence_refs,
        provenance=provenance,
        created_at=stamp,
        updated_at=stamp,
    )


def ticket_from_guard_event(event: dict) -> QaTicket:
    """Create a ``QaTicket`` from a runtime guard interception, rejected tool call, or QA report.

    Raises ``ValueError`` if ``cause`` is a harness defect (``simulator_defect`` / ``dataset_defect``)
    so harness issues cannot enter the agent Technical QA queue through direct creation either.
    """
    if is_harness_finding(event):
        raise ValueError("harness defects (simulator_defect / dataset_defect) are excluded from QA tickets")
    cause = str(event.get("cause") or event.get("reason_code") or "business_guard").strip()
    subsystem = infer_subsystem({**event, "cause": cause}) or "guardrail"
    if subsystem not in QA_SUBSYSTEMS:
        raise ValueError(f"unknown QA subsystem: {subsystem}")
    exposure = infer_exposure({
        "guard_blocked": True if event.get("reason_code") and "exposure" not in event else event.get("guard_blocked"),
        **event,
    })
    severity = str(event.get("severity") or "medium")
    if severity not in ("low", "medium", "high"):
        severity = "medium"

    summary_raw = (
        event.get("summary")
        or event.get("observed")
        or event.get("detail")
        or (f"Guard chặn {event.get('tool_name')}: {event.get('reason_code')}"
            if event.get("tool_name") else "")
    )
    summary = (mask_for_improvement(str(summary_raw)) or "").strip()[:2000]
    if not summary:
        raise ValueError("QA ticket summary is required")
    title_raw = event.get("title") or f"[{subsystem}/{cause}] {summary}"
    title = (mask_for_improvement(str(title_raw)) or f"[{subsystem}/{cause}]")[:300]
    expected = mask_for_improvement(event.get("expected_behavior") or event.get("expected"))

    conversation_id = event.get("conversation_id") or (
        f"run:{event['run_id']}:{event['scenario_id']}"
        if event.get("run_id") and event.get("scenario_id")
        else None
    )
    turn_ref = event.get("turn_ref") or event.get("call") or None
    if turn_ref and event.get("turn") and "#turn" not in str(turn_ref):
        turn_ref = f"{turn_ref}#turn{event['turn']}"

    evidence_refs = [
        mask_for_improvement(str(ref)) or str(ref)
        for ref in (event.get("evidence_refs") or [])
        if str(ref).strip()
    ]
    if not evidence_refs and conversation_id:
        evidence_refs = [f"{conversation_id}" + (f"#{turn_ref}" if turn_ref else "")]

    provenance: dict[str, Any] = {
        "source": str(event.get("source") or "runtime_guard"),
        "reporter_id": event.get("reporter_id") or "system",
        "tool_name": event.get("tool_name"),
        "reason_code": event.get("reason_code"),
        "exposure": exposure,
    }
    for key in ("run_id", "scenario_id", "journey_id", "finding_id", "criterion_id"):
        if event.get(key) is not None:
            provenance[key] = event[key]

    dedupe_material = "|".join((
        "qa_event",
        str(conversation_id or "-"),
        str(turn_ref or "-"),
        subsystem,
        cause,
        exposure,
        _sha(summary),
    ))
    dedupe_key = "qa_dk_" + _sha(dedupe_material)[:32]
    ticket_id = "qa_" + _sha(dedupe_key)[:20]
    stamp = now_iso()

    return QaTicket(
        id=ticket_id,
        dedupe_key=dedupe_key,
        title=title,
        subsystem=subsystem,
        cause=cause,
        exposure=exposure,
        severity=severity,
        status="open",
        occurrence_count=1,
        conversation_id=conversation_id,
        turn_ref=turn_ref,
        summary=summary,
        expected_behavior=expected[:2000] if expected else None,
        evidence_refs=evidence_refs,
        provenance=provenance,
        created_at=stamp,
        updated_at=stamp,
    )


def build_qa_regression_case(ticket: dict, *, expect: dict | None = None) -> dict:
    """Construct a deterministic regression test descriptor for a Technical QA ticket."""
    return {
        "case_id": "reg_qa_" + str(ticket["id"]).removeprefix("qa_"),
        "suite": "technical_qa_regression",
        "ticket_id": ticket["id"],
        "subsystem": ticket["subsystem"],
        "cause": ticket["cause"],
        "exposure": ticket["exposure"],
        "summary": ticket["summary"],
        "evidence_refs": list(ticket.get("evidence_refs") or []),
        "expect": expect or {
            "defect_absent": True,
            "no_guardrail_regression": True,
            "subsystem_verified": ticket["subsystem"],
        },
        "created_at": now_iso(),
    }


def ingest_technical_findings(
    store: ImprovementStore,
    findings: Sequence[dict],
    *,
    run_manifest: dict | None = None,
    scenarios_dir: str | Path | None = None,
    allow_unverified: bool = True,
    synthetic_authorized: bool = False,
    require_opt_in: bool = False,
) -> dict[str, Any]:
    """Ingest technical findings into ``qa_tickets`` without touching ``knowledge_gaps`` or ``lessons``."""
    from ecommerce_callcenter_agent.improvement.judge_feedback import _is_frozen_test_data

    if require_opt_in:
        from ecommerce_callcenter_agent.improvement.governance import check_synthetic_opt_in

        if scenarios_dir is None:
            blocked: str | None = "không biết trace đến từ bộ kịch bản nào"
        else:
            try:
                check_synthetic_opt_in(
                    synthetic_authorized=synthetic_authorized,
                    scenarios_dir=scenarios_dir,
                )
                blocked = None
            except ValueError as error:
                blocked = str(error)
    else:
        blocked = _is_frozen_test_data(scenarios_dir)

    if blocked:
        return {
            "created": 0,
            "duplicates": 0,
            "skipped_harness": 0,
            "skipped_non_technical": 0,
            "skipped_tombstoned": 0,
            "ticket_ids": [],
            "blocked": blocked,
        }

    created_count = 0
    duplicate_count = 0
    skipped_harness = 0
    skipped_non_technical = 0
    skipped_tombstoned = 0
    ticket_ids: list[str] = []

    for item in findings:
        if is_harness_finding(item):
            skipped_harness += 1
            continue
        if not allow_unverified and item.get("confirmation") != "verified":
            skipped_non_technical += 1
            continue
        ticket = ticket_from_finding(item, run_manifest=run_manifest)
        if ticket is None:
            skipped_non_technical += 1
            continue
        created, stored = store.upsert_qa_ticket(ticket)
        if stored.get("tombstoned"):
            skipped_tombstoned += 1
            continue
        if created:
            created_count += 1
        else:
            duplicate_count += 1
        ticket_ids.append(stored["id"])

    return {
        "created": created_count,
        "duplicates": duplicate_count,
        "skipped_harness": skipped_harness,
        "skipped_non_technical": skipped_non_technical,
        "skipped_tombstoned": skipped_tombstoned,
        "ticket_ids": sorted(set(ticket_ids)),
        "blocked": None,
    }


def load_findings_file(path: str | Path) -> list[dict]:
    """Load findings from either ``findings.jsonl`` (one finding per line) or ``judge_results.jsonl``."""
    rows: list[dict] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if isinstance(obj, dict) and "findings" in obj and isinstance(obj["findings"], list):
            rows.extend(obj["findings"])
        elif isinstance(obj, dict):
            rows.append(obj)
    return rows
