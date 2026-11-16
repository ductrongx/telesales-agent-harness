"""Tool permissions follow the real risk of each tool, not one blanket identity rule.

* reading or changing an existing order needs a matched customer;
* a new order or a callback needs a number to write against (the caller's line, or one the
  customer said), never a CRM read;
* a transfer to a person is never refused for identity;
* a private token the vault never issued is dropped, not allowed to sink the call;
* a date the model invented is removed from a policy query instead of failing the search.
"""
import random
import unittest
from types import SimpleNamespace

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.nodes.tool import (
    _drop_unknown_tokens, _prepare_arguments, _without_invented_dates,
)


def context(*, caller=None):
    trust = SessionTrust()
    if caller:
        trust.identifiers = {"phone": caller}
    return SimpleNamespace(trust=trust)


def state(status="not_found", *messages):
    return {"identity": {"status": status, "customer_ref": None},
            "messages": [HumanMessage(content=text) for text in messages]}


def random_phone(rng):
    return "09" + "".join(rng.choice("0123456789") for _ in range(8))


class ToolRoleTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(51515)

    def test_handoff_is_never_refused_for_an_unmatched_caller(self):
        for status in ("not_found", "unresolved", "ambiguous", "conflicting"):
            with self.subTest(status=status):
                args, trusted = _prepare_arguments(
                    state(status, "Cho mình gặp nhân viên"), context(), "handoff_transfer",
                    {"brief": {"escalation_reason": "khach_yeu_cau"}})
                self.assertIsNotNone(trusted)
                self.assertEqual(args["brief"]["identity_status"], status)
                self.assertIn("customer_phone", args["brief"])

    def test_a_new_order_uses_the_number_the_customer_said(self):
        for _ in range(10):
            phone = random_phone(self.rng)
            ctx = context()
            token = ctx.trust.vault.token(phone, "PHONE")
            args, trusted = _prepare_arguments(
                state("not_found", f"sđt của mình {token} nhé"), ctx, "order_create",
                {"sku": "X", "qty": 1})
            self.assertEqual(args["customer_phone"], phone)
            self.assertIsNotNone(trusted)

    def test_a_new_hotline_caller_orders_on_their_own_line(self):
        phone = random_phone(self.rng)
        args, _ = _prepare_arguments(state("not_found", "lấy cái đó"), context(caller=phone),
                                     "schedule_callback", {"callback_at": "2026-10-20T10:00"})
        self.assertEqual(args["customer_phone"], phone)

    def test_no_number_at_all_asks_for_one(self):
        with self.assertRaisesRegex(ValueError, "phone_required"):
            _prepare_arguments(state("not_found", "lên đơn"), context(), "order_create", {})

    def test_a_shared_number_never_picks_a_person(self):
        for status in ("ambiguous", "conflicting"):
            with self.subTest(status=status), self.assertRaisesRegex(
                    ValueError, "trusted_identity_required"):
                _prepare_arguments(state(status, "lên đơn"),
                                   context(caller=random_phone(self.rng)), "order_create", {})

    def test_existing_orders_still_need_a_matched_customer(self):
        for name in ("order_status", "order_update"):
            with self.subTest(name=name), self.assertRaisesRegex(
                    ValueError, "trusted_identity_required"):
                _prepare_arguments(state("not_found", "đơn của mình đâu"),
                                   context(caller=random_phone(self.rng)), name,
                                   {"order_id": "OD1"})

    def test_an_invented_address_token_is_dropped_and_a_real_one_kept(self):
        ctx = context()
        real = ctx.trust.vault.token("12 Đường Mới", "ADDR")
        kept = _drop_unknown_tokens({"sku": "X", "address": real}, ctx.trust.vault)
        self.assertEqual(kept["address"], real)
        dropped = _drop_unknown_tokens({"sku": "X", "address": "[[ADDR_77]]"}, ctx.trust.vault)
        self.assertNotIn("address", dropped)
        self.assertEqual(dropped["sku"], "X")

    def test_policy_query_loses_only_the_dates_the_customer_never_said(self):
        source = "Đơn mình đặt 03/10 đổi được không?"
        cleaned = _without_invented_dates(
            "chính sách đổi trả ngày 2026-10-15 cho đơn 03/10", source)
        self.assertNotIn("2026-10-15", cleaned)
        self.assertIn("03/10", cleaned)
        self.assertEqual(_without_invented_dates("đổi trả mấy ngày", source), "đổi trả mấy ngày")


class MultiUnitQuoteTests(unittest.TestCase):
    """A multi-unit order is checked against the order quote the tool returned this call."""

    def quoted_state(self, units):
        import json

        from langchain_core.messages import AIMessage, ToolMessage

        return {"messages": [
            AIMessage(content="", tool_calls=[{"id": "q1", "name": "pricing_quote_order",
                                               "args": {"lines": []}}]),
            ToolMessage(content=json.dumps({"ok": True, "data": {"units": units}}),
                        tool_call_id="q1")], "orchestration": {"tool_outcomes": []}}

    def check(self, state, lines):
        from ecommerce_callcenter_agent.guardrails.action import check_order_quote

        return check_order_quote({"name": "order_create", "args": {"lines": lines}}, state)

    def test_the_quoted_units_are_accepted_whatever_the_cart_says(self):
        rng = random.Random(7)
        for _ in range(10):
            a, b = rng.randrange(100, 9000) * 1000, rng.randrange(100, 9000) * 1000
            state = self.quoted_state([{"sku": "A", "final_price_vnd": a},
                                       {"sku": "B", "final_price_vnd": b}])
            ok = self.check(state, [{"sku": "A", "qty": 1, "price_vnd": a},
                                    {"sku": "B", "qty": 1, "price_vnd": b}])
            self.assertTrue(ok.allowed, ok.code)
            wrong = self.check(state, [{"sku": "A", "qty": 1, "price_vnd": a},
                                       {"sku": "B", "qty": 1, "price_vnd": b + 1000}])
            self.assertEqual(wrong.code, "quote_price_mismatch")

    def test_without_an_order_quote_it_asks_for_one(self):
        state = {"messages": [], "orchestration": {"tool_outcomes": []}}
        decision = self.check(state, [{"sku": "A", "qty": 2, "price_vnd": 1000}])
        self.assertEqual(decision.code, "order_level_quote_required")


if __name__ == "__main__":
    unittest.main()
