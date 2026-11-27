"""The product under discussion is read from the reply, not inferred from the last price.

Compare-then-refer: the agent compares three machines and recommends one; the customer then
says "máy này". Memory, the next turn's lookup and an order must follow the recommendation,
not whichever machine happened to be priced last.
"""
import asyncio
import json
import unittest
from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.advice import focus_from, focus_sku, read_advice
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.checkout import _focus_product, tool_events
from ecommerce_callcenter_agent.agent.memory import advised_candidates, quote_candidates
from ecommerce_callcenter_agent.memory.sources import TurnSource

RESOLVER = default_resolver()
X, Y, LITE = "SKU-AP-X", "SKU-AP-Y", "SKU-XM-4L"


def name(sku):
    return RESOLVER.product(sku)["name"]


def price(sku):
    return f"{RESOLVER.product(sku)['list_price_vnd']:,}đ".replace(",", ".")


class FakeModel:
    def __init__(self, answer: dict):
        self.answer, self.calls = answer, 0

    async def acompletion(self, **kwargs):
        self.calls += 1
        return ModelResponse(choices=[{"message": {
            "role": "assistant", "content": json.dumps(self.answer)}}])


COMPARING = (f"Em khuyên chị lấy {name(Y)} giá {price(Y)} vì có khoá trẻ em. "
             f"{name(X)} giá {price(X)} và {name(LITE)} giá {price(LITE)} thì không có khoá.")


class ReadAdviceTests(unittest.TestCase):
    def read(self, model, customer, reply):
        return asyncio.run(read_advice(model, "fast", customer_text=customer, reply=reply,
                                       turn_id="t2"))

    def test_the_recommendation_is_read_among_the_named_products(self):
        model = FakeModel({"recommended_sku": Y, "alternative_skus": [X, LITE],
                           "customer_chose_sku": None})
        advice = self.read(model, "Nhà chị có bé nhỏ, ngân sách tầm 5 triệu.", COMPARING)
        self.assertEqual(advice["recommended"], Y)
        self.assertEqual(set(advice["alternatives"]), {X, LITE})

    def test_a_product_the_texts_do_not_name_is_refused(self):
        model = FakeModel({"recommended_sku": "SKU-AP-PRO", "alternative_skus": [],
                           "customer_chose_sku": None})
        self.assertIsNone(self.read(model, "chị hỏi máy lọc", COMPARING))

    def test_a_reply_turning_one_product_down_is_read_not_assumed(self):
        model = FakeModel({"recommended_sku": None, "alternative_skus": [X],
                           "customer_chose_sku": None})
        advice = self.read(model, "máy này có khoá trẻ em không em",
                           f"{name(X)} không có khoá trẻ em ạ.")
        self.assertEqual(model.calls, 1)
        self.assertIsNone(advice)

    def test_the_product_the_customer_asked_about_needs_no_model_call(self):
        """It is the product under discussion, not one the agent advised (public J058: "RunLite
        2 Pro có rẻ hơn không?" was remembered as the advice and ordered next call)."""
        model = FakeModel({})
        advice = self.read(model, f"{name(X)} giá bao nhiêu em?", f"{name(X)} giá {price(X)} ạ.")
        self.assertEqual((model.calls, advice["recommended"], advice["discussed"]), (0, None, X))
        self.assertEqual(focus_from(advice, None)["sku"], X)

    def test_the_customer_choice_wins_and_no_reading_keeps_the_focus(self):
        advice = {"recommended": Y, "alternatives": [], "customer_chose": X, "turn_id": "t3"}
        self.assertEqual(focus_from(advice, None)["sku"], X)
        previous = {"sku": Y, "turn_id": "t2"}
        self.assertIs(focus_from(None, previous), previous)

    def test_explicit_advice_about_the_same_product_is_saved_when_grounded(self):
        model = FakeModel({"recommended_sku": Y, "alternative_skus": [], "customer_chose_sku": None})
        advice = self.read(model, f"Nhà có trẻ nhỏ thì dùng {name(Y)} được không?",
                           f"Em khuyên chị dùng {name(Y)} vì có khóa trẻ em.")
        self.assertEqual(advice["recommended"], Y)
        state = _state(focus=focus_from(advice, None))
        state["turn_id"] = "t2"
        source = TurnSource("s", "t2", date(2026, 10, 15))
        self.assertEqual(advised_candidates(state, source), [])
        state["tool_calls"] = [{"id": "catalog", "name": "catalog.search",
                                "result": {"items": [{"sku": Y}]}}]
        self.assertEqual([candidate.value for candidate in advised_candidates(state, source)], [Y])


def _state(*, focus=None, quoted_now=None):
    """Turn 3 of a call: turn 2 priced X (the alternative), the reply recommended Y."""
    messages = [
        HumanMessage(content="Nhà chị có bé nhỏ.", additional_kwargs={"turn_id": "t2"}),
        AIMessage(content="", tool_calls=[{"name": "pricing_get_quote", "id": "q1",
                                           "args": {"sku": X}}],
                  additional_kwargs={"turn_id": "t2"}),
        ToolMessage(content=json.dumps({"ok": True, "data": {"sku": X, "final_price_vnd": 1}}),
                    tool_call_id="q1"),
        AIMessage(content=COMPARING, additional_kwargs={"turn_id": "t2"}),
        HumanMessage(content="Máy này có khuyến mãi gì không em?",
                     additional_kwargs={"turn_id": "t3"}),
    ]
    if quoted_now:
        messages += [
            AIMessage(content="", tool_calls=[{"name": "pricing_get_quote", "id": "q2",
                                               "args": {"sku": quoted_now}}],
                      additional_kwargs={"turn_id": "t3"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {"sku": quoted_now}}),
                        tool_call_id="q2")]
    return {"turn_id": "t3", "messages": messages, "perception": {"entities": []},
            "orchestration": {"tool_outcomes": []}, "cart": [], "working_slots": {},
            "call_brief": {}, **({"product_focus": focus} if focus else {})}


class FocusFollowsTheAdviceTests(unittest.TestCase):
    def focus(self, state):
        return _focus_product(state, tool_events(state), RESOLVER)

    def test_without_a_reading_the_last_priced_product_was_taken(self):
        self.assertEqual(self.focus(_state()), X)

    def test_this_product_means_the_one_recommended(self):
        state = _state(focus={"sku": Y, "recommended": Y, "turn_id": "t2"})
        self.assertEqual(focus_sku(state), Y)
        self.assertEqual(self.focus(state), Y)

    def test_a_product_priced_this_turn_still_comes_first(self):
        state = _state(focus={"sku": Y, "recommended": Y, "turn_id": "t2"}, quoted_now=LITE)
        self.assertEqual(self.focus(state), LITE)


class MemoryKeepsTheAdviceTests(unittest.TestCase):
    def test_only_the_recommended_product_becomes_product_advised(self):
        state = {
            "session_id": "s", "turn_id": "t2", "call_date": "2026-10-15",
            "final_response": COMPARING, "perception": {"entities": []},
            "orchestration": {"tool_outcomes": []}, "working_slots": {}, "call_brief": {},
            "messages": [HumanMessage(content="Nhà chị có bé nhỏ.",
                                      additional_kwargs={"turn_id": "t2"})],
            "tool_calls": [{"name": "pricing.get_quote", "id": "q", "args": {"sku": sku},
                            "result": {"sku": sku, "applied_promos": [],
                                       "final_price_vnd": RESOLVER.product(sku)["list_price_vnd"]}}
                           for sku in (X, Y, LITE)],
            "product_focus": {"sku": Y, "recommended": Y, "alternatives": [X, LITE],
                              "customer_chose": None, "turn_id": "t2"},
        }
        source = TurnSource("s", "t2", date(2026, 10, 15))
        candidates = quote_candidates(state, source)
        interests = [c.value for c in candidates if c.target == "profile_fact"
                     and c.canonical_key == "need.product_interest"]
        self.assertEqual(sorted(interests), sorted([X, Y, LITE]))
        self.assertEqual({c.payload["sku"] for c in candidates if c.target == "quote"},
                         {X, Y, LITE})
        self.assertEqual([c.value for c in advised_candidates(state, source)], [Y])

    def test_a_customers_choice_is_advised_in_their_own_words(self):
        state = {
            "session_id": "s", "turn_id": "t3", "call_date": "2026-10-15", "tool_calls": [],
            "messages": [HumanMessage(content="Thôi chị lấy máy X nhé.",
                                      additional_kwargs={"turn_id": "t3"})],
            "product_focus": {"sku": X, "recommended": Y, "customer_chose": X,
                              "alternatives": [], "turn_id": "t3"},
        }
        (candidate,) = advised_candidates(state, TurnSource("s", "t3", date(2026, 10, 15)))
        self.assertEqual((candidate.value, candidate.provenance.source_kind.value),
                         (X, "customer_utterance"))

    def test_a_reading_from_an_earlier_turn_writes_nothing(self):
        state = {"session_id": "s", "turn_id": "t4", "call_date": "2026-10-15",
                 "tool_calls": [], "messages": [],
                 "product_focus": {"sku": Y, "recommended": Y, "turn_id": "t3"}}
        self.assertEqual(advised_candidates(state, TurnSource("s", "t4", date(2026, 10, 15))), [])


if __name__ == "__main__":
    unittest.main()
