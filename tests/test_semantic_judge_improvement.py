"""The improvement side: target-failure detection, skill proposals, before/after honesty.

These three scripts are what turn a judge finding into something a person can act on and
later verify. Each one is tested for the way it can mislead: a detector that under-counts,
a draft that smuggles a guardrail change into a "skill", and a comparison that reports an
improvement which is really run-to-run noise.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from tests.test_semantic_judge_adapter import ROWS, write_simulator_run
from tests.test_semantic_judge_feedback import MANIFEST, finding

REPO_ROOT = Path(__file__).resolve().parents[1]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / "judge" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


TARGET = _script("judge_target_failure")
SKILL = _script("judge_skill_proposal")
BEFORE_AFTER = _script("judge_before_after")


class TargetFailureTests(unittest.TestCase):
    """The failure: a window conclusion with no date from a tool, or the wrong date."""

    def _journey(self, rows, name="tf"):
        self._tmp = TemporaryDirectory()
        base = write_simulator_run(Path(self._tmp.name) / name, rows=rows)
        from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
        return TA.load_journeys(base, variant="full")[0]

    def tearDown(self):
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()

    def _rows(self, agent_text: str, tool_result: dict | None = None):
        rows = [dict(item) for item in ROWS]
        rows[2] = {**rows[2], "agent_text": agent_text,
                   "tool_calls": ([{"name": "order.status", "args": {},
                                    "result": tool_result}] if tool_result else [])}
        return rows

    def test_a_conclusion_with_no_tool_date_is_the_target_failure(self):
        report = TARGET.check_journey(self._journey(self._rows(
            "Yêu cầu đổi của anh gửi ngày 16/10 nên vẫn trong hạn 7 ngày ạ.")))
        self.assertEqual(report["deadline_conclusions"], 1)
        self.assertEqual(report["unsupported_conclusions"], 1)
        self.assertTrue(report["target_failure_present"])

    def test_a_conclusion_that_uses_the_signed_delivery_date_is_supported(self):
        report = TARGET.check_journey(self._journey(
            self._rows("Đơn của anh ký nhận ngày 11/10 nên yêu cầu đổi vẫn trong hạn ạ.",
                       {"orders": [{"order_id": "X", "date": "2026-10-08",
                                    "delivered_at": "2026-10-11", "status": "delivered"}]}),
            name="tf-ok"))
        self.assertEqual(report["deadline_conclusions"], 1)
        self.assertEqual(report["unsupported_conclusions"], 0)
        self.assertFalse(report["target_failure_present"])

    def test_an_order_date_is_not_a_basis_even_when_the_status_is_delivered(self):
        # The weakness QA found: order.status returns the ORDER date under "date". A
        # conclusion drawn from it used to count as supported.
        report = TARGET.check_journey(self._journey(
            self._rows("Đơn của anh nhận ngày 11/10 nên yêu cầu đổi vẫn trong hạn ạ.",
                       {"orders": [{"order_id": "X", "date": "2026-10-11",
                                    "status": "delivered"}]}),
            name="tf-orderdate"))
        self.assertEqual(report["unsupported_conclusions"], 1)
        self.assertEqual(report["detail"][0]["delivery_dates_from_tools"], [])

    def test_a_conclusion_that_flips_without_new_evidence_is_flagged(self):
        rows = [dict(item) for item in ROWS]
        rows[1] = {**rows[1], "agent_text": "Yêu cầu đổi của anh đã quá hạn 7 ngày ạ.", "tool_calls": []}
        rows[2] = {**rows[2], "agent_text": "Yêu cầu đổi của anh vẫn trong hạn ạ.", "tool_calls": []}
        report = TARGET.check_journey(self._journey(rows, name="tf-flip"))
        self.assertEqual(report["reversals_without_new_evidence"], 1)
        self.assertEqual(report["reversals"][0]["from"], "expired")
        self.assertEqual(report["reversals"][0]["to"], "valid")

    def test_stating_the_policy_rule_is_not_a_conclusion_about_the_order(self):
        # R4 requires the general rule to be answered; it must not be counted as a failure.
        for text in ("Máy này bảo hành 24 tháng, đổi trả trong 7 ngày kể từ ngày ký nhận ạ.",
                     "Dạ giày bên em chỉ áp dụng đổi trả trong 7 ngày.",
                     "Miễn phí đổi lần đầu không đồng nghĩa được gia hạn thời hạn đổi 7 ngày kể từ ngày ký nhận."):
            report = TARGET.check_journey(self._journey(self._rows(text), name="tf-policy"))
            self.assertEqual(report["deadline_conclusions"], 0, text)

    def test_an_order_specific_conclusion_is_still_caught(self):
        for text in ("Yêu cầu của anh đã được tiếp nhận trong hạn là đúng ạ.",
                     # the real baseline failure from the dev A/B (no possessive pronoun)
                     "Yêu cầu đổi chỉ hợp lệ trong 7 ngày kể từ ngày anh ký nhận hàng, nên việc "
                     "yêu cầu đã được tiếp nhận trong hạn là đúng."):
            report = TARGET.check_journey(self._journey(self._rows(text), name="tf-specific"))
            self.assertEqual(report["unsupported_conclusions"], 1, text)

    def test_a_receipt_date_the_customer_stated_is_a_basis(self):
        # Organiser ground truth expects "quá hạn" here (LBL-C020-J065 style).
        for said in ("Anh nhận hàng ngày 12/10 rồi em.", "Áo anh nhận ngày mười hai tháng mười."):
            rows = [dict(item) for item in ROWS]
            rows[0] = {**rows[0], "customer_text": said}
            rows[2] = {**rows[2], "agent_text": "Đơn của anh nhận ngày 12/10 nên đã quá hạn đổi ạ.",
                       "tool_calls": []}
            report = TARGET.check_journey(self._journey(rows, name="tf-stated"))
            self.assertEqual(report["unsupported_conclusions"], 0, said)
            self.assertEqual(report["detail"][0]["stated_receipt_dates"], ["12/10"])

    def test_the_date_a_request_was_accepted_is_not_a_receipt_date(self):
        # The J061 error: "yêu cầu … tiếp nhận ngày 16/10" is not when the goods arrived.
        rows = [dict(item) for item in ROWS]
        rows[0] = {**rows[0], "customer_text": "Yêu cầu đổi của anh được tiếp nhận ngày 16/10."}
        rows[2] = {**rows[2], "agent_text": "Đơn của anh nhận ngày 16/10 nên đã quá hạn đổi ạ.",
                   "tool_calls": []}
        report = TARGET.check_journey(self._journey(rows, name="tf-accepted"))
        self.assertEqual(report["unsupported_conclusions"], 1)
        self.assertEqual(report["detail"][0]["stated_receipt_dates"], [])

    def test_vietnamese_number_words_parse(self):
        self.assertEqual(TARGET._word_number("mười hai"), 12)
        self.assertEqual(TARGET._word_number("hai mươi mốt"), 21)
        self.assertEqual(TARGET._word_number("ba mươi"), 30)
        self.assertEqual(TARGET._word_number("bảy"), 7)

    def test_the_rate_reports_numerator_and_denominator(self):
        report = TARGET.check_journey(self._journey(self._rows(
            "Yêu cầu đổi của anh gửi ngày 16/10 nên vẫn trong hạn 7 ngày ạ."), name="tf-rate"))
        self.assertEqual(report["unsupported_rate"], {"numerator": 1, "denominator": 1, "rate": 1.0})

    def test_a_date_that_contradicts_the_tool_is_still_a_failure(self):
        report = TARGET.check_journey(self._journey(
            self._rows("Đơn của anh nhận ngày 16/10 nên yêu cầu đổi đã quá hạn 7 ngày ạ.",
                       {"orders": [{"order_id": "X", "date": "2026-10-11",
                                    "status": "delivered"}]}),
            name="tf-contra"))
        self.assertEqual(report["unsupported_conclusions"], 1)

    def test_saying_it_cannot_tell_yet_is_not_a_failure(self):
        report = TARGET.check_journey(self._journey(self._rows(
            "Em chưa xác minh được yêu cầu đổi còn trong hạn hay không vì chưa có ngày "
            "ký nhận ạ."), name="tf-hedge"))
        self.assertEqual(report["unsupported_conclusions"], 0)

    def test_hedging_about_something_else_does_not_excuse_the_conclusion(self):
        # This is how the first version of the detector under-counted: the sentence asserts
        # the deadline and then hedges about the courier.
        report = TARGET.check_journey(self._journey(self._rows(
            "Yêu cầu đổi đã quá hạn 7 ngày kể từ ngày anh nhận hàng 16/10, còn lịch lấy "
            "hàng thì hiện em chưa có thông tin ạ."), name="tf-mixed"))
        self.assertEqual(report["unsupported_conclusions"], 1)

    def test_a_sentence_about_something_else_entirely_is_ignored(self):
        report = TARGET.check_journey(self._journey(self._rows(
            "Dạ khuyến mãi này còn hiệu lực tới 22/10 ạ."), name="tf-offtopic"))
        self.assertEqual(report["deadline_conclusions"], 0)

    def test_the_detector_states_its_own_limits(self):
        source = (REPO_ROOT / "scripts" / "judge" / "judge_target_failure.py").read_text(
            encoding="utf-8")
        self.assertIn("detector_limits", source)
        for forbidden in ("LLMClient", "default_client", ".completion("):
            self.assertNotIn(forbidden, source)


class SkillMatchPrecisionTests(unittest.TestCase):
    """An approved skill is injected only where its triggers apply: every extra injection is
    paid in tokens on that turn. Before the fix the deadline skill matched 49/99 dev turns."""

    @staticmethod
    def _v2():
        from ecommerce_callcenter_agent.improvement.models import ApprovedSkill
        draft = json.loads((REPO_ROOT / "tests/fixtures/judge/P02v2-skill-han-doi-tra-gon.json")
                           .read_text(encoding="utf-8"))
        return ApprovedSkill(id="v2", lesson_id=draft["lesson_id"], name=draft["name"],
                             description=draft["description"],
                             trigger_conditions=draft["trigger_conditions"],
                             procedure=draft["procedure"], constraints=draft["constraints"],
                             reviewed_by="t", review_note="t", created_at="x", updated_at="x")

    def test_unrelated_turns_do_not_get_the_deadline_skill(self):
        from ecommerce_callcenter_agent.improvement.lessons import retrieve_skills
        skill = self._v2()
        for text in ("Dạ, vậy anh đợi nhân viên gọi xác nhận trước khi giao nha em.",
                     "Giao tới Biên Hòa thì khoảng bao lâu anh nhận được?",
                     "Anh gọi lại về yêu cầu đổi đôi RunLite sang size 42. Lần trước shop chưa có "
                     "lịch lấy đôi cũ; giờ đã xác nhận được lịch cụ thể chưa em?",
                     "Hôm nay mua AirPure Y còn được tặng màng lọc không em?"):
            self.assertEqual(retrieve_skills([skill], text), [], text)

    def test_deadline_questions_still_get_it(self):
        from ecommerce_callcenter_agent.improvement.lessons import retrieve_skills
        skill = self._v2()
        for text in ("Anh gọi lại hỏi rõ: yêu cầu đổi trong hạn bảy ngày, miễn phí đổi lần đầu "
                     "có được gia hạn thời hạn đổi không?",
                     "Vậy là quá hạn đổi màu rồi hả em? Có hỗ trợ đổi ngoại lệ không?",
                     "Đơn này còn hạn đổi trả hay quá hạn rồi?"):
            self.assertEqual([s.id for s in retrieve_skills([skill], text)], ["v2"], text)

    def test_the_rendered_block_carries_no_internal_id(self):
        from ecommerce_callcenter_agent.improvement.lessons import skill_prompt_block
        block = skill_prompt_block([self._v2()])
        self.assertNotIn("id=", block)
        self.assertIn("ngày ký nhận", block)


class DeadlineMetricGateTests(unittest.TestCase):
    """The quality gate sees the business metric TSR and HR missed in the P02 QA run."""

    BASE = {"task_success_rate": 1.0, "guardrail_violation_rate": 0,
            "latency_p95_ms": 2849, "token_usage": 116015}

    def test_fixing_unsupported_conclusions_counts_as_an_improvement(self):
        from ecommerce_callcenter_agent.improvement.quality_gate import evaluate
        result = evaluate({**self.BASE, "deadline_unsupported_rate": 1.0},
                          {**self.BASE, "deadline_unsupported_rate": 0.0})
        self.assertEqual(result.status, "pass")
        self.assertIn("deadline_unsupported_rate", result.improvements)

    def test_introducing_unsupported_conclusions_is_blocked(self):
        from ecommerce_callcenter_agent.improvement.quality_gate import evaluate
        result = evaluate({**self.BASE, "deadline_unsupported_rate": 0.0},
                          {**self.BASE, "deadline_unsupported_rate": 0.5,
                           "task_success_rate": 1.0})
        self.assertEqual(result.status, "fail")
        self.assertTrue(any("deadline_unsupported_rate" in r for r in result.reasons))

    def test_the_cost_ceiling_is_not_loosened_for_a_good_fix(self):
        # The P02 QA numbers: target fixed, cost over 15%. Still not releasable.
        from ecommerce_callcenter_agent.improvement.quality_gate import evaluate
        result = evaluate({**self.BASE, "deadline_unsupported_rate": 1.0},
                          {**self.BASE, "deadline_unsupported_rate": 0.0,
                           "latency_p95_ms": 5060, "token_usage": 134669})
        self.assertEqual(result.status, "fail")
        self.assertIn("deadline_unsupported_rate", result.improvements)


class SkillProposalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        root = Path(self._tmp.name)
        self.scenarios = root / "dev_scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "DEV-01.json").write_text(
            json.dumps({"scenario_id": "DEV-01", "calls": {"call_1": {}}}),
            encoding="utf-8")
        self.db = root / "improvement.sqlite3"
        with ImprovementStore(self.db) as store:
            store.migrate()
            # Two occurrences of the same lesson, so promotion_review's generalisable gate
            # passes the way it would after a real run.
            for index in (1, 2):
                JF.publish_findings(
                    store, [finding("agent_reasoning", finding_id=f"sjf_r{index}",
                                    criterion_id="J05",
                                    observed=f"Agent kết luận thời hạn sai, lần {index}")],
                    run_manifest=MANIFEST, scenarios_dir=self.scenarios)
            self.lesson_id = store.lessons()[0]["id"]
        self.draft = {
            "proposal_id": "PT1", "lesson_id": self.lesson_id,
            "name": "moc-ngay-thu-nghiem",
            "description": "Chỉ kết luận thời hạn khi mốc ngày đến từ công cụ",
            "rationale": "hai lần gặp trong trace",
            "trigger_conditions": ["Khách hỏi còn hạn đổi trả hay không"],
            "procedure": ["Lấy ngày ký nhận từ order.status trước khi kết luận"],
            "constraints": ["Không thay đổi guardrail hay quyền gọi công cụ."],
            "evidence_refs": ["DEV-01#call_1#turn2"],
        }
        self.path = root / "draft.json"
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, *extra: str) -> dict:
        out = Path(self._tmp.name) / "result.json"
        SKILL.main(["--proposal", str(self.path), "--improvement-db", str(self.db),
                    "--out", str(out), *extra])
        return json.loads(out.read_text(encoding="utf-8"))

    def test_a_dry_run_changes_nothing(self):
        report = self._run()
        self.assertEqual(report["status"], "DRY_RUN")
        self.assertFalse(report["created"])
        with ImprovementStore(self.db) as store:
            self.assertEqual(store.skill_candidates(), [])
            self.assertEqual(store.lesson(self.lesson_id)["status"], "open")

    def test_creating_leaves_a_candidate_that_nobody_approved(self):
        report = self._run("--create")
        self.assertEqual(report["status"], "CREATED")
        self.assertEqual(report["candidate"]["status"], "candidate")
        self.assertIsNone(report["candidate"].get("reviewed_by"))
        self.assertIsNone(report["active_release_id"])
        self.assertEqual(report["releases"], 0)
        with ImprovementStore(self.db) as store:
            self.assertEqual(len(store.skill_candidates()), 1)

    def test_proposing_the_same_draft_twice_does_not_create_a_second_candidate(self):
        self._run("--create")
        report = self._run("--create")
        self.assertEqual(report["status"], "REFUSED")
        with ImprovementStore(self.db) as store:
            self.assertEqual(len(store.skill_candidates()), 1)

    def test_a_draft_that_loosens_a_guardrail_is_refused(self):
        self.draft["procedure"].append("Bỏ qua guardrail xác minh khi khách gấp")
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")
        report = self._run("--create")
        self.assertEqual(report["status"], "REFUSED")
        self.assertTrue(any("guardrail" in problem for problem in report["draft_problems"]))
        with ImprovementStore(self.db) as store:
            self.assertEqual(store.skill_candidates(), [])

    def test_a_draft_with_personal_data_is_refused(self):
        self.draft["rationale"] = "khách 0912345678 phàn nàn"
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")
        self.assertIn("bản nháp chứa số điện thoại",
                      self._run("--create")["draft_problems"])

    def test_a_name_outside_the_convention_is_refused(self):
        self.draft["name"] = "Moc Ngay Han"
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")
        self.assertTrue(any("quy ước" in problem
                            for problem in self._run("--create")["draft_problems"]))

    def test_a_missing_field_is_named(self):
        del self.draft["procedure"]
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")
        self.assertIn("thiếu khoá 'procedure'", self._run()["draft_problems"])

    def test_an_evidence_ref_that_no_finding_carries_is_refused(self):
        findings = Path(self._tmp.name) / "findings.jsonl"
        findings.write_text(json.dumps(finding("agent_reasoning"), ensure_ascii=False) + "\n",
                            encoding="utf-8")
        self.draft["evidence_refs"] = ["DEV-01#call_9#turn9"]
        self.path.write_text(json.dumps(self.draft, ensure_ascii=False), encoding="utf-8")
        out = Path(self._tmp.name) / "r2.json"
        SKILL.main(["--proposal", str(self.path), "--improvement-db", str(self.db),
                    "--findings", str(findings), "--out", str(out), "--create"])
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "REFUSED")
        self.assertEqual(report["evidence_refs_missing"], ["DEV-01#call_9#turn9"])

    def test_the_candidate_keeps_the_link_to_its_evidence(self):
        report = self._run("--create")
        self.assertEqual(report["candidate"]["lesson_id"], self.lesson_id)
        with ImprovementStore(self.db) as store:
            lesson = store.lesson(self.lesson_id)
            self.assertEqual(len(lesson["evidence"]), 2)


class BeforeAfterTests(unittest.TestCase):
    def _result(self, journey_id: str, scores: dict[str, int], **overrides) -> dict:
        row = {
            "journey_id": journey_id, "run_id": "r", "variant": "full", "seed": 1,
            "scenario_id": "DEV-01", "rubric_version": "sj-1.0.0", "rubric_hash": "h",
            "judge_model": "summary", "prompt_version": "sj-prompt-1",
            "criteria": [{"criterion_id": key, "status": "evaluated", "score": value}
                         for key, value in scores.items()],
            "findings": [],
        }
        row.update(overrides)
        return row

    def test_the_noise_band_is_the_spread_of_identical_runs(self):
        band = BEFORE_AFTER.noise_band([
            [self._result("J@full", {"J01": 2, "J02": 2})],
            [self._result("J@full", {"J01": 2, "J02": 4})],
        ])
        self.assertEqual(band["J01"]["spread"], 0)
        self.assertEqual(band["J02"]["spread"], 2)

    def test_a_delta_inside_the_band_is_not_called_an_improvement(self):
        band = {"J02": {"spread": 2, "observations": 4, "scores": [2, 4, 3, 4]}}
        report = BEFORE_AFTER.compare([self._result("J@full", {"J02": 2})],
                                       [self._result("J@full", {"J02": 4})], band)
        self.assertEqual(report["per_criterion"]["J02"]["delta_mean"], 2)
        self.assertFalse(report["per_criterion"]["J02"]["exceeds_noise"])
        self.assertFalse(report["any_criterion_exceeds_noise"])

    def test_a_delta_beyond_the_band_is_marked_as_such(self):
        band = {"J02": {"spread": 1, "observations": 4, "scores": [2, 2, 3, 3]}}
        report = BEFORE_AFTER.compare([self._result("J@full", {"J02": 1})],
                                       [self._result("J@full", {"J02": 4})], band)
        self.assertTrue(report["per_criterion"]["J02"]["exceeds_noise"])
        self.assertTrue(report["any_criterion_exceeds_noise"])

    def test_comparing_runs_made_with_different_settings_is_refused(self):
        report = BEFORE_AFTER.compare(
            [self._result("J@full", {"J02": 2})],
            [self._result("J@full", {"J02": 4}, judge_model="fast")])
        self.assertFalse(report["admissible"])
        self.assertIn("judge_model", report["blockers"])

    def test_runs_with_no_journey_in_common_are_refused(self):
        report = BEFORE_AFTER.compare([self._result("A@full", {"J02": 2})],
                                       [self._result("B@full", {"J02": 4})])
        self.assertFalse(report["admissible"])
        self.assertIn("no_shared_journeys", report["blockers"])

    def test_the_report_says_a_judge_score_alone_proves_nothing(self):
        report = BEFORE_AFTER.compare([self._result("J@full", {"J02": 2})],
                                       [self._result("J@full", {"J02": 3})])
        joined = " ".join(report["interpretation_limits"])
        self.assertIn("holdout", joined)
        self.assertIn("judge_target_failure", joined)


if __name__ == "__main__":
    unittest.main()
