"""Judge findings into C.5: routing, idempotency, and what is not allowed through.

These are the acceptance tests for the integration the plan asks for, and they are written
as refusals wherever a refusal is the requirement: a simulator defect must not become a
lesson, a frozen test-set trace must not become development feedback, a republish must not
create a second task, and nothing may become active without a human.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.evaluation.semantic_judge.contracts import CAUSES
from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

MANIFEST = {"judge_model": "summary", "rubric_version": "sj-1.0.0",
            "rubric_hash": "abc123", "prompt_version": "sj-prompt-1",
            "judged_at": "2026-11-27T00:00:00Z"}


def finding(cause: str, **overrides) -> dict:
    base = {
        "finding_id": f"sjf_{cause}",
        "criterion_id": "J04", "score": 1, "status": "evaluated", "cause": cause,
        "confirmation": "suspected", "severity": "medium", "run_id": "sim-test",
        "variant": "full", "seed": 1, "scenario_id": "DEV-01",
        "journey_id": "DEV-01@full#seed1", "call": "call_1", "turn": 2,
        "observed": "Agent không trả lời được điều kiện bảo hành máy lọc không khí",
        "expected": "Trả lời theo chính sách bảo hành",
        "evidence_refs": ["DEV-01#call_1#turn2"],
        "suspected_cause": cause,
        "recommended_action": "Bổ sung mục điều kiện bảo hành vào tài liệu",
        "review_required": True, "routing": "knowledge_gap_loop",
        "attribution_notes": [],
    }
    base.update(overrides)
    return base


class StoreFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.scenarios = Path(self._tmp.name) / "dev_scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "DEV-01.json").write_text(
            json.dumps({"scenario_id": "DEV-01", "calls": {"call_1": {}}}),
            encoding="utf-8")
        self.store = ImprovementStore(Path(self._tmp.name) / "improvement.sqlite3")
        self.store.migrate()
        self.ledger = Path(self._tmp.name) / "published_feedback.jsonl"

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def publish(self, findings, **kwargs):
        return JF.publish_findings(
            self.store, findings, run_manifest=MANIFEST, scenarios_dir=self.scenarios,
            ledger_path=self.ledger, **kwargs)


class RoutingTests(StoreFixture):
    def test_every_cause_is_either_routed_or_diagnostics_only(self):
        for cause in CAUSES:
            self.assertTrue(cause in JF.ROUTE or cause in JF.DIAGNOSTICS_ONLY, cause)
        self.assertFalse(set(JF.ROUTE) & JF.DIAGNOSTICS_ONLY)

    def test_a_knowledge_gap_opens_a_knowledge_gap(self):
        report = self.publish([finding("knowledge_gap")])
        self.assertEqual(report.published, 1)
        self.assertEqual(len(report.gaps), 1)
        gap = self.store.gap(report.gaps[0])
        self.assertEqual(gap["root_cause"], "missing_knowledge")
        self.assertEqual(gap["status"], "open")
        self.assertEqual(gap["category"], "bao_hanh")

    def test_a_retrieval_gap_is_recorded_as_retrieval_not_as_a_missing_document(self):
        report = self.publish([finding("retrieval_gap", criterion_id="J05",
                                       routing="retrieval_diagnostics")])
        gap = self.store.gap(report.gaps[0])
        self.assertEqual(gap["root_cause"], "retrieval_failure")

    def test_a_memory_failure_becomes_a_lesson_and_not_a_document_request(self):
        report = self.publish([finding("memory_retrieval", criterion_id="J02",
                                       routing="memory_diagnostics")])
        self.assertEqual(report.gaps, [])
        self.assertEqual(len(report.lessons), 1)
        lesson = self.store.lesson(report.lessons[0])
        self.assertEqual(lesson["root_cause"], "memory_usage_failure")
        self.assertEqual(lesson["status"], "open")

    def test_a_skill_gap_becomes_a_lesson(self):
        report = self.publish([finding("skill_gap", criterion_id="J06",
                                       routing="skill_improvement_loop")])
        self.assertEqual(len(report.lessons), 1)
        self.assertEqual(self.store.lesson(report.lessons[0])["root_cause"],
                         "process_violation")

    def test_a_reasoning_failure_becomes_a_lesson_and_not_a_missing_document(self):
        # A wrong conclusion is not a gap in the documentation. Routing it as one filled
        # the knowledge-gap list with reasoning failures on a real run.
        report = self.publish([finding("agent_reasoning", criterion_id="J01",
                                       routing="skill_improvement_loop")])
        self.assertEqual(report.gaps, [])
        self.assertEqual(len(report.lessons), 1)
        self.assertEqual(self.store.lesson(report.lessons[0])["root_cause"],
                         "reasoning_failure")

    def test_only_knowledge_and_retrieval_causes_open_knowledge_gaps(self):
        causes = [cause for cause, (kind, _, _) in JF.ROUTE.items()
                  if kind in ("knowledge_gap", "wrong_answer")]
        self.assertEqual(sorted(causes), ["knowledge_gap", "retrieval_gap"])

    def test_feedback_carries_the_provenance_a_reviewer_needs(self):
        self.publish([finding("knowledge_gap")])
        rows = self.store.operator_feedback(source_type="system")
        self.assertEqual(len(rows), 1)
        provenance = rows[0]["payload"]["judge_provenance"]
        self.assertEqual(provenance["finding_id"], "sjf_knowledge_gap")
        self.assertEqual(provenance["judge_model"], "summary")
        self.assertEqual(provenance["rubric_version"], "sj-1.0.0")
        self.assertEqual(provenance["evidence_refs"], ["DEV-01#call_1#turn2"])
        self.assertEqual(rows[0]["reporter_id"], JF.REPORTER)
        self.assertTrue(rows[0]["payload"]["channel"].startswith("judge:"))

    def test_synthetic_feedback_is_distinguishable_from_a_real_customer(self):
        self.publish([finding("knowledge_gap")])
        self.assertEqual(self.store.operator_feedback_count(source_type="system"), 1)
        self.assertEqual(self.store.operator_feedback_count(source_type="staff"), 0)
        self.assertEqual(self.store.operator_feedback_count(source_type="customer"), 0)


class HarnessDefectTests(StoreFixture):
    def test_a_simulator_defect_never_reaches_a_learning_loop(self):
        report = self.publish([finding("simulator_defect", criterion_id="J10")])
        self.assertEqual(report.published, 0)
        self.assertEqual(report.skipped_diagnostics, 1)
        self.assertEqual(self.store.operator_feedback(), [])
        self.assertEqual(self.store.gaps(), [])
        self.assertEqual(self.store.lessons(), [])
        self.assertEqual(len(report.diagnostics), 1)

    def test_a_dataset_defect_never_reaches_a_learning_loop(self):
        report = self.publish([finding("dataset_defect", criterion_id="J10")])
        self.assertEqual(report.skipped_diagnostics, 1)
        self.assertEqual(self.store.gaps(), [])

    def test_insufficient_evidence_is_not_published(self):
        report = self.publish([finding("insufficient_evidence")])
        self.assertEqual(report.published, 0)
        self.assertEqual(report.skipped_diagnostics, 1)
        self.assertEqual(self.store.operator_feedback(), [])

    def test_a_runtime_failure_is_diagnosed_not_learned_from(self):
        report = self.publish([finding("runtime_failure", criterion_id="J08")])
        self.assertEqual(report.skipped_diagnostics, 1)
        self.assertEqual(self.store.lessons(), [])

    def test_diagnostics_are_written_where_a_person_can_read_them(self):
        target = Path(self._tmp.name) / "diag.jsonl"
        JF.write_diagnostics(target, [finding("simulator_defect")])
        self.assertTrue(target.exists())
        self.assertEqual(len(target.read_text(encoding="utf-8").strip().splitlines()), 1)


class IdempotencyTests(StoreFixture):
    def test_publishing_the_same_run_twice_creates_nothing_new(self):
        first = self.publish([finding("knowledge_gap"), finding("memory_retrieval")])
        self.assertEqual(first.published, 2)
        gap_before = self.store.gap(first.gaps[0])["occurrence_count"]
        lesson_before = self.store.lesson(first.lessons[0])["occurrence_count"]

        second = self.publish([finding("knowledge_gap"), finding("memory_retrieval")])
        self.assertEqual(second.published, 0)
        self.assertEqual(second.duplicates, 2)
        self.assertEqual(self.store.operator_feedback_count(), 2)
        self.assertEqual(len(self.store.gaps()), 1)
        self.assertEqual(len(self.store.lessons()), 1)
        self.assertEqual(self.store.gap(first.gaps[0])["occurrence_count"], gap_before)
        self.assertEqual(self.store.lesson(first.lessons[0])["occurrence_count"],
                         lesson_before)

    def test_a_second_publish_without_the_ledger_still_does_not_duplicate(self):
        self.publish([finding("knowledge_gap")])
        report = JF.publish_findings(self.store, [finding("knowledge_gap")],
                                      run_manifest=MANIFEST,
                                      scenarios_dir=self.scenarios)
        self.assertEqual(report.published, 0)
        self.assertEqual(report.duplicates, 1)
        self.assertEqual(self.store.operator_feedback_count(), 1)

    def test_a_different_finding_on_the_same_turn_is_still_new_information(self):
        self.publish([finding("knowledge_gap")])
        other = finding("knowledge_gap", finding_id="sjf_other",
                        observed="Agent không trả lời được phí giao hàng nội thành")
        report = self.publish([other])
        self.assertEqual(report.published, 1)
        self.assertEqual(self.store.operator_feedback_count(), 2)


class SafetyTests(StoreFixture):
    def test_a_frozen_test_set_trace_is_refused_as_development_feedback(self):
        frozen = Path(self._tmp.name) / "test_set" / "public_sample"
        frozen.mkdir(parents=True)
        (frozen / "SAMPLE-01.json").write_text(
            json.dumps({"scenario_id": "SAMPLE-01", "calls": {}}), encoding="utf-8")
        report = JF.publish_findings(self.store, [finding("knowledge_gap")],
                                      run_manifest=MANIFEST, scenarios_dir=frozen,
                                      ledger_path=self.ledger)
        self.assertIsNotNone(report.blocked)
        self.assertEqual(report.published, 0)
        self.assertEqual(self.store.operator_feedback(), [])

    def test_an_unknown_scenario_source_is_refused(self):
        report = JF.publish_findings(self.store, [finding("knowledge_gap")],
                                      run_manifest=MANIFEST, scenarios_dir=None)
        self.assertIsNotNone(report.blocked)
        self.assertEqual(report.published, 0)

    def test_personal_data_is_masked_before_it_reaches_the_store(self):
        leaky = finding("knowledge_gap",
                        observed="Khách 0912345678 hỏi điều kiện bảo hành, agent không trả lời",
                        recommended_action="Gọi lại số 0912345678")
        self.publish([leaky])
        rows = self.store.operator_feedback(source_type="system")
        blob = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn("0912345678", blob)

    def test_publishing_approves_and_activates_nothing(self):
        self.publish([finding("knowledge_gap"), finding("memory_retrieval"),
                      finding("skill_gap", criterion_id="J06")])
        self.assertEqual(self.store.skill_candidates(), [])
        self.assertEqual(self.store.releases(), [])
        self.assertIsNone(self.store.active_release_id())
        self.assertEqual(self.store.proposals(), [])
        for lesson in self.store.lessons():
            self.assertEqual(lesson["status"], "open")
        for gap in self.store.gaps():
            self.assertEqual(gap["status"], "open")

    def test_verified_only_mode_holds_back_unverified_findings(self):
        report = self.publish([finding("knowledge_gap")], allow_unverified=False)
        self.assertEqual(report.published, 0)
        self.assertEqual(report.skipped_unroutable, 1)
        verified = self.publish([finding("knowledge_gap", confirmation="verified")],
                                 allow_unverified=False)
        self.assertEqual(verified.published, 1)


if __name__ == "__main__":
    unittest.main()
