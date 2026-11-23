"""perception.intent: one reading of what the customer meant, used by every decision.

These tests feed readings (probabilities), never customer wording: what is checked is how
a reading becomes a decision -- thresholds, the unsure band, earlier turns of the call --
so nothing here can be tuned to how a test set happens to phrase things.
"""
import asyncio
import os
import unittest
from unittest import mock

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.checkout import consent_refusal
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_verdict
from ecommerce_callcenter_agent.agent.stage import signals_from_state
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn
from ecommerce_callcenter_agent.perception import intent
from ecommerce_callcenter_agent.skills.selector import CREATE, MODIFY, select


def reading(**overrides):
    base = {name: 0.0 for name, spec in intent.QUESTIONS.items() if spec["type"] == "noul"}
    base.update({name: None for name, spec in intent.QUESTIONS.items() if spec["type"] == "choice"})
    base.update(overrides)
    return base


def state(*turns, readings=None, **extra):
    """turns: ("customer"|"agent", text); the last customer turn is the current one."""
    messages, turn = [], 0
    for speaker, text in turns:
        if speaker == "customer":
            turn += 1
            messages.append(HumanMessage(content=text, additional_kwargs={"turn_id": f"t{turn}"}))
        else:
            messages.append(AIMessage(content=text, additional_kwargs={"turn_id": f"t{turn}"}))
    return {"messages": messages, "turn_id": f"t{turn}", "intents": readings or {},
            "identity": {"status": "resolved"}, "call_brief": {}, "perception": {},
            "working_slots": {}, **extra}


TWO_TURNS = (("customer", "câu một"), ("agent", "Dạ em nghe ạ."), ("customer", "câu hai"))


class ConsentTests(unittest.TestCase):
    def test_only_a_clear_go_ahead_lets_an_order_through(self):
        for acts_now, expected in ((0.95, None), (0.7, None),
                                   (0.69, "customer_confirmation_required"),
                                   (0.5, "customer_confirmation_required"),
                                   (0.05, "customer_confirmation_required")):
            with self.subTest(acts_now=acts_now):
                s = state(*TWO_TURNS, readings={"t2": reading(acts_now=acts_now)})
                self.assertEqual(consent_refusal(s), expected)

    def test_an_earlier_go_ahead_does_not_count_for_this_turn(self):
        s = state(*TWO_TURNS, readings={"t1": reading(acts_now=0.99), "t2": reading(acts_now=0.1)})
        self.assertEqual(consent_refusal(s), "customer_confirmation_required")


class HandoffTests(unittest.TestCase):
    def verdict(self, **values):
        return handoff_verdict(state(*TWO_TURNS, readings={"t2": reading(**values)}))

    def test_a_clear_request_or_health_question_requires_a_transfer(self):
        self.assertEqual(self.verdict(asks_person=0.9), {"verdict": "required", "reasons": ["customer_asked"]})
        self.assertEqual(self.verdict(health=0.95)["reasons"], ["safety_PB06"])
        self.assertEqual(self.verdict(repeat_unresolved=0.8)["reasons"], ["repeat_unresolved"])

    def test_an_unsure_reading_lets_the_model_judge(self):
        self.assertEqual(self.verdict(asks_person=0.5)["verdict"], "allowed")

    def test_nothing_read_forbids_a_transfer(self):
        self.assertEqual(self.verdict(asks_person=0.1, health=0.1)["verdict"], "forbidden")

    def test_a_request_made_at_an_earlier_turn_still_allows_one(self):
        s = state(*TWO_TURNS, readings={"t1": reading(asks_person=0.9), "t2": reading()})
        self.assertEqual(handoff_verdict(s), {"verdict": "allowed", "reasons": ["customer_asked"]})

    def test_at_the_end_of_the_call_earlier_readings_are_what_counts(self):
        s = state(*TWO_TURNS, readings={"t1": reading(), "t2": reading(health=0.9)})
        self.assertEqual(handoff_verdict(s, continuation=True)["verdict"], "allowed")


class TurnAndStageTests(unittest.TestCase):
    def test_turn_kind_follows_the_reading(self):
        cases = [(dict(acts_now=0.9), "decision"), (dict(deferral="hoi_nguoi_nha"), "deferral"),
                 (dict(objection="doi_thu"), "objection"), (dict(asks=0.8), "question"),
                 (dict(closing=0.9), "closing"), (dict(), "statement")]
        for values, kind in cases:
            with self.subTest(kind=kind):
                s = state(*TWO_TURNS, readings={"t2": reading(**values)})
                self.assertEqual(classify_turn(s)["kind"], kind)

    def test_a_deferral_asks_for_the_callback_procedure(self):
        s = state(*TWO_TURNS, readings={"t2": reading(deferral="can_nhac")})
        self.assertTrue(classify_turn(s)["callback_intent"])

    def test_stage_signals_come_from_the_reading(self):
        s = state(*TWO_TURNS, readings={"t2": reading(deferral="hoi_nguoi_nha", objection="phan_doi_gia",
                                                      revokes=0.9, repeat_unresolved=0.8,
                                                      order_topic="thay_doi")})
        signals = signals_from_state(s)
        self.assertEqual((signals.deferral_kind, signals.objection_kind), ("hoi_nguoi_nha", "phan_doi_gia"))
        self.assertTrue(signals.rejection and signals.order_revoked and signals.impatient)
        self.assertFalse(signals.post_sale)  # walking away is not an after-sales request

    def test_order_procedure_follows_the_reading(self):
        def chosen(**values):
            return select(state(*TWO_TURNS, readings={"t2": reading(**values)})).workflow
        self.assertEqual(chosen(order_topic="thay_doi"), MODIFY)
        self.assertEqual(chosen(order_topic="dat_moi", acts_now=0.9), CREATE)
        self.assertIsNone(chosen(order_topic="dat_moi", acts_now=0.4))
        self.assertIsNone(chosen(order_topic="tinh_trang"))
        self.assertIsNone(chosen(order_topic="dat_moi", acts_now=0.9, revokes=0.9))


class ReaderTests(unittest.TestCase):
    def test_without_a_key_there_is_no_reading(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(asyncio.run(intent.read_intent("", "xin chào")))

    def test_an_unsure_choice_is_not_acted_on(self):
        answers = {"deferral": {"type": "choice", "choice": "can_nhac", "confidence": 0.3},
                   "objection": {"type": "choice", "choice": "doi_thu", "confidence": 0.9},
                   "acts_now": {"type": "noul", "noul": 0.8}}
        parsed = intent._parse(answers)
        self.assertIsNone(parsed["deferral"])
        self.assertEqual(parsed["objection"], "doi_thu")
        self.assertEqual(parsed["acts_now"], 0.8)

    def test_a_failed_request_gives_no_reading(self):
        class Broken:
            async def post(self, *args, **kwargs):
                raise TimeoutError
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "k"}), \
                mock.patch.object(intent, "_http", return_value=Broken()):
            self.assertIsNone(asyncio.run(intent.read_intent("", "xin chào")))


class WorkingNodeTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_read_per_turn_and_a_failure_is_not_retried(self):
        from ecommerce_callcenter_agent.agent.nodes import working

        calls = []

        async def fake(previous, customer):
            calls.append(customer)
            return None
        runtime = mock.Mock(context=mock.Mock(final_continuation=False, intent_task=None))
        s = state(*TWO_TURNS)
        with mock.patch.object(working, "read_intent", fake), \
                mock.patch.object(working, "intent_configured", return_value=True):
            patch = await working.working_node(s, runtime)
            self.assertEqual(patch["intents"], {"t2": None})
            await working.working_node({**s, **patch}, runtime)
        self.assertEqual(calls, ["câu hai"])


if __name__ == "__main__":
    unittest.main()


class BreakerTests(unittest.TestCase):
    def setUp(self):
        intent._failures.clear()
        intent._open_until = 0.0
        self.addCleanup(lambda: (intent._failures.clear(), setattr(intent, "_open_until", 0.0)))

    def test_repeated_failures_skip_the_classifier_for_a_while(self):
        class Broken:
            calls = 0

            async def post(self, *args, **kwargs):
                Broken.calls += 1
                raise TimeoutError
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "k"}), \
                mock.patch.object(intent, "_http", return_value=Broken()):
            for _ in range(intent.BREAK_AFTER + 2):
                self.assertIsNone(asyncio.run(intent.read_intent("", "xin chào")))
        self.assertEqual(Broken.calls, intent.BREAK_AFTER)
