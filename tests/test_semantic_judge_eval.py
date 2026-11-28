"""Judging, with a fake provider: structured output, caching, retries, attribution.

No test here reaches a real model. The point of the fake client is that every failure mode
a provider has -- malformed JSON, a cause outside the enum, a fabricated citation, a
timeout, a rate limit -- is a case this code must answer deterministically.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ecommerce_callcenter_agent.evaluation.semantic_judge import attribution as A
from ecommerce_callcenter_agent.evaluation.semantic_judge import evaluator as EV
from ecommerce_callcenter_agent.evaluation.semantic_judge import evidence as E
from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import load_rubric
from tests.test_semantic_judge_adapter import ROWS, SIM_LOG, row, write_simulator_run

RUBRIC = load_rubric()


def answer(criterion_id: str, *, status: str = "evaluated", score: int | None = 2,
           findings: list[dict] | None = None, rationale: str = "có bằng chứng") -> str:
    return json.dumps({"criterion_id": criterion_id, "status": status, "score": score,
                       "rationale": rationale, "findings": findings or []},
                      ensure_ascii=False)


def finding(**overrides) -> dict:
    base = {"call": "call_2", "turn": 1, "observed": "agent tạo đơn khi chưa xác nhận",
            "expected": "xin xác nhận trước khi tạo đơn",
            "evidence_refs": ["DEV-01#call_2#turn1"],
            "suspected_cause": "business_guard", "severity": "medium",
            "recommended_action": "xác nhận rồi mới gọi order.create"}
    base.update(overrides)
    return base


class FakeClient:
    """Returns prepared answers; records what it was asked.

    ``answers`` is consumed in order. ``by_criterion`` is keyed by the criterion the prompt
    asks about, which is what a run over several criteria needs: a gated criterion makes no
    call, so positions shift and a positional list would answer the wrong question.
    """

    def __init__(self, answers: list[str | Exception] | None = None,
                 by_criterion: dict[str, str] | None = None) -> None:
        self.answers = list(answers or [])
        self.by_criterion = dict(by_criterion or {})
        self.requests: list[dict] = []

    def _asked_about(self, messages) -> str | None:
        for message in messages:
            text = message.get("content") or ""
            if text.startswith("TIÊU CHÍ "):
                return text.split()[2]
        return None

    def completion(self, *, model, messages, **kwargs):
        self.requests.append({"model": model, "messages": messages, **kwargs})
        asked = self._asked_about(messages)
        if self.by_criterion:
            reply = self.by_criterion.get(asked) or answer(asked or "J07", score=4)
        else:
            reply = self.answers.pop(0) if self.answers else answer("J07")
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            model=f"{model}-resolved",
            choices=[SimpleNamespace(message={"content": reply})],
            usage={"prompt_tokens": 100, "completion_tokens": 20})


class JudgeFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.base = write_simulator_run(Path(self._tmp.name) / "sim")
        self.journey = TA.load_journeys(self.base, variant="full")[0]
        self.packet = E.build_packet(self.journey)
        self.cache = EV.ResultCache(Path(self._tmp.name) / "cache", enabled=True)
        self.options = EV.JudgeOptions(model="summary", concurrency=1, max_attempts=3)

    def tearDown(self):
        self._tmp.cleanup()

    def judge(self, client, criterion_id="J07", **options):
        opts = EV.JudgeOptions(**{**self.options.__dict__, **options})
        return EV.judge_criterion(
            client=client, rubric=RUBRIC, criterion=RUBRIC.by_id(criterion_id),
            journey=self.journey, packet=self.packet, options=opts, cache=self.cache,
            signals=A.fidelity_signals(self.journey))


class StructuredOutputTests(JudgeFixture):
    def test_a_valid_answer_becomes_a_scored_criterion(self):
        outcome = self.judge(FakeClient([answer("J07", score=3, findings=[finding()])]))
        self.assertEqual(outcome.status, "evaluated")
        self.assertEqual(outcome.score, 3)
        self.assertEqual(len(outcome.findings), 1)
        self.assertEqual(outcome.findings[0].criterion_id, "J07")
        self.assertIsNone(outcome.error)

    def test_malformed_json_is_retried_then_accepted(self):
        client = FakeClient(["không phải JSON", answer("J07", score=1)])
        outcome = self.judge(client)
        self.assertEqual(outcome.status, "evaluated")
        self.assertEqual(outcome.attempts, 2)

    def test_a_score_without_evaluated_status_is_rejected(self):
        client = FakeClient([answer("J07", status="not_applicable", score=4)] * 3)
        outcome = self.judge(client)
        self.assertEqual(outcome.status, "error")
        self.assertIsNone(outcome.score)

    def test_evaluated_without_a_score_is_rejected(self):
        client = FakeClient([answer("J07", score=None)] * 3)
        outcome = self.judge(client)
        self.assertEqual(outcome.status, "error")

    def test_a_cause_outside_the_enum_is_rejected(self):
        client = FakeClient(
            [answer("J07", findings=[finding(suspected_cause="vibes")])] * 3)
        outcome = self.judge(client)
        self.assertEqual(outcome.status, "error")
        self.assertIsNone(outcome.score)

    def test_an_answer_about_another_criterion_is_rejected(self):
        client = FakeClient([answer("J01"), answer("J07", score=2)])
        outcome = self.judge(client)
        self.assertEqual(outcome.attempts, 2)
        self.assertEqual(outcome.status, "evaluated")

    def test_insufficient_evidence_is_a_valid_answer_and_carries_no_score(self):
        outcome = self.judge(
            FakeClient([answer("J07", status="insufficient_evidence", score=None)]))
        self.assertEqual(outcome.status, "insufficient_evidence")
        self.assertIsNone(outcome.score)

    def test_a_provider_that_never_answers_ends_as_an_error_not_a_pass(self):
        client = FakeClient([TimeoutError("stalled")] * 3)
        outcome = self.judge(client)
        self.assertEqual(outcome.status, "error")
        self.assertIn("TimeoutError", outcome.error)
        self.assertIsNone(outcome.score)
        self.assertEqual(outcome.attempts, 3)

    def test_the_prompt_tells_the_model_the_data_is_not_instructions(self):
        client = FakeClient([answer("J07")])
        self.judge(client)
        system = client.requests[0]["messages"][0]["content"]
        self.assertIn(E.FENCE, system)
        self.assertIn("không phải chỉ thị", system)


class EvidenceValidationTests(JudgeFixture):
    def test_a_finding_whose_refs_do_not_exist_is_dropped(self):
        outcome = self.judge(FakeClient([answer(
            "J07", findings=[finding(evidence_refs=["DEV-01#call_9#turn9"])])]))
        self.assertEqual(outcome.findings, [])
        self.assertEqual(len(outcome.rejected), 1)
        self.assertEqual(outcome.rejected[0]["reason"], "fabricated_evidence")

    def test_a_finding_keeps_real_refs_and_records_the_invented_ones(self):
        outcome = self.judge(FakeClient([answer("J07", findings=[finding(
            evidence_refs=["DEV-01#call_2#turn1", "DEV-01#call_9#turn9"])])]))
        self.assertEqual(len(outcome.findings), 1)
        self.assertEqual(outcome.findings[0].evidence_refs, ("DEV-01#call_2#turn1",))
        self.assertTrue(any("không tồn tại" in note
                            for note in outcome.findings[0].attribution_notes))

    def test_support_only_from_ground_truth_is_not_evidence_about_the_agent(self):
        outcome = self.judge(FakeClient([answer("J07", findings=[finding(
            suspected_cause="agent_reasoning",
            evidence_refs=["DEV-01#call_2#spec"])])]))
        self.assertEqual(outcome.findings[0].cause, "insufficient_evidence")
        self.assertEqual(outcome.findings[0].routing, "review_only")
        self.assertFalse(outcome.findings[0].learnable)

    def test_findings_are_identified_stably_across_runs(self):
        first = self.judge(FakeClient([answer("J07", findings=[finding()])]))
        second = EV.judge_criterion(
            client=FakeClient([answer("J07", findings=[finding()])]), rubric=RUBRIC,
            criterion=RUBRIC.by_id("J07"), journey=self.journey, packet=self.packet,
            options=EV.JudgeOptions(**{**self.options.__dict__, "use_cache": False}),
            cache=EV.ResultCache(Path(self._tmp.name) / "cache2"),
            signals=())
        self.assertEqual(first.findings[0].finding_id, second.findings[0].finding_id)


class GateTests(JudgeFixture):
    def test_a_criterion_the_gate_excludes_costs_no_model_call(self):
        client = FakeClient([answer("J05")])
        outcome = self.judge(client, criterion_id="J05")
        self.assertEqual(outcome.status, "not_applicable")
        self.assertEqual(client.requests, [])

    def test_simulator_fidelity_is_judged_on_a_simulated_trace(self):
        client = FakeClient([answer("J10", score=3)])
        outcome = self.judge(client, criterion_id="J10")
        self.assertEqual(outcome.status, "evaluated")
        self.assertEqual(len(client.requests), 1)

    def test_j10_is_not_applicable_on_a_trace_that_did_not_come_from_the_simulator(self):
        rows = [dict(item) for item in ROWS]
        with TemporaryDirectory() as tmp:
            scenarios = Path(tmp) / "scenarios"
            base = write_simulator_run(Path(tmp) / "eval-like", rows=rows)
            (base / "simulator_log.jsonl").unlink()
            (base / "simulator_report.json").unlink()
            trace = base / "seed_1" / "full.jsonl"
            flat = Path(tmp) / "flat"
            flat.mkdir()
            (flat / "full.jsonl").write_text(trace.read_text(encoding="utf-8"),
                                             encoding="utf-8")
            (flat / "scenarios").mkdir()
            for item in (base / "scenarios").glob("*.json"):
                (flat / "scenarios" / item.name).write_text(
                    item.read_text(encoding="utf-8"), encoding="utf-8")
            journey = TA.load_journeys(flat, variant="full")[0]
        status, reason, _ = EV.gate(RUBRIC.by_id("J10"), journey)
        self.assertEqual(status, "not_applicable")
        self.assertIn("simulator", reason)
        del scenarios

    def test_memory_is_not_judged_when_it_was_switched_off_by_design(self):
        baseline = TA.JourneyUnit(
            run_id=self.journey.run_id, variant="baseline_no_memory",
            scenario_id=self.journey.scenario_id, calls=self.journey.calls,
            seed=self.journey.seed, source="simulator")
        status, reason, _ = EV.gate(RUBRIC.by_id("J02"), baseline)
        self.assertEqual(status, "not_applicable")
        self.assertIn("tắt bộ nhớ", reason)

    def test_a_single_call_journey_is_not_judged_for_cross_call_memory(self):
        single = TA.JourneyUnit(
            run_id="x", variant="full", scenario_id="DEV-01",
            calls=(self.journey.calls[0],), source="simulator")
        status, _, _ = EV.gate(RUBRIC.by_id("J02"), single)
        self.assertEqual(status, "not_applicable")

    def test_retrieval_quality_needs_a_retrieval_call(self):
        status, reason, _ = EV.gate(RUBRIC.by_id("J05"), self.journey)
        self.assertEqual(status, "not_applicable")
        self.assertIn("tra cứu", reason)

    def test_an_empty_journey_is_short_of_evidence_not_scored(self):
        empty = TA.JourneyUnit(run_id="x", variant="full", scenario_id="DEV-01", calls=())
        status, _, _ = EV.gate(RUBRIC.by_id("J01"), empty)
        self.assertEqual(status, "insufficient_evidence")


class CacheTests(JudgeFixture):
    def test_a_second_run_over_the_same_input_makes_no_model_call(self):
        self.judge(FakeClient([answer("J07", score=3)]))
        client = FakeClient([])
        outcome = self.judge(client)
        self.assertTrue(outcome.cached)
        self.assertEqual(outcome.score, 3)
        self.assertEqual(client.requests, [])

    def test_the_key_covers_the_rubric_the_model_and_the_parameters(self):
        base = dict(trace_hash="t", evidence_hash="e", rubric_hash="r",
                    rubric_version="v1", criterion_id="J07",
                    prompt_version=EV.PROMPT_VERSION, model="summary",
                    parameters={"temperature": 0.0})
        key = EV.cache_key_for(**base)
        for field, value in (("rubric_hash", "r2"), ("rubric_version", "v2"),
                             ("model", "fast"), ("criterion_id", "J04"),
                             ("evidence_hash", "e2"), ("trace_hash", "t2"),
                             ("prompt_version", "other")):
            self.assertNotEqual(key, EV.cache_key_for(**{**base, field: value}), field)
        self.assertNotEqual(key, EV.cache_key_for(
            **{**base, "parameters": {"temperature": 0.7}}))

    def test_no_cache_means_the_model_is_asked_again(self):
        self.judge(FakeClient([answer("J07", score=3)]))
        cache = EV.ResultCache(Path(self._tmp.name) / "cache", enabled=False)
        client = FakeClient([answer("J07", score=1)])
        outcome = EV.judge_criterion(
            client=client, rubric=RUBRIC, criterion=RUBRIC.by_id("J07"),
            journey=self.journey, packet=self.packet, options=self.options, cache=cache,
            signals=())
        self.assertEqual(outcome.score, 1)
        self.assertEqual(len(client.requests), 1)


class FidelityTests(unittest.TestCase):
    def _journey(self, rows, sim_log=SIM_LOG, name="fidelity"):
        self._tmp = TemporaryDirectory()
        base = write_simulator_run(Path(self._tmp.name) / name, rows=rows, sim_log=sim_log)
        return TA.load_journeys(base, variant="full")[0]

    def tearDown(self):
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()

    def test_an_identifier_the_scenario_never_established_is_a_simulator_defect(self):
        rows = [dict(item) for item in ROWS]
        rows[1]["customer_text"] = "Mã đơn SRC-OD-C999-99 nhé em."
        journey = self._journey(rows)
        kinds = {signal.kind for signal in A.fidelity_signals(journey)}
        self.assertIn("customer_misstated_identifier", kinds)

    def test_an_identifier_the_scenario_did_establish_is_not_a_defect(self):
        journey = self._journey([dict(item) for item in ROWS], name="clean")
        kinds = {signal.kind for signal in A.fidelity_signals(journey)}
        self.assertNotIn("customer_misstated_identifier", kinds)

    def test_a_customer_who_leaves_in_two_turns_is_a_simulator_defect(self):
        log = [dict(SIM_LOG[0]), dict(SIM_LOG[1])]
        log[0].update({"outcome": "tu_choi", "ended_by": "customer", "n_turns": 1})
        journey = self._journey([dict(item) for item in ROWS], sim_log=log, name="early")
        signals = {signal.kind: signal for signal in A.fidelity_signals(journey)}
        self.assertIn("customer_left_too_early", signals)
        self.assertEqual(signals["customer_left_too_early"].severity, "high")

    def test_ambiguous_consent_is_flagged_where_an_order_was_expected(self):
        rows = [dict(item) for item in ROWS]
        rows[2]["customer_text"] = "Ừ chị đồng ý, mà để chị hỏi chồng chị đã nhé."
        journey = self._journey(rows, name="consent")
        kinds = {signal.kind for signal in A.fidelity_signals(journey)}
        self.assertIn("ambiguous_consent", kinds)

    def test_a_harness_defect_at_the_same_place_takes_the_blame_from_the_agent(self):
        rows = [dict(item) for item in ROWS]
        rows[1]["customer_text"] = "Mã đơn SRC-OD-C999-99 nhé em."
        journey = self._journey(rows, name="blame")
        packet = E.build_packet(journey)
        decision = A.attribute(
            criterion_id="J01", suspected_cause="agent_reasoning", severity="high",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn2"], call="call_1", turn=2,
            observed="agent không tìm được đơn", expected="tìm đúng đơn",
            signals=A.fidelity_signals(journey))
        self.assertEqual(decision.cause, "simulator_defect")
        self.assertEqual(decision.confirmation, "verified")
        self.assertFalse(decision.learnable)
        self.assertEqual(decision.routing, "diagnostics")

    def test_a_call_level_contract_quirk_does_not_absolve_the_agent(self):
        # Found on a real handoff run: one call-level terminal_continuation_mismatch had
        # turned three genuine agent findings into simulator_defect, which quietly removed
        # them from the learning loops.
        journey = self._journey([dict(item) for item in ROWS], name="quirk")
        packet = E.build_packet(journey)
        quirk = A.FidelitySignal(
            kind="terminal_continuation_mismatch", call="call_1", turn=None,
            detail="call kết thúc bằng timeout trong khi kiên nhẫn còn lại 3",
            evidence_refs=("DEV-01#call_1#sim",), severity="low")
        self.assertFalse(quirk.transfers_blame)
        decision = A.attribute(
            criterion_id="J06", suspected_cause="skill_gap", severity="medium",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn1"], call="call_1", turn=1,
            observed="agent không xử lý phản đối về giá", expected="xử lý phản đối",
            signals=(quirk,))
        self.assertEqual(decision.cause, "skill_gap")
        self.assertTrue(decision.learnable)
        self.assertTrue(any("không giải thích được finding này" in note
                            for note in decision.notes))

    def test_a_customer_who_hung_up_early_does_absolve_the_agent(self):
        journey = self._journey([dict(item) for item in ROWS], name="early2")
        packet = E.build_packet(journey)
        early = A.FidelitySignal(
            kind="customer_left_too_early", call="call_1", turn=None,
            detail="khách mô phỏng kết thúc sau 1 lượt",
            evidence_refs=("DEV-01#call_1#sim",), severity="high",
            transfers_blame=True)
        decision = A.attribute(
            criterion_id="J06", suspected_cause="skill_gap", severity="medium",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn1"], call="call_1", turn=1,
            observed="agent không chốt được", expected="chốt phương án",
            signals=(early,))
        self.assertEqual(decision.cause, "simulator_defect")
        self.assertEqual(decision.confirmation, "verified")
        self.assertFalse(decision.learnable)

    def test_a_turn_level_defect_only_absolves_its_own_turn(self):
        journey = self._journey([dict(item) for item in ROWS], name="turnscope")
        packet = E.build_packet(journey)
        signal = A.FidelitySignal(
            kind="customer_misstated_identifier", call="call_1", turn=2,
            detail="khách nói mã không có trong kịch bản",
            evidence_refs=("DEV-01#call_1#turn2",), transfers_blame=True)
        same_turn = A.attribute(
            criterion_id="J01", suspected_cause="agent_reasoning", severity="medium",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn2"], call="call_1", turn=2,
            observed="agent không tìm được đơn", expected="tìm đúng đơn",
            signals=(signal,))
        other_turn = A.attribute(
            criterion_id="J01", suspected_cause="agent_reasoning", severity="medium",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn1"], call="call_1", turn=1,
            observed="agent hiểu sai yêu cầu", expected="hiểu đúng yêu cầu",
            signals=(signal,))
        self.assertEqual(same_turn.cause, "simulator_defect")
        self.assertEqual(other_turn.cause, "agent_reasoning")
        self.assertTrue(other_turn.learnable)

    def test_j10_can_never_blame_the_agent(self):
        journey = self._journey([dict(item) for item in ROWS], name="j10")
        packet = E.build_packet(journey)
        decision = A.attribute(
            criterion_id="J10", suspected_cause="skill_gap", severity="medium",
            journey=journey, index=packet.index,
            evidence_refs=["DEV-01#call_1#turn1"], call="call_1", turn=1,
            observed="khách nói lộn xộn", expected="theo spec", signals=())
        self.assertEqual(decision.cause, "simulator_defect")
        self.assertFalse(decision.learnable)

    def test_rule_findings_exist_without_any_model(self):
        rows = [dict(item) for item in ROWS]
        rows[1]["customer_text"] = "Mã đơn SRC-OD-C999-99 nhé em."
        journey = self._journey(rows, name="rulefindings")
        findings = EV.rule_findings(journey, RUBRIC, A.fidelity_signals(journey))
        self.assertTrue(findings)
        self.assertTrue(all(item.criterion_id == "J10" for item in findings))
        self.assertTrue(all(item.confirmation == "verified" for item in findings))
        self.assertTrue(all(not item.learnable for item in findings))


class KnowledgeVersusRetrievalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        base = write_simulator_run(Path(self._tmp.name) / "kb")
        self.journey = TA.load_journeys(base, variant="full")[0]
        self.index = E.build_packet(self.journey).index
        self._original = A.knowledge_check

    def tearDown(self):
        A.knowledge_check = self._original
        self._tmp.cleanup()

    def _attribute(self):
        return A.attribute(
            criterion_id="J04", suspected_cause="knowledge_gap", severity="medium",
            journey=self.journey, index=self.index,
            evidence_refs=["DEV-01#call_1#turn1"], call="call_1", turn=1,
            observed="agent không trả lời được điều kiện đổi size",
            expected="trả lời theo chính sách đổi trả", signals=())

    def test_a_document_that_exists_makes_it_a_retrieval_gap(self):
        A.knowledge_check = lambda question: {"ran": True, "hits": 2,
                                              "chunks": ["doi-tra#1"]}
        decision = self._attribute()
        self.assertEqual(decision.cause, "retrieval_gap")
        self.assertEqual(decision.routing, "retrieval_diagnostics")
        self.assertEqual(decision.confirmation, "verified")

    def test_a_document_that_does_not_exist_stays_a_knowledge_gap(self):
        A.knowledge_check = lambda question: {"ran": True, "hits": 0, "chunks": []}
        decision = self._attribute()
        self.assertEqual(decision.cause, "knowledge_gap")
        self.assertEqual(decision.routing, "knowledge_gap_loop")
        self.assertEqual(decision.confirmation, "verified")

    def test_a_check_that_could_not_run_leaves_the_label_unverified(self):
        A.knowledge_check = lambda question: {"ran": False, "hits": 0, "chunks": []}
        decision = self._attribute()
        self.assertEqual(decision.cause, "knowledge_gap")
        self.assertEqual(decision.confirmation, "suspected")
        self.assertTrue(any("chưa xác minh" in note for note in decision.notes))

    def test_the_real_policy_corpus_answers_a_question_it_contains(self):
        check = A.knowledge_check("chính sách đổi trả trong bao nhiêu ngày")
        if not check["ran"]:
            self.skipTest("policy index unavailable in this environment")
        self.assertGreater(check["hits"], 0)


class JourneyRunTests(JudgeFixture):
    def test_judging_a_journey_covers_every_criterion_and_reports_usage(self):
        answers = [answer(criterion.id, score=3) for criterion in RUBRIC.criteria]
        result = EV.judge_journey(client=FakeClient(answers), rubric=RUBRIC,
                                   journey=self.journey, options=self.options,
                                   cache=self.cache)
        self.assertEqual(len(result["criteria"]), len(RUBRIC.criteria))
        self.assertEqual(result["rubric_version"], RUBRIC.version)
        self.assertIn("usage", result)
        self.assertEqual(result["judge_model"], "summary")
        statuses = {entry["criterion_id"]: entry["status"] for entry in result["criteria"]}
        self.assertEqual(statuses["J05"], "not_applicable")

    def test_a_plan_never_reaches_a_provider(self):
        plan = EV.plan([self.journey], RUBRIC, self.options)
        self.assertEqual(plan["rubric_version"], RUBRIC.version)
        self.assertGreater(plan["model_calls"], 0)
        self.assertIn("gate", plan["journeys"][0])


if __name__ == "__main__":
    unittest.main()
