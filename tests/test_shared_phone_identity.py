"""A shared phone: the caller introduces themselves, and only then is one record chosen."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.nodes import identity as identity_module
from ecommerce_callcenter_agent.agent.state import initial_orchestration
from ecommerce_callcenter_agent.guardrails.action import check_control_batch
from ecommerce_callcenter_agent.identity.self_identification import select_candidate

PHONE = "0900000001"
# Shaped like the BTC CRM's shared-number answer: candidates carry no contact fields.
CANDIDATES = [{"customer_id": "C1", "name": "Loan", "honorific": "cô", "orders": []},
              {"customer_id": "C2", "name": "Dung", "honorific": "chị", "orders": []}]


class SharedPhoneCRM:
    def __init__(self):
        self.calls = 0

    async def call_tool(self, name, arguments, **kwargs):
        self.calls += 1
        return SimpleNamespace(ok=True, data={"found": True, "ambiguous": True,
                                              "candidates": [dict(c) for c in CANDIDATES]})


class SelfIntroductionTests(unittest.TestCase):
    def pick(self, text):
        return select_candidate([text], CANDIDATES)

    def test_a_self_introduction_selects_that_candidate(self):
        for text, expected in (
            ("A lô, cô Loan đây. Số này nhà cô dùng chung", "C1"),
            ("Dạ, chị là Dung, số này có người nhà chị dùng chung", "C2"),
            ("Chào em, chị Dung nhắn từ Zalo riêng của chị đây", "C2"),
            ("Ừ, cô hiểu. Cô là Loan đây, hôm trước cô nhờ kiểm tra", "C1"),
            ("tên chị là Dung nha", "C2"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pick(text), expected)

    def test_mentioning_someone_else_is_not_an_introduction(self):
        for text in ("Số này cô với Dung dùng chung. Dung đã mua gì?",
                     "nhà cô dùng chung số này",       # "dùng" is not the name "Dung"
                     "Phòng khách khoảng hai mươi mét vuông"):
            with self.subTest(text=text):
                self.assertIsNone(self.pick(text))

    def test_the_speaker_is_chosen_even_when_the_other_name_follows(self):
        self.assertEqual(self.pick("Dạ, chị Dung đây, số này chị với cô Loan dùng chung."), "C2")

    def test_two_introductions_or_a_shared_name_choose_nobody(self):
        self.assertIsNone(self.pick("cô Loan đây. Mà chị là Dung"))
        twins = [{"customer_id": "C1", "name": "Loan"}, {"customer_id": "C2", "name": "Loan"}]
        self.assertIsNone(select_candidate(["cô Loan đây"], twins))

    def test_a_masked_name_still_matches_through_its_token(self):
        self.assertEqual(select_candidate(["cô [[NAME_1]] đây"], CANDIDATES,
                                          {"loan": ["[[NAME_1]]"]}), "C1")

    def test_a_bare_name_is_evidence_only_as_an_answer_to_the_identity_prompt(self):
        self.assertIsNone(select_candidate(["Dung"], CANDIDATES))
        self.assertEqual(select_candidate(["Dung ạ."], CANDIDATES, answering_name_question=True), "C2")
        self.assertIsNone(select_candidate(["Dung hay Loan?"], CANDIDATES, answering_name_question=True))


class IdentityNodeTests(unittest.TestCase):
    def setUp(self):
        self.trust = SessionTrust()
        self.trust.identifiers = {"phone": PHONE}
        self.crm = SharedPhoneCRM()
        runtime = SimpleNamespace(context=SimpleNamespace(trust=self.trust, crm_client=self.crm))
        patcher = patch.object(identity_module, "get_runtime", return_value=runtime)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.messages = []

    def state(self, turn, text=None, task=None, entities=()):
        if text is not None:
            self.messages.append(HumanMessage(content=text, additional_kwargs={"turn_id": turn}))
        orchestration = {**initial_orchestration(), "task": task}
        return {"turn_id": turn, "messages": list(self.messages),
                "perception": {"intent": "inquiry", "entities": list(entities),
                               "uncertainties": []},
                "identity": {"status": "unresolved", "customer_ref": None, "identifiers": {},
                             "matches": [], "reason": "no_identifier", "input_revision": 0,
                             "checked_revision": None},
                "orchestration": orchestration}

    def run_node(self, state):
        return asyncio.run(identity_module.identity_node(state))

    def test_no_introduction_stays_ambiguous_and_loads_nobody(self):
        update = self.run_node(self.state("t1", "Máy lọc AirPure X giá bao nhiêu?"))
        self.assertEqual(update["identity"]["status"], "ambiguous")
        self.assertIsNone(update["identity"]["customer_ref"])
        self.assertEqual(len(update["identity"]["matches"]), 2)

    def test_the_host_asks_without_naming_candidates_and_can_use_the_direct_answer(self):
        from ecommerce_callcenter_agent.agent.nodes.orchestrator import orchestrator_node

        first = self.state("t1", "Giá AirPure X bao nhiêu?")
        first.update(self.run_node(first))
        runtime = SimpleNamespace(context=SimpleNamespace(final_continuation=False, opening_call=False))
        route = asyncio.run(orchestrator_node(first, runtime))
        self.assertEqual(route["orchestration"]["next_action"], "respond")
        question, = route["messages"]
        self.assertIsInstance(question, AIMessage)
        self.assertIn("cho em xin tên", question.content)
        self.assertNotIn("Loan", question.content)
        self.assertNotIn("Dung", question.content)
        self.messages.append(question)
        response = self.state("t2", "Dung ạ.")
        response["identity"] = first["identity"]
        resolved = self.run_node(response)["identity"]
        self.assertEqual((resolved["status"], resolved["customer_ref"]), ("resolved", "C2"))
        self.assertEqual(self.crm.calls, 1)

    def test_an_introduction_in_the_turn_resolves_with_the_weaker_reason(self):
        update = self.run_node(self.state("t1", "A lô, cô Loan đây. Số này nhà cô dùng chung"))
        identity = update["identity"]
        self.assertEqual((identity["status"], identity["customer_ref"], identity["reason"]),
                         ("resolved", "C1", "self_identified"))
        self.assertEqual(len(identity["matches"]), 1)
        # The number that matched is attached, so transfers and orders have a phone.
        self.assertEqual(self.trust.identity.matches[0]["phone"], PHONE)

    def test_the_choice_survives_later_turns_without_another_lookup(self):
        self.run_node(self.state("t1", "Dạ, chị là Dung"))
        update = self.run_node(self.state("t2", "Máy còn hàng không em?"))
        self.assertEqual(update["identity"]["customer_ref"], "C2")
        self.assertEqual(self.crm.calls, 1)

    def test_a_speaker_change_drops_the_choice(self):
        self.run_node(self.state("t1", "Dạ, chị là Dung"))
        change = [{"name": "speaker_changed", "value": True, "source_turn_id": "t2",
                   "source_text": "cô Loan nghe máy"}]
        self.trust.identifiers = {"phone": PHONE}
        # Private-context invalidation has its own tests; it needs a full session state.
        with patch.object(identity_module, "invalidate_private_context", return_value={}):
            update = self.run_node(self.state("t2", "Alo, ai đầu dây vậy", entities=change))
        self.assertIsNone(self.trust.selected_ref)
        self.assertNotEqual(update["identity"].get("customer_ref"), "C2")

    def test_select_customer_needs_the_customers_own_introduction(self):
        self.run_node(self.state("t1", "Số này cô với Dung dùng chung nha"))
        for args, code in (
            ({"candidate_ref": "C9"}, "unknown_candidate"),
            # Nobody introduced themselves: "cô với Dung dùng chung" names Dung, not as the caller.
            ({"candidate_ref": "C1"}, "customer_did_not_introduce_candidate"),
            ({"candidate_ref": "C2"}, "customer_did_not_introduce_candidate"),
        ):
            with self.subTest(code=code):
                task = {"action": "select_customer", "call_id": "x", "arguments": args}
                update = self.run_node(self.state("t1", task=task))
                self.assertEqual(update["identity"]["status"], "ambiguous")
                self.assertEqual(update["orchestration"]["last_result"]["code"], code)

    def test_select_customer_after_the_customer_introduced_themselves_resolves(self):
        self.run_node(self.state("t1", "Máy này giá sao em?"))
        self.messages.append(HumanMessage(content="Dạ, chị là Dung nha em",
                                          additional_kwargs={"turn_id": "t2"}))
        task = {"action": "select_customer", "call_id": "x",
                "arguments": {"candidate_ref": "C2"}}
        state = self.state("t2", task=task)
        state["orchestration"]["identity_attempted_for_turn_id"] = "t2"
        update = self.run_node(state)
        self.assertEqual((update["identity"]["status"], update["identity"]["customer_ref"]),
                         ("resolved", "C2"))


class ControlBatchTests(unittest.TestCase):
    def call(self, args):
        return {"name": "select_customer", "args": args, "id": "1"}

    def test_select_customer_requires_a_candidate(self):
        self.assertTrue(check_control_batch([self.call({"candidate_ref": "C1"})], []).allowed)
        self.assertFalse(check_control_batch([self.call({"candidate_ref": " "})], []).allowed)
        self.assertFalse(check_control_batch(
            [self.call({"candidate_ref": "C1", "customer_quote": "cô Loan đây"})], []).allowed)


if __name__ == "__main__":
    unittest.main()
