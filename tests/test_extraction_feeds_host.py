"""Memory and the guards use the model's reading of the customer, not the rules alone.

Regression for BTC SAMPLE-01 (2026-11-22): the rules did not read "Nhà chị có bé nhỏ", so
the advisor ranked without the child-lock need and handed the model Xiaomi Smart 4 Lite
(no lock) as the best fit; memory then recorded it and the next call followed it.
"""
import asyncio
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.advisor import recommendation
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.contracts import Entity, PerceptionResult
from ecommerce_callcenter_agent.agent.working import slots_with_extraction

RESOLVER = default_resolver()
SKUS = ("SKU-AP-X", "SKU-AP-Y", "SKU-XM-4L")


def _item(sku: str) -> dict:
    product = RESOLVER.product(sku)
    return {"sku": sku, "name": product["name"], "list_price_vnd": product["list_price_vnd"],
            "attributes": product.get("attributes") or {}}


def _entity(name, value, text) -> dict:
    return {"name": name, "value": value, "source_turn_id": "t2", "source_text": text}


def _state() -> dict:
    said = "Nhà chị có bé nhỏ, ngân sách tầm 5 triệu thôi em."
    return {
        "turn_id": "t2", "call_brief": {}, "orchestration": {"tool_outcomes": []},
        "working_slots": {"session:self/room_area_m2": {
            "name": "room_area_m2", "scope": "session:self", "value": 25, "status": "stated",
            "evidence": ["25 mét vuông"], "source_turn_id": "t1"}},
        "messages": [
            AIMessage(content="", tool_calls=[{"name": "catalog_search", "id": "c1", "args": {}}]),
            ToolMessage(content=json.dumps({"ok": True, "data": {
                "items": [_item(sku) for sku in SKUS]}}), tool_call_id="c1"),
            HumanMessage(content=said, additional_kwargs={"turn_id": "t2"}),
        ],
        # What the rules read: the budget, not the child.
        "perception": {"intent": "product_inquiry", "uncertainties": [],
                       "entities": [_entity("budget_vnd", 5_000_000, "ngân sách tầm 5 triệu")]},
    }


def _model_reading() -> PerceptionResult:
    return PerceptionResult(intent="product_inquiry", uncertainties=[], entities=[
        Entity.model_validate(_entity("budget_vnd", 5_000_000, "ngân sách tầm 5 triệu")),
        Entity.model_validate(_entity("has_children", True, "Nhà chị có bé nhỏ"))])


def _task(result=None, *, pending=False):
    loop = asyncio.new_event_loop()
    future = loop.create_future()
    if not pending:
        future.set_result(result)
    loop.close()
    return future


class RulesAloneTests(unittest.TestCase):
    def test_rules_alone_would_pick_the_wrong_machine(self):
        self.assertEqual(recommendation(_state())["sku"], "SKU-XM-4L")


class WorkingMemoryLearnsFromTheReadingTests(unittest.TestCase):
    def test_the_need_reaches_working_memory_for_the_rest_of_the_call(self):
        state = _state()
        entities = [e.model_dump(mode="json") for e in _model_reading().entities]
        slots = slots_with_extraction(state, entities)["working_slots"]
        self.assertTrue(any(slot["name"] == "has_children" and slot["value"] is True
                            for slot in slots.values()))
        later = {**state, "turn_id": "t3", "working_slots": slots,
                 "perception": {"intent": "other", "uncertainties": [], "entities": []}}
        self.assertEqual(recommendation(later)["sku"], "SKU-AP-Y")


if __name__ == "__main__":
    unittest.main()
