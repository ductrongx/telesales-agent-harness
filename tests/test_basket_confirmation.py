import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.basket import basket_refusal, disclosed_basket, resumed_basket
from ecommerce_callcenter_agent.agent.checkout import consent_refusal
from ecommerce_callcenter_agent.agent.memory import MemoryServices, _basket_candidate
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.models import CloseMode
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.perception.intent import YES, read


def quote_messages():
    lines = [{"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}]
    return [
        AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
            {"id": "q", "name": "pricing_quote_order", "args": {"lines": lines}}]),
        ToolMessage(tool_call_id="q", content=json.dumps({"ok": True, "data": {
            "total_vnd": 10_090_000, "units": [
                {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000},
                {"sku": "SKU-AP-Y", "final_price_vnd": 5_200_000},
            ]}})),
        AIMessage(content="Giỏ AirPure X và AirPure Y tổng 10.090.000đ, thanh toán chuyển khoản. Anh chốt giỏ này nhé?",
                  additional_kwargs={"turn_id": "offer"}),
    ]


def buyer(text):
    return HumanMessage(content=text, additional_kwargs={"turn_id": "buyer"})


class BasketConfirmationTests(unittest.TestCase):
    def test_acknowledgement_with_a_lookup_request_does_not_authorize_purchase(self):
        for text in ("OK em kiểm tra rồi báo anh nhé.", "Dạ, kiểm lại rồi nhắn chị nhé.", "OK em, báo lại sau nha."):
            self.assertLess(read("Chị có muốn em lên đơn không?", text)["acts_now"], YES)
            self.assertEqual(consent_refusal({"messages": [*quote_messages(), buyer(text)]}),
                             "customer_confirmation_required")
        self.assertGreaterEqual(read("Chị có muốn em lên đơn không?", "Dạ được em.")["acts_now"], YES)

    def test_the_disclosed_basket_binds_quantities_prices_and_payment(self):
        state = {"call_date": "2026-10-15", "turn_id": "buyer",
                 "messages": [*quote_messages(), buyer("Vâng, lên đơn cho anh.")]}
        shown = disclosed_basket(state)
        self.assertEqual(shown["payment"], "bank")
        args = {"lines": shown["lines"], "payment": "bank"}
        self.assertIsNone(basket_refusal(state, args))
        self.assertEqual(basket_refusal(state, {**args, "payment": "COD"}), "basket_confirmation_required")
        self.assertEqual(basket_refusal(state, {**args, "lines": [shown["lines"][0]]}), "basket_items_changed")
        changed = [{**shown["lines"][0], "price_vnd": 4_900_000}, shown["lines"][1]]
        self.assertEqual(basket_refusal(state, {**args, "lines": changed}), "basket_confirmation_required")

    def test_stored_basket_is_requoted_as_a_group_and_survives_questions_about_one_item(self):
        basket = disclosed_basket({"call_date": "2026-10-15", "messages": quote_messages()})
        state = {"call_date": "2026-10-18", "turn_id": "buyer", "identity": {"status": "resolved"},
                 "call_brief": {"is_returning": True, "previous_basket": basket},
                 "messages": [buyer("Lên đơn giỏ lần trước cho anh nhé."),
                              buyer("AirPure X dùng phòng 25 mét có được không?")]}
        self.assertEqual(resumed_basket(state), basket)
        plan = prefetch_plan(state)
        self.assertEqual([call["name"] for call in plan], ["pricing_quote_order"])
        self.assertEqual(plan[0]["args"]["lines"], [
            {"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}])
        for edit in ("Chị chỉ lấy AirPure X thôi.", "AirPure Y thì bỏ đi em."):
            with self.subTest(edit=edit):
                revised = {**state, "messages": [*state["messages"], buyer(edit)]}
                self.assertIsNone(resumed_basket(revised))

    def test_updated_price_requires_a_new_disclosure_and_approval(self):
        offer = quote_messages()
        original = disclosed_basket({"messages": offer})
        updated = quote_messages()
        result = json.loads(updated[1].content)
        result["data"]["total_vnd"] += 10_000
        result["data"]["units"][0]["final_price_vnd"] += 10_000
        updated[1].content = json.dumps(result)
        updated[2].content = updated[2].content.replace("10.090.000", "10.100.000")
        approved = buyer("Lên đơn giỏ lần trước cho anh nhé.")
        state = {"call_brief": {"previous_basket": original}, "messages": [approved]}
        args = {"lines": disclosed_basket({"messages": updated})["lines"], "payment": "bank"}
        self.assertEqual(basket_refusal(state, args), "basket_confirmation_required")
        state["messages"].extend([*updated, buyer("Vâng em, lên đơn cho anh nhé.")])
        self.assertIsNone(basket_refusal(state, args))

    def test_basket_is_stored_and_read_back_as_one_event(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = SqliteMemoryStore(Path(directory) / "basket.sqlite3")
        self.addCleanup(store.close)
        store.migrate()
        services = MemoryServices(store)
        when = date(2026, 10, 15)
        engine = services.write_engine(when)
        episode, _ = engine.episodes.open(episode_id="ep-offer", customer_ref="buyer",
                                          business_session_ref="first", channel="hotline",
                                          operation_id="open-offer")
        messages = quote_messages()
        source = TurnSource("first", "offer", when)
        candidate = _basket_candidate({"messages": messages, "call_date": when.isoformat(),
                                      "turn_id": "offer", "final_response": messages[-1].content}, source)
        self.assertIsNotNone(candidate)
        result = engine.write_turn(candidates=[candidate], source=source, episode=episode,
                                   subject=SessionSubject(status="resolved", customer_ref="buyer"))
        self.assertEqual(len(result.receipts), 1)
        engine.episodes.close(episode=episode, close_mode=CloseMode.EXPLICIT, operation_id="close-offer")
        recalled = services.load_episodic_snapshot("second", "buyer", "2026-10-19")
        self.assertEqual(recalled["previous_basket"], candidate.payload["basket"])
