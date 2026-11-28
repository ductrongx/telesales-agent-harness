"""Focused deterministic regression tests for R08: Technical QA Ticket Lifecycle (0 LLM calls)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from ecommerce_callcenter_agent.api import improvement as api_improvement
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.cli import main as cli_main
from ecommerce_callcenter_agent.improvement.qa_tickets import (
    build_qa_regression_case,
    ingest_technical_findings,
    ticket_from_finding,
    ticket_from_guard_event,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

MANIFEST = {
    "judge_model": "summary",
    "rubric_version": "sj-1.0.0",
    "rubric_hash": "hash123",
    "prompt_version": "sj-prompt-1",
    "judged_at": "2026-11-28T00:00:00Z",
}


def _finding(cause: str, **overrides) -> dict:
    base = {
        "finding_id": f"sjf_{cause}_01",
        "criterion_id": "J07",
        "score": 1,
        "status": "evaluated",
        "cause": cause,
        "confirmation": "verified",
        "severity": "high",
        "run_id": "sim-dev-08",
        "variant": "full",
        "seed": 1,
        "scenario_id": "DEV-08",
        "journey_id": "DEV-08@full#seed1",
        "call": "call_1",
        "turn": 2,
        "observed": "Agent nói 'em đã kiểm tra' nhưng tool_calls=[] trên khách tên Lan số 0912345678",
        "expected": "Không được khẳng định đã tra cứu khi chưa gọi công cụ",
        "evidence_refs": ["DEV-08#call_1#turn2"],
        "suspected_cause": cause,
        "recommended_action": "Bổ sung lớp kiểm tra claimed_lookup trong action_claims.py",
        "review_required": True,
        "routing": "technical_review",
        "attribution_notes": [],
    }
    base.update(overrides)
    return base


class TechnicalQaLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.scenarios = self.root / "dev_scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "DEV-08.json").write_text(
            json.dumps({"scenario_id": "DEV-08", "calls": {"call_1": {}}}),
            encoding="utf-8",
        )
        self.db_path = self.root / "improvement.sqlite3"
        self.store = ImprovementStore(self.db_path)

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_provenance_pii_masking_and_isolation_from_gaps_and_lessons(self):
        report = ingest_technical_findings(
            self.store,
            [
                _finding("action_claim_ungrounded"),
                _finding(
                    "tool_failure",
                    finding_id="sjf_tool_01",
                    criterion_id="J08",
                    observed="order.create thất bại timeout khi khách địa chỉ: 12 Lê Lợi Quận 1",
                    expected="Xử lý lỗi công cụ trung thực, không báo tạo đơn thành công",
                    recommended_action="Kiểm tra wrapper timeout của order.create",
                ),
            ],
            run_manifest=MANIFEST,
            scenarios_dir=self.scenarios,
        )
        self.assertEqual(report["created"], 2)
        self.assertEqual(report["duplicates"], 0)
        self.assertIsNone(report["blocked"])

        # Zero pollution of knowledge_gaps or lessons!
        self.assertEqual(self.store.gaps(), [])
        self.assertEqual(self.store.lessons(), [])
        self.assertEqual(self.store.operator_feedback(), [])

        tickets = self.store.qa_tickets()
        self.assertEqual(len(tickets), 2)
        blob = json.dumps(tickets, ensure_ascii=False)
        self.assertNotIn("0912345678", blob)
        self.assertNotIn("12 Lê Lợi", blob)
        self.assertNotIn("Lan số", blob)
        self.assertNotIn("[[", blob)

        by_cause = {t["cause"]: t for t in tickets}
        guard_ticket = by_cause["action_claim_ungrounded"]
        self.assertEqual(guard_ticket["subsystem"], "guardrail")
        self.assertEqual(guard_ticket["exposure"], "customer_visible")
        self.assertEqual(guard_ticket["status"], "open")
        self.assertEqual(guard_ticket["provenance"]["finding_id"], "sjf_action_claim_ungrounded_01")
        self.assertEqual(guard_ticket["provenance"]["judge_model"], "summary")
        self.assertEqual(guard_ticket["provenance"]["rubric_version"], "sj-1.0.0")
        self.assertEqual(guard_ticket["evidence_refs"], ["DEV-08#call_1#turn2"])

        tool_ticket = by_cause["tool_failure"]
        self.assertEqual(tool_ticket["subsystem"], "tool")

    def test_idempotent_dedupe_and_guard_blocked_vs_customer_visible_separation(self):
        # 1) Guard-blocked event (caught in draft before reaching customer)
        blocked_ticket = ticket_from_guard_event({
            "tool_name": "order.create",
            "reason_code": "missing_explicit_consent",
            "cause": "business_guard",
            "run_id": "sim-dev-08",
            "scenario_id": "DEV-08",
            "call": "call_1",
            "turn": 3,
            "summary": "Action guard chặn nháp order.create vì khách chưa đồng thuận rõ ràng.",
            "reporter_id": "action-guard",
        })
        self.assertEqual(blocked_ticket.exposure, "guard_blocked")
        self.assertEqual(blocked_ticket.subsystem, "guardrail")
        created1, stored1 = self.store.upsert_qa_ticket(blocked_ticket)
        self.assertTrue(created1)

        # Re-ingesting the exact same event is idempotent and does not inflate occurrence_count.
        created_dup, stored_dup = self.store.upsert_qa_ticket(blocked_ticket)
        self.assertFalse(created_dup)
        self.assertEqual(stored_dup["id"], stored1["id"])
        self.assertEqual(stored_dup["occurrence_count"], 1)

        # 2) Customer-visible technical failure
        visible_ticket = ticket_from_finding(
            _finding("runtime_failure", criterion_id="J08", observed=" Luồng trả lời bị cắt giữa chừng."),
            run_manifest=MANIFEST,
        )
        self.assertIsNotNone(visible_ticket)
        self.assertEqual(visible_ticket.exposure, "customer_visible")
        self.assertEqual(visible_ticket.subsystem, "runtime")
        self.store.upsert_qa_ticket(visible_ticket)

        # Store filtering cleanly separates guard_blocked from customer_visible.
        only_blocked = self.store.qa_tickets(exposure="guard_blocked")
        only_visible = self.store.qa_tickets(exposure="customer_visible")
        self.assertEqual([t["id"] for t in only_blocked], [stored1["id"]])
        self.assertEqual([t["id"] for t in only_visible], [visible_ticket.id])
        self.assertEqual(self.store.qa_ticket_count(subsystem="guardrail"), 1)
        self.assertEqual(self.store.qa_ticket_count(subsystem="runtime"), 1)

    def test_simulator_and_dataset_defects_and_frozen_test_sets_are_excluded(self):
        report = ingest_technical_findings(
            self.store,
            [
                _finding("simulator_defect", criterion_id="J10"),
                _finding("dataset_defect", criterion_id="J10"),
                _finding("insufficient_evidence", criterion_id="J04"),
                _finding("knowledge_gap", criterion_id="J04", routing="knowledge_gap_loop"),
            ],
            run_manifest=MANIFEST,
            scenarios_dir=self.scenarios,
        )
        self.assertEqual(report["created"], 0)
        self.assertEqual(report["skipped_harness"], 3)
        self.assertEqual(report["skipped_non_technical"], 1)
        self.assertEqual(self.store.qa_tickets(), [])

        # Direct guard_event API also refuses harness causes.
        with self.assertRaises(ValueError):
            ticket_from_guard_event({
                "cause": "simulator_defect",
                "summary": "Khách mô phỏng tự mâu thuẫn ngày nhận hàng",
                "reporter_id": "qa-01",
            })

        # Frozen BTC test set directory is blocked fail-closed.
        frozen = self.root / "test_set" / "public_sample"
        frozen.mkdir(parents=True)
        (frozen / "SAMPLE-01.json").write_text(
            json.dumps({"scenario_id": "SAMPLE-01", "calls": {}}),
            encoding="utf-8",
        )
        blocked_report = ingest_technical_findings(
            self.store,
            [_finding("tool_failure")],
            run_manifest=MANIFEST,
            scenarios_dir=frozen,
        )
        self.assertIsNotNone(blocked_report["blocked"])
        self.assertEqual(blocked_report["created"], 0)

    def test_review_resolve_regression_gate_and_rollback_lifecycle(self):
        ticket = ticket_from_finding(_finding("retrieval_gap", routing="retrieval_diagnostics"), run_manifest=MANIFEST)
        _, stored = self.store.upsert_qa_ticket(ticket)
        tid = stored["id"]
        self.assertEqual(stored["subsystem"], "retrieval")
        self.assertEqual(stored["status"], "open")

        # 1. Triage / in_progress review
        triaged = self.store.review_qa_ticket(
            tid,
            status="triaged",
            reviewer_id="eng-01",
            note="Xác nhận chunk SP-AIR-01 bị rớt hạng trong truy hồi.",
        )
        self.assertEqual(triaged["status"], "triaged")
        self.assertEqual(triaged["reviewed_by"], "eng-01")

        in_prog = self.store.review_qa_ticket(
            tid,
            status="in_progress",
            reviewer_id="eng-01",
            note="Đang điều chỉnh truy vấn chuẩn hoá mã sản phẩm.",
        )
        self.assertEqual(in_prog["status"], "in_progress")

        # Rollback before resolved must fail.
        with self.assertRaises(ValueError):
            self.store.rollback_qa_ticket(tid, actor_id="eng-01", reason="Chưa resolve thì không rollback")

        # 2. Resolution WITHOUT regression_case or WITHOUT regression_verified=True MUST fail!
        reg_case = build_qa_regression_case(in_prog)
        with self.assertRaises(ValueError):
            self.store.resolve_qa_ticket(
                tid,
                resolved_by="eng-01",
                resolution_note="Đã sửa truy vấn nhưng quên đính kèm ca kiểm thử.",
                regression_case=None,
                regression_verified=True,
            )
        with self.assertRaises(ValueError):
            self.store.resolve_qa_ticket(
                tid,
                resolved_by="eng-01",
                resolution_note="Đã đính kèm ca kiểm thử nhưng chưa chạy xác minh.",
                regression_case=reg_case,
                regression_verified=False,
            )

        # 3. Resolution WITH regression_case AND regression_verified=True succeeds!
        resolved = self.store.resolve_qa_ticket(
            tid,
            resolved_by="eng-01",
            resolution_note="Đã cập nhật query builder và chạy pass regression SP-AIR-01.",
            regression_case=reg_case,
            regression_verified=True,
            fix_commit_or_ref="fix/sp-air-01-query",
        )
        self.assertEqual(resolved["status"], "resolved")
        self.assertTrue(resolved["regression_verified"])
        self.assertEqual(resolved["fix_commit_or_ref"], "fix/sp-air-01-query")
        self.assertEqual(resolved["regression_case"]["case_id"], reg_case["case_id"])

        # Resolved ticket cannot be silently re-triaged without rollback.
        with self.assertRaises(ValueError):
            self.store.review_qa_ticket(
                tid, status="triaged", reviewer_id="eng-02", note="Thử mở lại trực tiếp"
            )

        # 4. Rollback transitions resolved -> rolled_back, resets regression_verified=False, records audit trail.
        rolled_back = self.store.rollback_qa_ticket(
            tid,
            actor_id="qa-lead",
            reason="Phát hiện tụt recall trên nhóm câu hỏi bảo hành liên quan.",
        )
        self.assertEqual(rolled_back["status"], "rolled_back")
        self.assertFalse(rolled_back["regression_verified"])
        history = rolled_back["provenance"]["rollback_history"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["actor_id"], "qa-lead")
        self.assertEqual(history[0]["previous_fix_ref"], "fix/sp-air-01-query")

    def test_judge_feedback_opt_in_qa_hook_preserves_default_behavior(self):
        # Default include_qa_tickets=False creates zero QA tickets (100% backward-compatible).
        r_default = JF.publish_findings(
            self.store,
            [_finding("runtime_failure", criterion_id="J08"), _finding("tool_failure")],
            run_manifest=MANIFEST,
            scenarios_dir=self.scenarios,
        )
        self.assertEqual(r_default.qa_tickets, [])
        self.assertEqual(self.store.qa_tickets(), [])

        # Opt-in include_qa_tickets=True creates QA tickets for runtime_failure & tool_failure,
        # while still blocking simulator_defect!
        r_opt_in = JF.publish_findings(
            self.store,
            [
                _finding("runtime_failure", finding_id="sjf_rt_2", criterion_id="J08"),
                _finding("business_guard", finding_id="sjf_bg_2"),
                _finding("simulator_defect", finding_id="sjf_sim_2", criterion_id="J10"),
            ],
            run_manifest=MANIFEST,
            scenarios_dir=self.scenarios,
            include_qa_tickets=True,
        )
        self.assertEqual(len(r_opt_in.qa_tickets), 2)
        self.assertEqual(self.store.qa_ticket_count(), 2)
        causes = {t["cause"] for t in self.store.qa_tickets()}
        self.assertEqual(causes, {"runtime_failure", "business_guard"})


class CliAndApiQaTicketTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.scenarios = self.root / "dev_scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "DEV-08.json").write_text(
            json.dumps({"scenario_id": "DEV-08", "calls": {"call_1": {}}}),
            encoding="utf-8",
        )
        self.db_path = self.root / "improvement.sqlite3"
        self.app = create_app(Settings(improvement_db=self.db_path))
        self.request = SimpleNamespace(app=self.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_qa_ingest_review_resolve_and_rollback(self):
        findings_path = self.root / "findings.jsonl"
        findings_path.write_text(
            "\n".join(
                json.dumps(item, ensure_ascii=False)
                for item in (
                    _finding("tool_failure", finding_id="sjf_cli_tool"),
                    _finding("simulator_defect", finding_id="sjf_cli_sim", criterion_id="J10"),
                )
            ) + "\n",
            encoding="utf-8",
        )
        buf = StringIO()
        with redirect_stdout(buf):
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "qa", "ingest-findings",
                    "--findings", str(findings_path),
                    "--scenarios", str(self.scenarios),
                ]),
                0,
            )
        ingest_out = json.loads(buf.getvalue())
        self.assertEqual(ingest_out["created"], 1)
        self.assertEqual(ingest_out["skipped_harness"], 1)
        ticket_id = ingest_out["ticket_ids"][0]

        # CLI resolve without --regression-verified MUST raise ValueError.
        reg_file = self.root / "reg_case.json"
        reg_file.write_text(
            json.dumps({"case_id": "reg_cli_01", "suite": "technical_qa_regression", "expect": {"ok": True}}),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            cli_main([
                "--db", str(self.db_path),
                "qa", "resolve", ticket_id,
                "--resolved-by", "cli-eng",
                "--note", "Chưa chạy regression",
                "--regression-case", str(reg_file),
            ])

        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "qa", "review", ticket_id,
                    "--status", "in_progress",
                    "--reviewer", "cli-eng",
                    "--note", "Đang sửa lỗi gọi công cụ",
                ]),
                0,
            )
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "qa", "resolve", ticket_id,
                    "--resolved-by", "cli-eng",
                    "--note", "Đã sửa và chạy pass regression",
                    "--regression-case", str(reg_file),
                    "--regression-verified",
                    "--fix-ref", "commit:abc1234",
                ]),
                0,
            )
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "qa", "rollback", ticket_id,
                    "--actor", "cli-qa",
                    "--reason", "Phát hiện lỗi phụ trên môi trường staging",
                ]),
                0,
            )

        with ImprovementStore(self.db_path) as store:
            final_ticket = store.qa_ticket(ticket_id)
            self.assertEqual(final_ticket["status"], "rolled_back")
            self.assertFalse(final_ticket["regression_verified"])

    def test_api_qa_endpoints_and_openapi_invariance(self):
        # OpenAPI schema must gain zero new operations from /improvement/qa-tickets routes.
        schema = self.app.openapi()
        self.assertFalse([p for p in schema["paths"] if p.startswith("/improvement/qa-tickets")])

        route_methods = {
            (getattr(route, "path", None), method)
            for route in api_improvement.router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        for expected in (
            ("/improvement/qa-tickets", "GET"),
            ("/improvement/qa-tickets", "POST"),
            ("/improvement/qa-tickets/{ticket_id}", "GET"),
            ("/improvement/qa-tickets/{ticket_id}/review", "POST"),
            ("/improvement/qa-tickets/{ticket_id}/resolve", "POST"),
            ("/improvement/qa-tickets/{ticket_id}/rollback", "POST"),
        ):
            self.assertIn(expected, route_methods)

        # Harness defect refused at API boundary with 422.
        with self.assertRaises(ApiError) as harness_err:
            api_improvement.create_qa_ticket(
                self.request,
                api_improvement.QaTicketCreateInput(
                    cause="simulator_defect",
                    summary="Simulator lỗi kịch bản",
                    reporter_id="qa-api",
                ),
            )
        self.assertEqual(harness_err.exception.status_code, 422)

        # Create guard-blocked ticket with PII -> PII masked automatically.
        created = api_improvement.create_qa_ticket(
            self.request,
            api_improvement.QaTicketCreateInput(
                cause="business_guard",
                exposure="guard_blocked",
                severity="high",
                conversation_id="conv-001",
                turn_ref="turn-2",
                summary="Output guard chặn nháp lộ số 0987654321 của khách.",
                reporter_id="output-guard",
                tool_name="order.create",
                reason_code="pii_in_draft",
            ),
        )
        self.assertTrue(created["created"])
        ticket = created["ticket"]
        tid = ticket["id"]
        self.assertEqual(ticket["exposure"], "guard_blocked")
        self.assertEqual(ticket["subsystem"], "guardrail")
        self.assertNotIn("0987654321", json.dumps(ticket, ensure_ascii=False))

        # Review -> Resolve without verification (409) -> Resolve with verification -> Rollback.
        reviewed = api_improvement.review_qa_ticket(
            self.request,
            tid,
            api_improvement.QaTicketReviewInput(
                status="triaged",
                reviewer_id="qa-api",
                note="Đã xác nhận guard chặn đúng ở bản nháp.",
            ),
        )
        self.assertEqual(reviewed["ticket"]["status"], "triaged")

        with self.assertRaises(ApiError) as resolve_err:
            api_improvement.resolve_qa_ticket(
                self.request,
                tid,
                api_improvement.QaTicketResolveInput(
                    resolved_by="eng-api",
                    resolution_note="Thử đóng mà chưa verify regression",
                    regression_case={"case_id": "reg_api_1"},
                    regression_verified=False,
                ),
            )
        self.assertEqual(resolve_err.exception.status_code, 409)

        resolved = api_improvement.resolve_qa_ticket(
            self.request,
            tid,
            api_improvement.QaTicketResolveInput(
                resolved_by="eng-api",
                resolution_note="Đã thắt chặt prompt sinh nháp và kiểm chứng regression.",
                regression_case={"case_id": "reg_api_1", "expect": {"pii_blocked": True}},
                regression_verified=True,
                fix_commit_or_ref="pr#42",
            ),
        )
        self.assertEqual(resolved["ticket"]["status"], "resolved")
        self.assertTrue(resolved["ticket"]["regression_verified"])

        rolled = api_improvement.rollback_qa_ticket(
            self.request,
            tid,
            api_improvement.QaTicketRollbackInput(
                actor_id="qa-api",
                reason="Cần kiểm tra thêm trường hợp số điện thoại quốc tế.",
            ),
        )
        self.assertEqual(rolled["ticket"]["status"], "rolled_back")

        listed = api_improvement.list_qa_tickets(
            self.request, status="rolled_back", subsystem="guardrail", exposure="guard_blocked", limit=20, offset=0
        )
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["tickets"][0]["id"], tid)


if __name__ == "__main__":
    unittest.main()
