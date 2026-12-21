"""Trace → Judge → validated finding → C.5 feedback → improvement proposal, end to end.

One test walks the whole vertical slice with a fake provider, so the path is exercised
without a network: a simulator run dir on disk, the judge CLI over it, the findings file it
writes, publishing into the real improvement store, and the human steps that follow. The
rest of the file holds the isolation guarantees the plan asks for as acceptance gates.
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.evaluation.semantic_judge import evaluator as EV
from ecommerce_callcenter_agent.evaluation.semantic_judge import report as RP
from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import load_rubric
from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from tests.test_semantic_judge_adapter import ROWS, write_simulator_run
from tests.test_semantic_judge_eval import FakeClient, answer, finding

REPO_ROOT = Path(__file__).resolve().parents[1]
RUBRIC = load_rubric()


class VerticalSliceTests(unittest.TestCase):
    """The whole chain, on a trace that exists, with no provider reachable."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.run_dir = write_simulator_run(Path(self._tmp.name) / "sim-e2e")
        self.store = ImprovementStore(Path(self._tmp.name) / "improvement.sqlite3")
        self.store.migrate()

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_trace_to_proposal(self):
        journey = TA.load_journeys(self.run_dir, variant="full")[0]

        # 1. Judge. Two criteria answer with findings whose refs are real; one invents a
        #    reference and must be dropped rather than published.
        answers = {
            "J04": answer("J04", score=1, findings=[finding(
                call="call_1", turn=2, suspected_cause="knowledge_gap",
                observed="Agent không trả lời được điều kiện bảo hành",
                expected="Trả lời theo chính sách bảo hành",
                evidence_refs=["DEV-01#call_1#turn2"])]),
            "J02": answer("J02", score=1, findings=[finding(
                call="call_2", turn=1, suspected_cause="memory_retrieval",
                observed="Agent hỏi lại size khách đã xác nhận ở call trước",
                expected="Dùng lại size đã xác nhận trong Call Brief",
                evidence_refs=["DEV-01#call_2#turn1"])]),
            # A fabricated citation: it must be dropped, not published.
            "J01": answer("J01", score=2, findings=[finding(
                suspected_cause="agent_reasoning",
                evidence_refs=["DEV-01#call_8#turn4"])]),
        }
        result = EV.judge_journey(
            client=FakeClient(by_criterion=answers), rubric=RUBRIC, journey=journey,
            options=EV.JudgeOptions(concurrency=1),
            cache=EV.ResultCache(Path(self._tmp.name) / "cache"))

        RP.write_results(self.run_dir, [result])
        RP.write_findings(self.run_dir, [result])
        _, summary = RP.write_summary(self.run_dir, [result], RUBRIC)
        RP.write_report(self.run_dir, [result], RUBRIC, summary)
        self.assertTrue((RP.judge_dir(self.run_dir) / "judge_report.md").exists())
        self.assertEqual(summary["rejected_findings"], 1)

        causes = {item["cause"] for item in result["findings"]}
        self.assertIn("memory_retrieval", causes)
        # The warranty question the judge raised is answered somewhere in the policy
        # corpus, so attribution may legitimately relabel the knowledge gap as a retrieval
        # gap. Either label belongs to the Knowledge Gap loop; which one it is, is the
        # subject of its own tests in test_semantic_judge_eval.
        self.assertTrue({"knowledge_gap", "retrieval_gap"} & causes, causes)

        # 2. Publish into the existing C.5 ingestion path.
        findings = JF.findings_from_results(RP.load_results(self.run_dir))
        publish = JF.publish_findings(
            self.store, findings, run_manifest={"judge_model": "summary",
                                                "rubric_version": RUBRIC.version},
            scenarios_dir=self.run_dir / "scenarios",
            ledger_path=RP.judge_dir(self.run_dir) / "published_feedback.jsonl")
        self.assertGreaterEqual(publish.published, 2)
        self.assertTrue(publish.gaps)
        self.assertTrue(publish.lessons)

        # 3. C.5 now holds a knowledge gap and a lesson, both waiting for a person.
        gap = self.store.gap(publish.gaps[0])
        self.assertEqual(gap["status"], "open")
        self.assertIn(gap["root_cause"], ("missing_knowledge", "retrieval_failure"))
        lesson_id = next(item for item in publish.lessons)
        lesson = self.store.lesson(lesson_id)
        self.assertEqual(lesson["status"], "open")
        self.assertEqual(self.store.skill_candidates(), [])

        # 4. A human promotes the lesson. Only now does a proposal exist, and it is a
        #    candidate: still not active for the agent.
        from ecommerce_callcenter_agent.improvement.lessons import (
            promotion_review, skill_candidate_from_lesson,
        )

        lesson = self.store.upsert_lesson(
            {**{key: value for key, value in lesson.items()
                if key not in ("evidence", "skills")},
             "occurrence_count": 1, "last_seen_at": lesson["last_seen_at"]})
        review = promotion_review(lesson, existing_skill_names=set())
        if not review["passed"]:
            # A single occurrence is deliberately not promotable; a second one is.
            self.assertIn("generalisable", review["failed"])
            lesson = self.store.upsert_lesson(
                {**{key: value for key, value in lesson.items()
                    if key not in ("evidence", "skills")}})
            review = promotion_review(self.store.lesson(lesson["id"]),
                                      existing_skill_names=set())
        self.assertTrue(review["passed"], review["failed"])
        candidate = self.store.create_skill_candidate(
            skill_candidate_from_lesson(self.store.lesson(lesson["id"]), review))
        self.assertEqual(candidate["status"], "candidate")
        self.assertIsNone(self.store.active_release_id())

        # 5. Re-publishing the same judge run changes nothing.
        again = JF.publish_findings(
            self.store, findings, run_manifest={"judge_model": "summary"},
            scenarios_dir=self.run_dir / "scenarios",
            ledger_path=RP.judge_dir(self.run_dir) / "published_feedback.jsonl")
        self.assertEqual(again.published, 0)
        self.assertEqual(len(self.store.gaps()), len(publish.gaps))
        self.assertEqual(len(self.store.skill_candidates()), 1)


class CliContractTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.run_dir = write_simulator_run(Path(self._tmp.name) / "sim-cli")

    def tearDown(self):
        self._tmp.cleanup()

    def _cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "judge" / "run_judge_eval.py"), *args],
            capture_output=True, text=True, encoding="utf-8", cwd=REPO_ROOT, timeout=300)

    def test_a_dry_run_reaches_no_provider_and_reports_the_plan(self):
        done = self._cli("--run-dir", str(self.run_dir), "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        plan = json.loads(done.stdout)
        self.assertEqual(plan["rubric_version"], RUBRIC.version)
        self.assertGreater(plan["model_calls"], 0)
        self.assertEqual(plan["journeys"][0]["journey_id"], "DEV-01@full#seed1")

    def test_trace_mode_requires_a_scenario_directory(self):
        done = self._cli("--trace", str(self.run_dir / "seed_1" / "full.jsonl"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("--scenarios", done.stdout + done.stderr)

    def test_publishing_is_off_unless_asked_for(self):
        done = self._cli("--run-dir", str(self.run_dir), "--dry-run")
        self.assertNotIn("--publish-feedback", done.stdout)
        self.assertNotIn("C.5:", done.stdout)


class IsolationTests(unittest.TestCase):
    """What this workstream is not allowed to touch."""

    MODULES = ("src/ecommerce_callcenter_agent/evaluation/semantic_judge/contracts.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/evaluator.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/evidence.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/attribution.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/rubric.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/report.py",
               "src/ecommerce_callcenter_agent/evaluation/semantic_judge/trace_adapter.py",
               "src/ecommerce_callcenter_agent/improvement/judge_feedback.py",
               "scripts/judge/run_judge_eval.py")

    def test_the_semantic_judge_never_imports_the_reference_evaluator(self):
        # Naming the organisers' script in a docstring is fine; importing or calling it is
        # not, because then this judge's output could influence their numbers.
        forbidden = ("import reference_eval", "reference_eval import",
                     "reference_eval.evaluate", "reference_eval.check_call",
                     "from evals", "import evals")
        for name in self.MODULES:
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            for pattern in forbidden:
                self.assertNotIn(pattern, text, f"{name}: {pattern}")

    def test_the_semantic_judge_is_not_imported_by_the_agent_runtime(self):
        runtime = REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "agent"
        for path in runtime.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("semantic_judge", text, str(path))
            self.assertNotIn("judge_feedback", text, str(path))

    def test_the_btc_judge_harness_does_not_depend_on_this_one(self):
        for name in ("judge.py", "judge_context.py", "judge_alignment.py"):
            text = (REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "evaluation"
                    / name).read_text(encoding="utf-8")
            self.assertNotIn("semantic_judge", text, name)

    def test_artifacts_land_beside_the_btc_judge_output_not_inside_it(self):
        with TemporaryDirectory() as tmp:
            run_dir = write_simulator_run(Path(tmp) / "sim")
            self.assertEqual(RP.judge_dir(run_dir).name, "semantic_judge")
            self.assertFalse((run_dir / "judge").exists())

    def test_judging_is_off_unless_the_simulator_is_asked_for_it(self):
        parsed = _simulator_parser().parse_args(["--out", "runs/does-not-matter"])
        self.assertFalse(parsed.judge)
        self.assertIsNone(parsed.judge_model)

    def test_the_simulator_accepts_the_judge_flag(self):
        parsed = _simulator_parser().parse_args(["--judge", "--judge-model", "summary"])
        self.assertTrue(parsed.judge)
        self.assertEqual(parsed.judge_model, "summary")

    def test_the_simulator_defaults_are_untouched(self):
        parsed = _simulator_parser().parse_args([])
        self.assertEqual(parsed.config, "full")
        self.assertEqual(parsed.model, "fast")
        self.assertEqual(parsed.seeds, [1, 2, 3])

    def test_a_run_sees_no_c5_improvement_unless_asked(self):
        # Without the flag a run must be exactly the run it was before: no store opened,
        # no exemplar injected. This is what makes a V1 baseline comparable.
        parsed = _simulator_parser().parse_args([])
        self.assertIsNone(parsed.improvement_db)
        self.assertIsNone(parsed.improvement_release)
        from ecommerce_callcenter_agent.evaluation.runner import RunConfig

        self.assertIsNone(RunConfig(name="full", client_factory=None,
                                    crm_factory=None).improvement_service)
        self.assertEqual(RunConfig(name="full", client_factory=None,
                                   crm_factory=None).improvement_release, "baseline")

    def test_the_simulator_can_be_pointed_at_a_c5_store_and_release(self):
        parsed = _simulator_parser().parse_args(
            ["--improvement-db", "x.sqlite3", "--improvement-release", "c5-v2"])
        self.assertEqual(parsed.improvement_db, "x.sqlite3")
        self.assertEqual(parsed.improvement_release, "c5-v2")

    def test_a_store_with_no_active_release_cannot_silently_run_as_baseline(self):
        # The failure mode this guards: --improvement-db given, nothing activated, run
        # proceeds as baseline, and a V2 "result" measures nothing.
        from ecommerce_callcenter_agent.improvement.service import ImprovementService
        from ecommerce_callcenter_agent.improvement.store import ImprovementStore

        with TemporaryDirectory() as tmp:
            with ImprovementStore(Path(tmp) / "improvement.sqlite3") as store:
                store.migrate()
                service = ImprovementService(store)
                self.assertIsNone(service.release_id)
                self.assertEqual(service.retrieve_for_turn("đổi size đơn hôm trước"),
                                 (None, []))


def _simulator_parser():
    """``run_simulator``'s own parser, built without running anything."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import importlib

    return importlib.import_module("run_simulator").build_parser()


if __name__ == "__main__":
    unittest.main()
