"""The host books a callback itself when both the agreement and the moment are certain.

Agreement comes from the classifier's reading (given here as probabilities); the moment
from the customer's words or the agent's accepted proposal. Sentences are written for these
tests. Every case where either is uncertain must be left to the model.
"""
import asyncio
import json
import unittest
from datetime import date, timedelta
from unittest import mock

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.nodes import orchestrator
from ecommerce_callcenter_agent.agent.nodes.observe import observe_node
from ecommerce_callcenter_agent.perception import intent

CALL = "2026-11-04"
TOMORROW = (date.fromisoformat(CALL) + timedelta(days=1)).isoformat()


def reading(**overrides):
    return {**intent.read("", ""), **overrides}


AGREED = dict(callback_agreed=0.95)


def state(customer: str, *, agent: str = "Dạ em ghi nhận ạ.", values=AGREED, resolved=True,
          extra_messages=()):
    messages = [HumanMessage(content="Chị hỏi máy lọc không khí", additional_kwargs={"turn_id": "t1"}),
                AIMessage(content=agent, additional_kwargs={"turn_id": "t1"}),
                *extra_messages,
                HumanMessage(content=customer, additional_kwargs={"turn_id": "t2"})]
    return {"messages": messages, "turn_id": "t2", "call_date": CALL,
            "intents": {} if values is None else {"t2": reading(**values)},
            "identity": {"status": "resolved" if resolved else "unresolved"},
            "call_brief": {}, "perception": {}, "working_slots": {}, "cart": [],
            "orchestration": {"tool_outcomes": []}}


def context(*, continuation=False):
    return mock.Mock(final_continuation=continuation, crm_client=object())


class HostCallbackTests(unittest.TestCase):
    def call(self, s, **kwargs):
        return orchestrator._host_callback(s, context(**kwargs))

    def test_an_agreed_callback_at_one_moment_is_booked(self):
        made = self.call(state("ok em, 3 giờ chiều mai gọi chị nhé"))
        self.assertEqual(made["name"], "schedule_callback")
        self.assertEqual(made["args"]["callback_at"], f"{TOMORROW}T15:00")
        self.assertTrue(made["args"]["note"])
        self.assertNotIn("customer_phone", made["args"])

    def test_a_yes_to_the_agents_proposed_moment_is_booked(self):
        made = self.call(state("ok em", agent="Dạ em gọi lại chị lúc 10h sáng mai được không ạ?"))
        self.assertEqual(made["args"]["callback_at"], f"{TOMORROW}T10:00")

    def test_uncertain_cases_are_left_to_the_model(self):
        cases = {
            "no reading": state("3 giờ chiều mai gọi chị nhé", values=None),
            "unsure agreement": state("3 giờ chiều mai gọi chị nhé", values=dict(callback_agreed=0.5)),
            "walking away": state("3 giờ chiều mai gọi chị nhé", values=dict(callback_agreed=0.9, revokes=0.8)),
            "a question": state("3 giờ chiều mai gọi chị được không?", values=dict(callback_agreed=0.9, asks=0.9)),
            "two named hours": state("08:00 hoặc 20:00 mai gọi chị nhé"),
            "no moment": state("để chị nghĩ thêm rồi em gọi lại sau nhé"),
            "unknown caller": state("3 giờ chiều mai gọi chị nhé", resolved=False),
            "transfer required": state("3 giờ chiều mai cho chị gặp nhân viên",
                                       values=dict(callback_agreed=0.9, asks_person=0.95)),
        }
        for name, s in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(self.call(s))

    def test_not_at_the_end_of_the_call(self):
        self.assertIsNone(self.call(state("3 giờ chiều mai gọi chị nhé"), continuation=True))

    def test_once_per_call_and_once_per_turn(self):
        def already(at):
            booked = AIMessage(content="", tool_calls=[{"id": "c9", "name": "schedule_callback",
                                                         "args": {"callback_at": at}}],
                               additional_kwargs={"turn_id": "t1"})
            return (booked, ToolMessage(
                content=json.dumps({"ok": True, "data": {"callback_id": "CB1", "callback_at": at}}),
                tool_call_id="c9", name="schedule_callback"))

        # Khách nhắc lại đúng giờ đã hẹn: không đặt lần nữa.
        self.assertIsNone(self.call(state("3 giờ chiều mai gọi chị nhé",
                                          extra_messages=already(f"{TOMORROW}T15:00"))))
        # Khách chốt một giờ khác: host phát lệnh lần nữa, và đó là một lần DỜI lịch —
        # ChatStore cập nhật đúng hàng đang mở thay vì ghi thêm (xem
        # test_callbacks_end_to_end::RealToolFlowTests).
        moved = self.call(state("3 giờ chiều mai gọi chị nhé",
                                extra_messages=already(f"{TOMORROW}T09:00")))
        self.assertIsNotNone(moved)
        self.assertEqual(moved["args"]["callback_at"], f"{TOMORROW}T15:00")
        s = state("3 giờ chiều mai gọi chị nhé")
        s["messages"].append(AIMessage(content="", tool_calls=[{"id": "c1", "name": "schedule_callback",
                                                                 "args": {}}],
                                       additional_kwargs={"turn_id": "t2",
                                                          "origin": orchestrator.HOST_WRITE}))
        self.assertIsNone(self.call(s))


class HostRoundTests(unittest.TestCase):
    def test_a_host_write_does_not_use_one_of_the_models_rounds(self):
        s = state("3 giờ chiều mai gọi chị nhé")
        s["messages"].append(AIMessage(content="", tool_calls=[{"id": "c1", "name": "schedule_callback",
                                                                 "args": {}}],
                                       additional_kwargs={"turn_id": "t2",
                                                          "origin": orchestrator.HOST_WRITE}))
        s["tool_calls"] = []
        s["orchestration"] = {"tool_outcomes": [{"id": "c1", "name": "schedule_callback",
                                                 "payload": {"ok": True, "data": {}}}],
                              "step_count": 3, "tool_rounds": 0, "tool_repairs": 0}
        patch = asyncio.run(observe_node(s, mock.Mock()))
        self.assertEqual(patch["orchestration"]["tool_rounds"], 0)


if __name__ == "__main__":
    unittest.main()


class HostOrderTests(unittest.TestCase):
    """A complete single-item checkout with a clear go-ahead is placed by the host."""

    def setUp(self):
        from tests.test_checkout import RESOLVER, VARIANT_PRODUCTS, walk

        self.parent = VARIANT_PRODUCTS[0]
        self.variant = next(v for v in RESOLVER.variants(self.parent) if not v["price_delta_vnd"])
        self.walk = walk

    def checkout(self, *, values=None, variant_price=800_000, heard_price=800_000, resolved=True):
        s = self.walk(self.parent, self.variant, variant_price=variant_price,
                      heard_price=heard_price, resolved=resolved)
        values = dict(acts_now=0.95, order_topic="dat_moi") if values is None else values
        s["intents"] = {"t2": reading(**values)}
        return s

    def test_a_clear_go_ahead_on_a_ready_checkout_is_placed(self):
        made = orchestrator._host_order(self.checkout(), context())
        self.assertEqual(made["name"], "order_create")
        self.assertEqual(made["args"]["sku"], self.variant["variant_sku"])
        self.assertEqual(made["args"]["price_vnd"], 800_000)
        self.assertEqual(made["args"]["qty"], 1)

    def test_anything_less_is_left_to_the_model(self):
        cases = {
            "unsure go-ahead": self.checkout(values=dict(acts_now=0.5, order_topic="dat_moi")),
            "a change to an existing order": self.checkout(values=dict(acts_now=0.95, order_topic="thay_doi")),
            "walking away": self.checkout(values=dict(acts_now=0.95, order_topic="dat_moi", revokes=0.9)),
            "price changed since heard": self.checkout(variant_price=850_000, heard_price=800_000),
            "unknown customer": self.checkout(resolved=False),
        }
        for name, s in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(orchestrator._host_order(s, context()))
        self.assertIsNone(orchestrator._host_order(self.checkout(), context(continuation=True)))

    def test_not_after_an_order_was_already_placed_in_the_call(self):
        s = self.checkout()
        s["messages"] += [
            AIMessage(content="", tool_calls=[{"id": "o1", "name": "order_create",
                                               "args": {"sku": self.variant["variant_sku"]}}],
                      additional_kwargs={"turn_id": "t2"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {"order_id": "OD1"}}),
                        tool_call_id="o1", name="order_create")]
        self.assertIsNone(orchestrator._host_order(s, context()))
