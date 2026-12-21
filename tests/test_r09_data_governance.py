"""Deterministic regression tests for R09: Data Governance (0 LLM calls)."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.cli import main as cli_main
from ecommerce_callcenter_agent.improvement.feedback import (
    build_operator_feedback,
    ingest_feedback,
    record_operator_signal,
)
from ecommerce_callcenter_agent.improvement.governance import (
    check_synthetic_opt_in,
    purge_improvement_data,
    tombstone_hash,
)
from ecommerce_callcenter_agent.improvement.lessons import (
    promotion_review,
    skill_candidate_from_lesson,
)
from ecommerce_callcenter_agent.improvement.models import EvidenceRef, Exemplar, FeedbackEvent
from ecommerce_callcenter_agent.improvement.qa_tickets import (
    ingest_technical_findings,
    ticket_from_guard_event,
)
from ecommerce_callcenter_agent.improvement.service import ImprovementService
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from scripts.improvement import improvement_purge
from scripts.judge import run_judge_eval


def _write_dev_trace(
    root: Path,
    *,
    run_id: str = "dev-r09",
    scenario_id: str = "DEV-R09",
    order_id: str = "OD900001",
    subdir: str = "dev_run",
) -> tuple[Path, Path, Path]:
    base = root / subdir
    scenarios = base / "scenarios"
    scenarios.mkdir(parents=True, exist_ok=True)
    trace = base / "full.jsonl"
    report = base / "report.json"

    scenarios.joinpath(f"{scenario_id}.json").write_text(
        json.dumps(
            {
                "scenario_id": scenario_id,
                "customer_phone": "0900000000",
                "customer_name": "Lan",
                "calls": {
                    "call_1": {
                        "channel": "hotline",
                        "customer_turns": ["Giá cao quá, mình muốn đặt luôn"],
                        "success_if": {
                            "tool_called": "order.create",
                            "args_match": {"sku": "SKU-1"},
                        },
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    rows = [
        {
            "run_id": run_id,
            "config": "full",
            "scenario_id": scenario_id,
            "call": "call_1",
            "turn": 1,
            "customer_text": "Giá cao quá, mình muốn đặt luôn",
            "customer_input_mode": "clean",
            "agent_text": f"Em đã xác nhận đơn {order_id}.",
            "tool_calls": [
                {
                    "name": "order.create",
                    "args": {"sku": "SKU-1", "customer_phone": "0900000000"},
                    "result": {"order_id": order_id},
                }
            ],
            "claims": [],
            "questions": [],
            "memory_writes": [],
            "latency": {"ttft_ms": 1, "total_ms": 1},
        },
        {
            "run_id": run_id,
            "config": "full",
            "scenario_id": scenario_id,
            "call": "call_1",
            "turn": 2,
            "customer_text": "",
            "customer_input_mode": "clean",
            "agent_text": "Cảm ơn anh chị.",
            "tool_calls": [],
            "claims": [],
            "questions": [],
            "memory_writes": [],
            "latency": {"ttft_ms": 1, "total_ms": 1},
        },
    ]
    trace.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    from evals.reference_eval import evaluate, load_scenarios, load_trace

    report.write_text(
        json.dumps(
            {
                "n_scenarios": 1,
                "system": evaluate(
                    load_scenarios(str(scenarios)),
                    load_trace(str(trace)),
                ),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return trace, scenarios, report


def _sample_exemplar(proposal_id: str, *, intent: str = "price_objection") -> Exemplar:
    return Exemplar(
        id=proposal_id,
        intent=intent,
        tags=["price", "confirm"],
        situation="Khách băn khoăn về giá trước khi chốt đơn.",
        customer_utterance_pattern="Giá hơi cao.",
        agent_response_pattern="Em xác nhận lại nhu cầu và thông số sản phẩm trước khi lên đơn.",
        strategy=["Hỏi lại nhu cầu", "Xác nhận thông tin"],
        guardrails=["Không tự ý giảm giá ngoài chính sách"],
        source_refs=[
            EvidenceRef(
                run_id="dev-approved",
                scenario_id="DEV-APPROVED",
                call="call_1",
                turn=1,
                evidence_ref="trace#DEV-APPROVED/call_1/turn/1",
            )
        ],
    )


class SyntheticOptInGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.trace, self.scenarios, self.report = _write_dev_trace(self.root)
        self.db_path = self.root / "improvement.sqlite3"

    def tearDown(self):
        self._tmp.cleanup()

    def test_check_synthetic_opt_in_flag_env_and_frozen_btc_block(self):
        with self.assertRaisesRegex(ValueError, "--c5-synthetic"):
            check_synthetic_opt_in(synthetic_authorized=False, env={})

        for val in ("false", "0", "no", ""):
            with self.assertRaises(ValueError):
                check_synthetic_opt_in(
                    synthetic_authorized=False,
                    env={"C5_SYNTHETIC_AUTHORIZED": val},
                )

        flag_res = check_synthetic_opt_in(
            synthetic_authorized=True,
            env={},
            scenarios_dir=self.scenarios,
        )
        self.assertTrue(flag_res["authorized"])
        self.assertEqual(flag_res["via"], "flag")
        self.assertEqual(flag_res["scenario_ids"], ["DEV-R09"])

        for val in ("true", "1", "yes", "TRUE"):
            env_res = check_synthetic_opt_in(
                synthetic_authorized=False,
                env={"C5_SYNTHETIC_AUTHORIZED": val},
                scenarios_dir=self.scenarios,
            )
            self.assertTrue(env_res["authorized"])
            self.assertEqual(env_res["via"], "env")

        # Even with explicit opt-in, frozen BTC public_sample MUST be blocked.
        frozen_sample = Path("dataset/btc/test_set/public_sample")
        if frozen_sample.is_dir():
            with self.assertRaisesRegex(ValueError, "Frozen"):
                check_synthetic_opt_in(
                    synthetic_authorized=True,
                    scenarios_dir=frozen_sample,
                )

    def test_library_apis_preserve_backward_compat_and_enforce_when_requested(self):
        with ImprovementStore(self.db_path) as store:
            # Default require_opt_in=False stays compatible with existing callers.
            res = ingest_feedback(store, self.trace, self.scenarios, self.report)
            self.assertEqual(res["feedback_total"], 2)

            # Strict opt-in fails without authorization, succeeds when authorized.
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("C5_SYNTHETIC_AUTHORIZED", None)
                with self.assertRaises(ValueError):
                    ingest_feedback(
                        store, self.trace, self.scenarios, self.report,
                        require_opt_in=True,
                    )
                with self.assertRaises(ValueError):
                    record_operator_signal(
                        store,
                        {
                            "source_type": "system",
                            "kind": "knowledge_gap",
                            "question": "Bảo hành bao lâu?",
                            "description": "Thiếu thông tin bảo hành",
                            "reporter_id": "test",
                        },
                        require_opt_in=True,
                    )
                pub_blocked = JF.publish_findings(
                    store, [], scenarios_dir=self.scenarios, require_opt_in=True
                )
                self.assertIsNotNone(pub_blocked.blocked)
                qa_blocked = ingest_technical_findings(
                    store, [], scenarios_dir=self.scenarios, require_opt_in=True
                )
                self.assertIsNotNone(qa_blocked["blocked"])

            pub_ok = JF.publish_findings(
                store, [], scenarios_dir=self.scenarios,
                synthetic_authorized=True, require_opt_in=True,
            )
            self.assertIsNone(pub_ok.blocked)

    def test_cli_c5_synthetic_and_run_judge_eval_publish_gate(self):
        # 1. improvement.cli --c5-synthetic works and C5_REQUIRE_SYNTHETIC_OPT_IN enforces it.
        out = StringIO()
        with patch.dict(os.environ, {"C5_REQUIRE_SYNTHETIC_OPT_IN": "true"}):
            os.environ.pop("C5_SYNTHETIC_AUTHORIZED", None)
            with self.assertRaises(ValueError):
                cli_main([
                    "--db", str(self.db_path),
                    "feedback", "ingest",
                    "--trace", str(self.trace),
                    "--scenarios", str(self.scenarios),
                    "--eval-report", str(self.report),
                ])
            with redirect_stdout(out):
                rc = cli_main([
                    "--db", str(self.db_path),
                    "feedback", "ingest",
                    "--trace", str(self.trace),
                    "--scenarios", str(self.scenarios),
                    "--eval-report", str(self.report),
                    "--c5-synthetic",
                ])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["feedback_total"], 2)

        # 2. run_judge_eval.py --publish-feedback refuses without --c5-synthetic before calling LLM!
        err = StringIO()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("C5_SYNTHETIC_AUTHORIZED", None)
            with patch(
                "ecommerce_callcenter_agent.evaluation.semantic_judge.evaluator.default_client"
            ) as mock_client, redirect_stderr(err):
                rc = run_judge_eval.main([
                    "--trace", str(self.trace),
                    "--scenarios", str(self.scenarios),
                    "--publish-feedback",
                    "--improvement-db", str(self.db_path),
                ])
            self.assertEqual(rc, 3)
            self.assertIn("--c5-synthetic", err.getvalue())
            mock_client.assert_not_called()


class PurgeRetentionAndTombstoneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "improvement.sqlite3"
        self.store = ImprovementStore(self.db_path)

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def _seed_approved_release(self) -> tuple[str, str, str]:
        trace, scenarios, report = _write_dev_trace(
            self.root, run_id="dev-approved", scenario_id="DEV-APPROVED",
            order_id="OD910001", subdir="approved_run",
        )
        ingest_feedback(self.store, trace, scenarios, report)
        fb_ids = [row["id"] for row in self.store.feedback(run_id="dev-approved")]
        ex = _sample_exemplar("prop_approved_01")
        self.store.create_proposal(ex, "Verified exemplar", fb_ids)
        self.store.review("prop_approved_01", "approve", "human-rev", "Approved for release")

        # Also create an approved skill in the release.
        lesson_sig = record_operator_signal(
            self.store,
            {
                "source_type": "system",
                "kind": "repeat_question",
                "severity": "high",
                "conversation_id": "judge:dev-approved:DEV-APPROVED@full#seed1",
                "turn_ref": "call_1#turn1",
                "description": "Khách đã nói nhu cầu nhưng agent hỏi lại.",
                "expected_behavior": "Đọc Call Brief trước khi hỏi lại.",
                "reporter_id": "llm_judge",
                "payload": {
                    "root_cause_hint": "memory_usage_failure",
                    "judge_provenance": {
                        "run_id": "dev-approved",
                        "scenario_id": "DEV-APPROVED",
                    },
                },
            },
        )
        lesson = self.store.lesson(lesson_sig["lesson"]["id"])
        rev = promotion_review(lesson, existing_skill_names=set())
        self.assertTrue(rev["passed"], rev)
        skill = self.store.create_skill_candidate(skill_candidate_from_lesson(lesson, rev))
        self.store.review_skill_candidate(
            skill["id"], decision="approved", reviewer_id="human-rev", note="Approved skill"
        )

        rel = self.store.create_release(
            "c5-v1", ["prop_approved_01"], "human-rev", skill_ids=[skill["id"]]
        )
        self.store.activate("c5-v1", "human-rev", "Activate test release")
        return rel["manifest"]["release_id"], "prop_approved_01", skill["id"]

    def test_preview_by_default_does_not_mutate_and_apply_cleans_orphans_preserving_releases(self):
        release_id, approved_prop_id, approved_skill_id = self._seed_approved_release()

        # Seed a pending proposal + feedback for run_id="dev-pending"
        trace_p, scen_p, rep_p = _write_dev_trace(
            self.root, run_id="dev-pending", scenario_id="DEV-PENDING",
            order_id="OD920001", subdir="pending_run",
        )
        ingest_feedback(self.store, trace_p, scen_p, rep_p)
        pending_fb_ids = [row["id"] for row in self.store.feedback(run_id="dev-pending")]
        self.store.create_proposal(
            _sample_exemplar("prop_pending_01", intent="order_confirmation"),
            "Pending exemplar",
            pending_fb_ids,
        )

        # Seed a shared knowledge gap with 2 distinct conversations (one will be purged, one kept).
        g1 = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "knowledge_gap",
                "conversation_id": "conv-erase-01",
                "turn_ref": "turn-1",
                "question": "Bảo hành máy lọc bao lâu?",
                "description": "Thiếu thời hạn bảo hành ở conv-erase-01",
                "reporter_id": "op-1",
            },
        )
        g2 = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "knowledge_gap",
                "conversation_id": "conv-keep-02",
                "turn_ref": "turn-1",
                "question": "Bảo hành máy lọc bao lâu?",
                "description": "Thiếu thời hạn bảo hành ở conv-keep-02",
                "reporter_id": "op-2",
            },
        )
        shared_gap_id = g1["gap"]["id"]
        self.assertEqual(shared_gap_id, g2["gap"]["id"])
        self.assertEqual(self.store.gap(shared_gap_id)["occurrence_count"], 2)

        # Seed an open gap + open lesson + unapproved skill_candidate solely for conv-erase-01
        orphan_gap = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "knowledge_gap",
                "conversation_id": "conv-erase-01",
                "turn_ref": "turn-2",
                "question": "Đổi trả hàng lỗi thế nào?",
                "description": "Thiếu quy trình đổi trả hàng lỗi",
                "reporter_id": "op-1",
            },
        )
        orphan_gap_id = orphan_gap["gap"]["id"]

        orphan_lesson_sig = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "handoff_reason",
                "severity": "high",
                "conversation_id": "conv-erase-01",
                "turn_ref": "turn-3",
                "description": "Agent chuyển người muộn khi khách yêu cầu gặp quản lý.",
                "expected_behavior": "Chuyển người ngay khi khách yêu cầu.",
                "reporter_id": "op-1",
            },
        )
        orphan_lesson = self.store.lesson(orphan_lesson_sig["lesson"]["id"])
        rev_orphan = promotion_review(orphan_lesson, existing_skill_names={"khong-hoi-lai-thong-tin"})
        self.assertTrue(rev_orphan["passed"], rev_orphan)
        orphan_skill = self.store.create_skill_candidate(
            skill_candidate_from_lesson(orphan_lesson, rev_orphan)
        )

        # Seed a QA ticket for conv-erase-01
        qa_t = ticket_from_guard_event(
            {
                "cause": "business_guard",
                "conversation_id": "conv-erase-01",
                "turn_ref": "turn-4",
                "summary": "Guard chặn nháp lộ thông tin.",
                "reporter_id": "guard",
            }
        )
        self.store.upsert_qa_ticket(qa_t)

        # 1) Preview via CLI scripts/improvement/improvement_purge.py (default apply=False) MUST NOT mutate DB!
        buf = StringIO()
        with redirect_stdout(buf):
            rc = improvement_purge.main([
                "--db", str(self.db_path),
                "--conversation-id", "conv-erase-01",
                "--json",
            ])
        self.assertEqual(rc, 0)
        preview = json.loads(buf.getvalue())
        self.assertTrue(preview["dry_run"])
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["counts"]["operator_feedback"], 3)
        self.assertEqual(preview["counts"]["qa_tickets"], 1)
        self.assertEqual(preview["counts"]["knowledge_gaps_deleted"], 1)
        self.assertEqual(preview["counts"]["knowledge_gaps_updated"], 1)
        self.assertEqual(preview["counts"]["lessons_deleted"], 1)
        self.assertEqual(preview["counts"]["skill_candidates_deleted"], 1)

        # Verify DB is completely untouched after preview!
        self.assertEqual(self.store.operator_feedback_count(conversation_id="conv-erase-01"), 3)
        self.assertEqual(self.store.qa_ticket_count(), 1)
        self.assertEqual(self.store.gap(shared_gap_id)["occurrence_count"], 2)
        self.assertEqual(self.store.gap(orphan_gap_id)["status"], "open")

        # 2) Apply purge for conv-erase-01 via CLI `improvement.cli purge --apply`
        apply_buf = StringIO()
        with redirect_stdout(apply_buf):
            rc2 = cli_main([
                "--db", str(self.db_path),
                "purge",
                "--conversation-id", "conv-erase-01",
                "--actor", "dpo-01",
                "--reason", "retention_cleanup",
                "--apply",
            ])
        self.assertEqual(rc2, 0)
        applied = json.loads(apply_buf.getvalue())
        self.assertFalse(applied["dry_run"])
        self.assertTrue(applied["applied"])

        self.assertEqual(self.store.operator_feedback_count(conversation_id="conv-erase-01"), 0)
        self.assertEqual(self.store.operator_feedback_count(conversation_id="conv-keep-02"), 1)
        self.assertEqual(self.store.qa_ticket_count(), 0)
        self.assertEqual(self.store.gap(shared_gap_id)["occurrence_count"], 1)
        with self.assertRaises(KeyError):
            self.store.gap(orphan_gap_id)
        with self.assertRaises(KeyError):
            self.store.lesson(orphan_lesson["id"])
        with self.assertRaises(KeyError):
            self.store.skill_candidate(orphan_skill["id"])

        # 3) Purge pending run AND attempt purge matching approved run:
        # pending proposal is deleted, while immutable approved release & skill stay intact!
        res_pending = purge_improvement_data(
            self.store, run_id="dev-pending", apply=True
        )
        self.assertEqual(res_pending["counts"]["feedback_events"], 2)
        self.assertEqual(res_pending["counts"]["proposals_deleted"], 1)
        with self.assertRaises(KeyError):
            self.store.proposal("prop_pending_01")

        res_approved = purge_improvement_data(
            self.store, run_id="dev-approved", apply=True
        )
        self.assertEqual(res_approved["counts"]["proposals_preserved_approved"], 1)
        self.assertEqual(res_approved["counts"]["skill_candidates_preserved_approved"], 1)
        self.assertEqual(self.store.active_release_id(), release_id)
        self.assertEqual(self.store.proposal(approved_prop_id)["status"], "approved")
        self.assertEqual(self.store.skill_candidate(approved_skill_id)["status"], "approved")
        service = ImprovementService(self.store, "c5-v1")
        text, ids = service.retrieve_for_turn("Giá này cao quá")
        self.assertIn(approved_prop_id, ids)
        self.assertIsNotNone(text)
        skill_text, skill_ids = service.retrieve_for_turn(
            "Khách quay lại trong cùng một hành trình đã xác nhận thông tin ở lượt trước"
        )
        self.assertIn(approved_skill_id, skill_ids)
        self.assertIsNotNone(skill_text)

    def test_older_than_days_purge(self):
        old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat(timespec="seconds")
        fresh_ts = datetime.now(timezone.utc).isoformat(timespec="seconds")

        self.store.ingest_feedback(
            FeedbackEvent(
                id="fb_old",
                source_type="auto_eval",
                run_id="run-old",
                scenario_id="SCEN-OLD",
                call="call_1",
                turn=1,
                signal_name="task_success",
                signal_value="pass",
                evidence_ref="trace#old",
                dedupe_key="dk_old",
                created_at=old_ts,
            )
        )
        self.store.ingest_feedback(
            FeedbackEvent(
                id="fb_fresh",
                source_type="auto_eval",
                run_id="run-fresh",
                scenario_id="SCEN-FRESH",
                call="call_1",
                turn=1,
                signal_name="task_success",
                signal_value="pass",
                evidence_ref="trace#fresh",
                dedupe_key="dk_fresh",
                created_at=fresh_ts,
            )
        )

        preview = purge_improvement_data(self.store, older_than_days=30, apply=False)
        self.assertEqual(preview["counts"]["feedback_events"], 1)
        self.assertEqual(preview["affected"]["feedback_event_ids"], ["fb_old"])
        self.assertEqual(len(self.store.feedback()), 2)

        applied = purge_improvement_data(self.store, older_than_days=30, apply=True)
        self.assertEqual(applied["counts"]["feedback_events"], 1)
        remaining = self.store.feedback()
        self.assertEqual([r["id"] for r in remaining], ["fb_fresh"])

    def test_qt06_tombstone_blocks_replay_across_all_ingestion_paths_without_storing_pii(self):
        trace, scenarios, report = _write_dev_trace(
            self.root, run_id="run-qt06", scenario_id="SCEN-QT06",
            order_id="OD930001", subdir="qt06_run",
        )
        ingest_feedback(self.store, trace, scenarios, report)
        record_operator_signal(
            self.store,
            {
                "source_type": "customer",
                "kind": "knowledge_gap",
                "conversation_id": "conv-qt06-secret-0912345678",
                "turn_ref": "turn-1",
                "question": "Bảo hành bao lâu?",
                "description": "Khách hỏi bảo hành.",
                "reporter_id": "op",
            },
        )
        self.store.upsert_qa_ticket(
            ticket_from_guard_event(
                {
                    "cause": "tool_failure",
                    "conversation_id": "conv-qt06-secret-0912345678",
                    "run_id": "run-qt06",
                    "scenario_id": "SCEN-QT06",
                    "summary": "Tool timeout.",
                    "reporter_id": "rt",
                }
            )
        )

        # Purge with QT-06 --tombstone for both conversation_id and scenario_id
        buf = StringIO()
        with redirect_stdout(buf):
            rc = improvement_purge.main([
                "--db", str(self.db_path),
                "--conversation-id", "conv-qt06-secret-0912345678",
                "--tombstone",
                "--actor", "dpo",
                "--reason", "QT-06 customer erasure 0912345678",
                "--apply",
                "--json",
            ])
        self.assertEqual(rc, 0)
        res_conv = json.loads(buf.getvalue())
        self.assertEqual(res_conv["counts"]["tombstones"], 1)

        res_scen = purge_improvement_data(
            self.store,
            scenario_id="SCEN-QT06",
            tombstone=True,
            actor_id="dpo",
            reason="QT-06 scenario restriction",
            apply=True,
        )
        self.assertEqual(res_scen["counts"]["tombstones"], 1)

        # Tombstone table MUST contain ONLY opaque SHA-256 hashes, NEVER raw IDs or PII!
        tombstones = self.store.tombstones()
        self.assertEqual(len(tombstones), 2)
        blob = json.dumps(tombstones, ensure_ascii=False)
        self.assertNotIn("conv-qt06-secret", blob)
        self.assertNotIn("0912345678", blob)
        self.assertNotIn("SCEN-QT06", blob)
        hashes = {row["target_hash"] for row in tombstones}
        self.assertEqual(
            hashes,
            {
                tombstone_hash("conversation_id", "conv-qt06-secret-0912345678"),
                tombstone_hash("scenario_id", "SCEN-QT06"),
            },
        )

        # Replay 1: feedback.ingest_feedback + store.ingest_feedback MUST skip tombstoned scenario_id!
        replay_fb = ingest_feedback(self.store, trace, scenarios, report)
        self.assertEqual(replay_fb["feedback_total"], 0)
        self.assertEqual(self.store.feedback(), [])

        # Replay 2: operator_feedback + record_operator_signal + judge_feedback MUST skip!
        added_op, op_row = self.store.record_operator_feedback(
            build_operator_feedback(
                {
                    "source_type": "customer",
                    "kind": "knowledge_gap",
                    "conversation_id": "conv-qt06-secret-0912345678",
                    "question": "Bảo hành bao lâu?",
                    "description": "Replay old feedback",
                    "reporter_id": "op",
                }
            )
        )
        self.assertFalse(added_op)
        self.assertTrue(op_row.get("tombstoned"))
        self.assertEqual(self.store.operator_feedback(), [])

        sig_res = record_operator_signal(
            self.store,
            {
                "source_type": "system",
                "kind": "knowledge_gap",
                "conversation_id": "judge:run-qt06:SCEN-QT06@full#seed1",
                "question": "Bảo hành bao lâu?",
                "description": "Replay via judge conversation_id",
                "reporter_id": "llm_judge",
                "payload": {"judge_provenance": {"run_id": "run-qt06", "scenario_id": "SCEN-QT06"}},
            },
        )
        self.assertFalse(sig_res["created"])
        self.assertTrue(sig_res.get("tombstoned"))
        self.assertEqual(self.store.gaps(), [])

        ledger = self.root / "published.jsonl"
        pub_res = JF.publish_findings(
            self.store,
            [
                {
                    "finding_id": "f_qt06",
                    "criterion_id": "J04",
                    "cause": "knowledge_gap",
                    "confirmation": "verified",
                    "run_id": "run-qt06",
                    "scenario_id": "SCEN-QT06",
                    "journey_id": "SCEN-QT06@full#seed1",
                    "call": "call_1",
                    "turn": 1,
                    "observed": "Thiếu điều kiện bảo hành",
                    "expected": "Nêu rõ điều kiện",
                    "evidence_refs": ["SCEN-QT06#call_1#turn1"],
                }
            ],
            scenarios_dir=scenarios,
            ledger_path=ledger,
        )
        self.assertEqual(pub_res.published, 0)
        self.assertEqual(pub_res.skipped_tombstoned, 1)
        self.assertFalse(ledger.exists())

        # Replay 3: qa_tickets (store.upsert_qa_ticket & ingest_technical_findings) MUST skip!
        qa_created, qa_row = self.store.upsert_qa_ticket(
            ticket_from_guard_event(
                {
                    "cause": "tool_failure",
                    "conversation_id": "conv-qt06-secret-0912345678",
                    "summary": "Replay tool timeout",
                    "reporter_id": "rt",
                }
            )
        )
        self.assertFalse(qa_created)
        self.assertTrue(qa_row.get("tombstoned"))
        qa_rep = ingest_technical_findings(
            self.store,
            [
                {
                    "finding_id": "f_qt06_qa",
                    "criterion_id": "J08",
                    "cause": "tool_failure",
                    "confirmation": "verified",
                    "run_id": "run-qt06",
                    "scenario_id": "SCEN-QT06",
                    "journey_id": "SCEN-QT06@full#seed1",
                    "call": "call_1",
                    "turn": 1,
                    "observed": "order.create timeout",
                    "expected": "Không báo thành công giả",
                    "evidence_refs": ["SCEN-QT06#call_1#turn1"],
                    "routing": "technical_review",
                }
            ],
            scenarios_dir=scenarios,
        )
        self.assertEqual(qa_rep["created"], 0)
        self.assertEqual(qa_rep["skipped_tombstoned"], 1)
        self.assertEqual(self.store.qa_tickets(), [])

        # Non-tombstoned conversation still ingests cleanly!
        ok_sig = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "knowledge_gap",
                "conversation_id": "conv-normal-999",
                "question": "Phí giao hàng bao nhiêu?",
                "description": "Thiếu biểu phí giao hàng",
                "reporter_id": "op",
            },
        )
        self.assertTrue(ok_sig["created"])
        self.assertEqual(self.store.operator_feedback_count(), 1)

    def test_artifact_cleanup_preview_and_apply_in_temporary_directory(self):
        art_dir = self.root / "artifacts"
        run_subdir = art_dir / "run-erase-1"
        run_subdir.mkdir(parents=True)
        run_file = run_subdir / "full.jsonl"
        run_file.write_text(
            json.dumps({"run_id": "run-erase-1", "scenario_id": "SCEN-1"}) + "\n",
            encoding="utf-8",
        )

        mixed_jsonl = art_dir / "published_feedback.jsonl"
        mixed_jsonl.write_text(
            "\n".join([
                json.dumps({"finding_id": "f1", "run_id": "run-erase-1", "scenario_id": "SCEN-1"}),
                json.dumps({"finding_id": "f2", "run_id": "run-keep-2", "scenario_id": "SCEN-2"}),
            ]) + "\n",
            encoding="utf-8",
        )

        keep_file = art_dir / "keep_report.json"
        keep_file.write_text(json.dumps({"run_id": "run-keep-2"}), encoding="utf-8")

        preview = purge_improvement_data(
            self.store,
            run_id="run-erase-1",
            apply=False,
            artifacts_dirs=[art_dir],
        )
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["counts"]["artifact_files"], 1)
        self.assertEqual(preview["counts"]["artifact_entries"], 2)
        self.assertTrue(run_file.exists())
        self.assertEqual(len(mixed_jsonl.read_text(encoding="utf-8").splitlines()), 2)

        applied = purge_improvement_data(
            self.store,
            run_id="run-erase-1",
            apply=True,
            artifacts_dirs=[art_dir],
        )
        self.assertTrue(applied["applied"])
        self.assertFalse(run_file.exists())
        remaining_lines = [
            json.loads(line)
            for line in mixed_jsonl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual([row["finding_id"] for row in remaining_lines], ["f2"])
        self.assertTrue(keep_file.exists())


if __name__ == "__main__":
    unittest.main()
