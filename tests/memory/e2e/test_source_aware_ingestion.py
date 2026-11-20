"""A price reaches memory only if the customer was told it.

Three of the graded carryover slots are the agent's output, not the customer's words:
``price_quoted_vnd``, ``promo_code`` and ``variant_sku``. Eight of the twenty-one required
items across the public scenarios belong to them, so the path they take is the largest single
piece of carryover still missing -- and the easiest place to cheat. Calling
``pricing.get_quote`` would be a convenient trigger and would be wrong: the slot is the price
the customer *heard*.

So the tests here are mostly about refusal. What lands in ``quote_history`` has to be a figure
the reply actually stated, with the sentence that stated it, under an episode that exists.
"""
import json
import unittest
from datetime import date
from types import SimpleNamespace

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import (
    MemoryServices, quote_candidates, turn_source,
)
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.settled import settled
from ecommerce_callcenter_agent.agent.working import says_amount
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.memory.store import ProfileQuery

CUSTOMER = "C001"
PHONE = "0901234567"
SKU = "SKU-AP-X"
PRICE = 4890000
CALL_A = "2026-10-20"
CALL_B = "2026-10-24"


def priced_trace(price=PRICE, sku=SKU, on=CALL_A, promo="GIFT-FILTER", result=True):
    trace = {"name": "pricing.get_quote", "args": {"sku": sku, "on": on}}
    if result:
        trace["result"] = {
            "sku": sku, "list_price_vnd": price, "final_price_vnd": price,
            "applied_promos": ([{"promo_code": promo, "type": "gift"}] if promo else []),
            "expired_promos": [], "ineligible_promos": [], "not_applied_exclusive": []}
    return trace


def turn(reply, traces=(), *, turn_id="a1"):
    return {"session_id": "call-a", "turn_id": turn_id, "call_date": CALL_A,
            "channel": "hotline", "final_response": reply,
            "perception": {"entities": []}, "orchestration": {"tool_outcomes": []},
            "tool_calls": list(traces)}


class SaysAmountTests(unittest.TestCase):
    """The check the whole gate rests on."""

    def test_the_vietnamese_surfaces_a_price_actually_takes(self):
        for text in (f"Dạ giá {PRICE} đồng ạ.", "Dạ giá 4.890.000đ ạ.",
                     "Giá bên em là 4 890 000 đồng nhé chị."):
            with self.subTest(text=text):
                self.assertIsNotNone(says_amount(text, PRICE))

    def test_a_different_number_in_the_reply_is_not_this_price(self):
        self.assertIsNone(says_amount("Dạ giá 5.200.000đ ạ.", PRICE))
        self.assertIsNone(says_amount("Dạ em chưa báo giá được ạ.", PRICE))

    def test_a_longer_number_containing_it_does_not_count(self):
        """``48900000`` is ten times the price, not the price."""
        self.assertIsNone(says_amount("Giá 48.900.000đ ạ.", PRICE))

    def test_it_returns_the_sentence_so_there_is_evidence_to_store(self):
        reply = "Dạ em chào chị. Giá bản trắng là 4.890.000đ ạ. Chị cần thêm gì không?"
        self.assertEqual(says_amount(reply, PRICE), "Giá bản trắng là 4.890.000đ ạ.")


class CandidateTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)

    def candidates(self, state):
        return quote_candidates(state, turn_source(state, self.services))

    def test_a_lookup_the_reply_states_becomes_a_quote_with_its_sentence(self):
        found = self.candidates(turn(f"Dạ giá {PRICE} đồng ạ.", [priced_trace()]))
        self.assertEqual(len([c for c in found if c.target == "quote"]), 1)
        candidate = next(c for c in found if c.target == "quote")
        self.assertEqual(candidate.target, "quote")
        self.assertEqual(candidate.payload["price_quoted_vnd"], PRICE)
        self.assertEqual(candidate.payload["promo_code"], "GIFT-FILTER")
        self.assertEqual(candidate.payload["delivery_evidence"]["turn_ref"], "a1")
        self.assertIn(str(PRICE), candidate.payload["delivery_evidence"]["source_text"])

    def test_a_lookup_nobody_voiced_produces_nothing(self):
        """The gate. A pricing call is not a quote, however successful it was."""
        self.assertEqual(
            self.candidates(turn("Dạ em đã kiểm tra, để em tư vấn thêm ạ.",
                                 [priced_trace()])), [])

    def test_a_failed_lookup_produces_nothing_even_if_the_reply_names_a_number(self):
        """Without a result there is no commerce behind the figure, so the reply saying it
        is the agent inventing a price -- which must not be recorded as one we quoted.
        """
        self.assertEqual(
            self.candidates(turn(f"Dạ giá {PRICE} đồng ạ.",
                                 [priced_trace(result=False)])), [])

    def test_a_reply_stating_a_different_price_than_the_tool_returned_is_not_a_quote(self):
        self.assertEqual(
            self.candidates(turn("Dạ giá 5.200.000đ ạ.", [priced_trace()])), [])

    def test_the_provenance_is_the_agents_claim_not_the_customers_words(self):
        candidate = next(c for c in self.candidates(turn(f"Giá {PRICE} đồng ạ.", [priced_trace()])) if c.target == "quote")
        self.assertEqual(str(candidate.provenance.source_kind), "agent_claim")
        self.assertEqual(candidate.actor_kind, "agent")

    def test_an_agent_claim_can_never_be_aimed_at_the_profile(self):
        """Not a convention in this module: the candidate model refuses it, so a price
        cannot drift into the profile and become a standing fact about the person.
        """
        from ecommerce_callcenter_agent.memory.models import MemoryCandidate

        candidate = next(c for c in self.candidates(turn(f"Giá {PRICE} đồng ạ.", [priced_trace()])) if c.target == "quote")
        with self.assertRaises(ValueError):
            MemoryCandidate(**{**candidate.model_dump(), "target": "profile_fact",
                               "canonical_key": "quote.price_quoted_vnd"})

    def test_two_prices_in_one_turn_are_two_quotes(self):
        found = self.candidates(turn(
            f"Dạ bản X {PRICE} đồng, bản Y 5200000 đồng ạ.",
            [priced_trace(), priced_trace(price=5200000, sku="SKU-AP-Y", promo=None)]))
        self.assertEqual({c.payload["sku"] for c in found if c.target == "quote"},
                         {SKU, "SKU-AP-Y"})


    def test_order_quote_units_are_saved_only_when_the_reply_says_each_price(self):
        units = [
            {"sku": SKU, "final_price_vnd": 100, "applied_promos": [
                {"promo_code": "PROMO-A", "discount_vnd": 1}]},
            {"sku": SKU, "final_price_vnd": 50, "applied_promos": [
                {"promo_code": "AIR-2ND-50", "discount_vnd": 2}]},
        ]
        trace = {"name": "pricing.quote_order",
                 "args": {"lines": [{"sku": SKU, "qty": 2}], "on": CALL_A},
                 "result": {"units": units}}
        found = self.candidates(turn(
            "Bản thứ nhất 100 đồng, bản thứ hai 50 đồng.", [trace]))
        self.assertEqual([candidate.payload["price_quoted_vnd"] for candidate in found
                          if candidate.target == "quote"],
                         [100, 50])
        self.assertEqual([candidate.payload["promo_code"] for candidate in found
                          if candidate.target == "quote"],
                         ["PROMO-A", "AIR-2ND-50"])

    def test_unspoken_unit_prices_from_an_order_quote_are_not_saved(self):
        trace = {"name": "pricing.quote_order", "args": {"on": CALL_A},
                 "result": {"units": [
                     {"sku": "SKU-A", "final_price_vnd": 100},
                     {"sku": "SKU-B", "final_price_vnd": 200}]}}
        self.assertEqual(self.candidates(turn("Em đã tra giá giúp chị.", [trace])), [])

class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    """Through the real runtime, because the wiring is where this breaks."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)
        self.commerce = Commerce()

    def runtime(self, script):
        return settled(AgentRuntime(script, crm_client=self.commerce, memory=self.services,
                                    turn_timeout=60))

    async def _quote_a_price(self, reply=f"Dạ giá {PRICE} đồng ạ."):
        script = Script([
            {"calls": ("pricing_get_quote", {"sku": SKU, "on": CALL_A}), "reply": reply}])
        runtime = self.runtime(script)
        response = await runtime.run(AgentRequest(
            session_id="call-a", turn_id="a0", message="Máy đó giá bao nhiêu em?",
            channel="hotline", call_date=CALL_A, identifiers={"phone": PHONE}))
        self.assertEqual(response.status, "completed", response.error)
        return runtime, script

    def rows(self):
        return [dict(row) for row in self.store._conn.execute(
            "SELECT * FROM quote_history")]

    async def test_a_voiced_price_is_in_quote_history_with_its_evidence(self):
        await self._quote_a_price()
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["price_quoted_vnd"], PRICE)
        self.assertEqual(rows[0]["sku"], SKU)
        self.assertEqual(rows[0]["quoted_on"], CALL_A)
        self.assertEqual(rows[0]["customer_ref"], CUSTOMER)
        evidence = json.loads(rows[0]["delivery_evidence_json"])
        self.assertEqual(evidence["turn_ref"], "a0")
        self.assertIn(str(PRICE), evidence["source_text"])
        self.assertEqual(json.loads(rows[0]["source_tool_trace_json"])["args"]["on"], CALL_A)

    async def test_a_price_looked_up_but_not_said_leaves_the_table_empty(self):
        await self._quote_a_price(reply="Dạ em đã tra, để em tư vấn thêm đã ạ.")
        self.assertEqual(self.rows(), [])

    async def test_price_stays_in_quote_history_while_product_is_a_profile_fact(self):
        await self._quote_a_price()
        facts = self.store.load_profile(ProfileQuery(
            customer_ref=CUSTOMER, call_date=date.fromisoformat(CALL_A)))
        self.assertNotIn("quote.price_quoted_vnd", {f.canonical_key for f in facts})
        self.assertEqual({f.value for f in facts if f.canonical_key == "need.product_interest"},
                         {SKU})
        self.assertEqual(self.rows()[0]["price_quoted_vnd"], PRICE)

    async def test_replaying_the_turn_does_not_record_a_second_quote(self):
        runtime, _ = await self._quote_a_price()
        await runtime.run(AgentRequest(
            session_id="call-a", turn_id="a0", message="Máy đó giá bao nhiêu em?",
            channel="hotline", call_date=CALL_A, identifiers={"phone": PHONE}))
        self.assertEqual(len(self.rows()), 1)

    async def test_the_next_call_is_told_the_old_price_as_history_not_as_current(self):
        from ecommerce_callcenter_agent.memory.models import CloseMode, EpisodeOutcome

        runtime_a, _ = await self._quote_a_price()
        runtime_a.close_session(await runtime_a.session_state("call-a"),
                                outcome=EpisodeOutcome.HEN_GOI_LAI,
                                summary_text="Đã báo giá, khách hẹn gọi lại sau.",
                                close_mode=CloseMode.EXPLICIT)

        script = Script([{"reply": "Dạ em kiểm tra lại giá hôm nay cho chị ạ."}])
        runtime_b = self.runtime(script)
        await runtime_b.run(AgentRequest(
            session_id="call-b", turn_id="b0", message="Giá vẫn như hôm trước đúng không em?",
            channel="hotline", call_date=CALL_B, identifiers={"phone": PHONE}))

        state = await runtime_b.session_state("call-b")
        history = state["retrieval_context"]["commerce"]["quotes_history"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["price_quoted_vnd"], PRICE)
        self.assertEqual(history[0]["quoted_on"], CALL_A)
        self.assertFalse(history[0]["is_current_price"])

        # Working memory has no price to state, so the two paths agree: the old figure is
        # available as history and nowhere available as today's offer.
        from ecommerce_callcenter_agent.agent.working import working_projection

        # Either nothing is quoted, or the host re-quoted on today's date (Resume Plan);
        # the stored figure itself never becomes the current price.
        quote = working_projection(state)["quote"]
        self.assertEqual(quote.get("quoted_on", CALL_B), CALL_B)

    async def test_a_stored_quote_is_offered_to_the_next_turn_as_a_carryable_fact(self):
        """The step that was missing, and the reason storing a quote changed no metric.

        Carry-over credit is a set intersection over ``facts_used``, which the evaluation
        adapter builds from the facts *recalled before* a turn. It read ``profile_view``
        only -- and a price is not a profile fact -- so a stored quote was invisible to the
        trace however faithfully the agent repeated it. Four steps, not one: stored,
        recalled, said, recorded.
        """
        from ecommerce_callcenter_agent.evaluation.trace import facts_used_for

        await self._quote_a_price()
        recalled = self.services.recall_engine(CALL_B).quoted_facts(CUSTOMER)
        self.assertIn("price_quoted_vnd", {f.btc_export_key for f in recalled})
        self.assertIn("promo_code", {f.btc_export_key for f in recalled})

        # Said: credited. Not said: not credited -- the same evidence rule as before.
        self.assertEqual(
            facts_used_for(recalled, agent_text=f"Hôm trước bên em báo chị {PRICE} đồng ạ.",
                           tool_calls=[]),
            ["price_quoted_vnd"])
        self.assertEqual(
            facts_used_for(recalled, agent_text="Dạ em kiểm tra lại giá hôm nay ạ.",
                           tool_calls=[]), [])

    async def test_a_quote_recalled_for_one_customer_is_not_offered_for_another(self):
        await self._quote_a_price()
        self.assertEqual(
            self.services.recall_engine(CALL_B).quoted_facts("C999"), ())

    async def test_an_unidentified_caller_records_no_quote(self):
        """``quote_history`` is keyed by customer. Without a resolved caller there is
        nobody to have been told the price."""
        script = Script([
            {"calls": ("pricing_get_quote", {"sku": SKU, "on": CALL_A}),
             "reply": f"Dạ giá {PRICE} đồng ạ."}])
        runtime = self.runtime(script)
        await runtime.run(AgentRequest(
            session_id="call-x", turn_id="x0", message="Máy đó giá bao nhiêu?",
            channel="hotline", call_date=CALL_A, identifiers={}))
        self.assertEqual(self.rows(), [])


class Commerce:
    """Resolves one phone number and publishes the pricing tool only."""

    def __init__(self):
        self.priced = []

    async def list_tools(self):
        return [SimpleNamespace(
            mcp_name="pricing_get_quote", business_name="pricing.get_quote",
            description="Giá một đơn vị theo ngày nghiệp vụ.",
            input_schema={"type": "object", "additionalProperties": False, "properties": {
                "sku": {"type": "string"}, "on": {"type": "string"}},
                "required": ["sku", "on"]})]

    async def call_tool(self, name, arguments, **kwargs):
        if "pricing" not in name:
            return SimpleNamespace(ok=True, error=None, data={
                "found": True, "customer_id": CUSTOMER,
                "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
                "sessions": []}, as_tool_call=lambda: {
                    "name": "crm.get_customer", "args": dict(arguments)})
        self.priced.append(dict(arguments))
        data = priced_trace(on=arguments.get("on", CALL_A))["result"]
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": "pricing.get_quote", "args": dict(arguments), "result": data})


class Script:
    """One scripted step per turn: entities, then a tool call or a reply."""

    def __init__(self, turns):
        self.turns = turns
        self.index = -1
        self.prompts = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            self.index += 1
            return _reply(json.dumps({"intent": "hoi_gia", "entities": [],
                                      "uncertainties": []}, ensure_ascii=False))
        self.prompts.append(messages)
        step = self.turns[min(self.index, len(self.turns) - 1)]
        pending = step.get("calls")
        if pending and not step.get("called"):
            step["called"] = True
            return ModelResponse(choices=[{"message": {
                "role": "assistant", "tool_calls": [{
                    "id": "provider-1", "type": "function",
                    "function": {"name": pending[0],
                                 "arguments": json.dumps(pending[1])}}]}}])
        return _reply(step["reply"])


def _reply(content):
    return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


if __name__ == "__main__":
    unittest.main()
