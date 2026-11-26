"""Dates the customer says reach the policy search; quotes say when promotions end;
one conversation sends one transfer.
"""
import json
import random
import re
import unittest
from datetime import date

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.agent.nodes.retrieval import _stated_dates
from ecommerce_callcenter_agent.agent.nodes.tool import (
    _handoff_already_sent, _without_invented_dates,
)
from ecommerce_callcenter_agent.agent.promotions import with_validity
from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

SERVER_DATE = re.compile(
    r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}/\d{4}|\d{1,2}/\d{1,2})(?!\d)")
DAYS = ["một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín", "mười", "mười một",
        "mười hai", "mười ba", "mười bốn", "mười lăm", "mười sáu", "mười bảy", "mười tám",
        "mười chín", "hai mươi", "hai mươi mốt", "hai mươi hai", "hai mươi ba", "hai mươi tư",
        "hai mươi lăm", "hai mươi sáu", "hai mươi bảy", "hai mươi tám"]
MONTHS = ["một", "hai", "ba", "tư", "năm", "sáu", "bảy", "tám", "chín", "mười", "mười một",
          "mười hai"]


class StatedDateTests(unittest.TestCase):
    def test_spoken_order_and_receipt_dates_are_read(self):
        rng = random.Random(7)
        for _ in range(20):
            d1, m1 = rng.randrange(28), rng.randrange(9)
            d2, m2 = rng.randrange(28), m1 + 1
            text = (f"Giả sử đơn đặt ngày {DAYS[d1]} tháng {MONTHS[m1]}, "
                    f"nhận hàng ngày {DAYS[d2]} tháng {MONTHS[m2]} thì đổi được không?")
            with self.subTest(text=text):
                got = _stated_dates(text, "2026-12-20")
                self.assertEqual(got["order_created_at"], date(2026, m1 + 1, d1 + 1))
                self.assertEqual(got["received_at"], date(2026, m2 + 1, d2 + 1))

    def test_a_date_after_the_call_is_last_year(self):
        self.assertEqual(_stated_dates("anh nhận hàng hôm 28/12", "2026-01-05")["received_at"],
                         date(2025, 12, 28))

    def test_a_date_with_no_event_word_is_not_assigned(self):
        self.assertEqual(_stated_dates("hôm 12/10 trời mưa to quá", "2026-10-20"), {})


class PolicyQueryDateTests(unittest.TestCase):
    def test_dates_said_in_words_survive_and_pass_the_server_check(self):
        source = "đơn tạo ngày ba mươi tháng chín, nhận ngày hai tháng mười thì sao em"
        query = "Đơn tạo 30/09/2026, nhận 02/10; hôm nay 2026-10-16 áp dụng bản nào?"
        cleaned = _without_invented_dates(query, source)
        self.assertIn("30/9", cleaned)
        self.assertNotIn("2026-10-16", cleaned)
        self.assertEqual(set(SERVER_DATE.findall(cleaned))
                         - set(SERVER_DATE.findall(canonical(source))), set())


class PromotionValidityTests(unittest.TestCase):
    def test_every_named_promotion_gets_its_dates_and_nothing_upcoming(self):
        quote = {"sku": "SKU-AP-X", "final_price_vnd": 1,
                 "applied_promos": [{"promo_code": "GIFT-FILTER"}],
                 "expired_promos": ["AP-SEP"], "ineligible_promos": []}
        enriched = with_validity(quote, "SKU-AP-X", "2026-10-20")
        self.assertEqual(set(enriched["promo_validity"]), {"GIFT-FILTER", "AP-SEP"})
        self.assertTrue(all(v["start"] and v["end"] for v in enriched["promo_validity"].values()))
        self.assertNotIn("upcoming_promos", enriched)
        self.assertNotIn("promo_validity", quote, "the tool's own result is not mutated")


class HandoffOnceTests(unittest.TestCase):
    def history(self, payload):
        return {"messages": [
            AIMessage(content="", tool_calls=[{"id": "h1", "name": "handoff_transfer",
                                               "args": {"brief": {}}}]),
            ToolMessage(content=json.dumps(payload), tool_call_id="h1")],
            "orchestration": {"tool_outcomes": []}}

    def test_a_sent_transfer_blocks_a_second_one(self):
        self.assertTrue(_handoff_already_sent(self.history(
            {"ok": True, "data": {"ticket_id": "HT0001", "status": "queued"}})))

    def test_a_failed_transfer_can_be_retried(self):
        self.assertFalse(_handoff_already_sent(self.history(
            {"ok": True, "data": {"error": "brief_invalid", "missing": ["next_action"]}})))


class VariantChoiceTests(unittest.TestCase):
    """The customer chooses size and colour; the agent never picks them."""

    def state(self, *texts):
        from langchain_core.messages import HumanMessage

        return {"messages": [HumanMessage(content=t) for t in texts],
                "perception": {"entities": []}, "working_slots": {}, "call_brief": {}}

    def test_every_variant_needs_what_the_customer_left_out(self):
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
        from ecommerce_callcenter_agent.agent.checkout import unstated_attributes

        resolver = default_resolver()
        rng = random.Random(77)
        parents = [s for s, p in resolver.products.items() if p.get("variants")]
        for _ in range(12):
            variant = rng.choice(resolver.variants(rng.choice(parents)))
            size, color = variant["size"], variant["color"]
            with self.subTest(sku=variant["variant_sku"]):
                both = self.state(f"lấy size {size} màu {color} nhé")
                self.assertEqual(unstated_attributes(both, variant["variant_sku"]), [])
                only_size = self.state(f"lấy size {size} nhé")
                self.assertIn("color", unstated_attributes(only_size, variant["variant_sku"]))

    def test_a_remembered_choice_counts(self):
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
        from ecommerce_callcenter_agent.agent.checkout import unstated_attributes

        variant = default_resolver().variants(
            next(s for s, p in default_resolver().products.items() if p.get("variants")))[0]
        state = self.state("lấy như lần trước nhé")
        state["call_brief"] = {"profile_facts": {"size": str(variant["size"]),
                                                 "color": variant["color"]}}
        self.assertEqual(unstated_attributes(state, variant["variant_sku"]), [])


class OrderUpdateClaimTests(unittest.TestCase):
    def test_a_claimed_change_needs_an_executed_update(self):
        from ecommerce_callcenter_agent.guardrails.output import validate_output

        claim = "Dạ, em đã cập nhật đơn sang size 41 rồi. Anh chờ giao nhé."
        self.assertNotIn("cập nhật đơn sang", validate_output(claim, {"tool_calls": []}))
        # What order.update actually returns: a ticket naming the order it changed.
        done = {"tool_calls": [{"name": "order.update",
                                "result": {"order_id": "OD1", "status": "updated"}}]}
        self.assertEqual(validate_output(claim, done), claim)
        policy = "Dạ, chính sách cho đổi size một lần miễn phí ạ."
        self.assertEqual(validate_output(policy, {"tool_calls": []}), policy)


class StatedAddressTests(unittest.TestCase):
    def address(self, text):
        from langchain_core.messages import HumanMessage
        from ecommerce_callcenter_agent.agent.checkout import stated_delivery_address

        return stated_delivery_address({"messages": [HumanMessage(content=text)]})

    def test_addresses_said_after_a_delivery_verb(self):
        self.assertEqual(self.address("Gửi hàng về bốn mươi hai Lý Thường Kiệt, Hải Châu nha em"),
                         "42 Lý Thường Kiệt, Hải Châu")
        self.assertEqual(self.address("địa chỉ giao là 9 Hùng Vương, Quận 5, TP.HCM nhé"),
                         "9 Hùng Vương, Quận 5, TP.HCM")

    def test_references_are_not_addresses(self):
        for text in ("giao về chỗ cũ như lần trước nhé", "Với địa chỉ này có miễn phí không em?",
                     "giao về Đà Lạt mất mấy ngày?", "giao về Đà Lạt", "giao về Hai Bà Trưng"):
            with self.subTest(text=text):
                self.assertIsNone(self.address(text))


class BriefCompletionTests(unittest.TestCase):
    def test_missing_written_fields_are_named_and_known_facts_filled(self):
        from ecommerce_callcenter_agent.agent.nodes.tool import _complete_brief

        state = {"messages": [], "call_date": "2026-10-20", "perception": {"entities": []},
                 "working_slots": {}, "cart": [], "orchestration": {"tool_outcomes": []},
                 "call_brief": {"products_advised": [{"sku": "SKU-AP-X", "price_quoted_vnd": 4890000}]}}
        brief, missing = _complete_brief(state, {"escalation_reason": "khách cần xác minh"})
        self.assertEqual(set(missing), {"conversation_summary", "open_questions", "next_action"})
        self.assertEqual(brief["price_quoted_vnd"], 4890000)
        complete = {"escalation_reason": "a", "conversation_summary": "b",
                    "open_questions": ["c"], "next_action": "d"}
        self.assertEqual(_complete_brief(state, complete)[1], [])


if __name__ == "__main__":
    unittest.main()
