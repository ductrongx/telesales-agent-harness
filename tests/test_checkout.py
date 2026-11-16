"""CheckoutState: one derivation decides whether an order may be placed, for every product.

Parameterised over every product in the catalog that has size/colour variants, never over a
scenario: quote the parent, choose a size and colour, agree, and the host must place the
order for the variant at its quoted unit price. The negative cases are the same walk with
one thing wrong: a variant whose price differs from the one the customer heard, a refusal,
an unresolved customer, a question instead of a request.
"""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.working import capture_quote
from ecommerce_callcenter_agent.guardrails.action import check_order_quote
from ecommerce_callcenter_agent.agent.checkout import (
    assemble_order_create, checkout_view, confirmation_in_transcript, order_refusal,
)

RESOLVER = default_resolver()
VARIANT_PRODUCTS = [sku for sku, product in RESOLVER.products.items()
                    if product.get("variants") and not product["attributes"].get("discontinued")]


def quote_pair(call_id: str, sku: str, price: int, turn_id: str) -> list:
    return [
        AIMessage(content="", tool_calls=[{"id": call_id, "name": "pricing_get_quote",
                                           "args": {"sku": sku}}],
                  additional_kwargs={"turn_id": turn_id}),
        ToolMessage(content=json.dumps({"ok": True, "data": {
            "sku": sku, "final_price_vnd": price, "applied_promos": []}}),
            tool_call_id=call_id, additional_kwargs={"turn_id": turn_id}),
    ]


def model_orders(state: dict, sku: str) -> dict:
    """What reaches the backend when the model orders ``sku`` with a wrong price and no payment."""
    return assemble_order_create(state, {"sku": sku, "qty": 1, "price_vnd": 1})


def entity(name, value, turn_id):
    return {"name": name, "value": value, "source_turn_id": turn_id, "source_text": str(value)}


def walk(parent: str, variant: dict, *, variant_price: int, heard_price: int,
         final_words: str = "Ok lên đơn cho mình nhé.", resolved: bool = True,
         variant_quoted: bool = True) -> dict:
    """Quote parent, tell the price, customer picks size/colour and asks for the order."""
    messages = [HumanMessage(content=f"Cho mình hỏi giá {parent}", additional_kwargs={"turn_id": "t1"}),
                *quote_pair("c1", parent, heard_price, "t1"),
                AIMessage(content=f"Dạ giá hôm nay là {heard_price:,} đồng ạ.".replace(",", "."),
                          additional_kwargs={"turn_id": "t1"}),
                HumanMessage(content=f"Lấy size {variant['size']} màu {variant['color']}. {final_words}",
                             additional_kwargs={"turn_id": "t2"})]
    if variant_quoted:
        messages += quote_pair("c2", variant["variant_sku"], variant_price, "t2")
    return {
        "turn_id": "t2", "messages": messages, "call_date": "2026-10-16",
        "identity": {"status": "resolved" if resolved else "unresolved"},
        "perception": {"entities": [entity("sku", parent, "t1"),
                                    entity("size", variant["size"], "t2"),
                                    entity("color", variant["color"], "t2")]},
        "working_slots": {}, "cart": [], "orchestration": {"tool_outcomes": []},
    }


class VariantCheckoutTests(unittest.TestCase):
    def test_every_variant_product_orders_the_chosen_variant_at_the_quoted_price(self):
        self.assertGreaterEqual(len(VARIANT_PRODUCTS), 4)
        for parent in VARIANT_PRODUCTS:
            for variant in RESOLVER.variants(parent):
                if variant["price_delta_vnd"]:
                    continue
                with self.subTest(parent=parent, variant=variant["variant_sku"]):
                    state = walk(parent, variant, variant_price=1_000_000, heard_price=1_000_000)
                    view = checkout_view(state)
                    self.assertEqual(view["status"], "ready")
                    # The model orders the product by its parent SKU and a wrong price;
                    # what reaches the backend is the chosen variant at its quoted price.
                    self.assertIsNone(order_refusal(state, {"sku": parent},
                                                    "Ok lên đơn cho mình nhé"))
                    self.assertEqual(model_orders(state, parent),
                                     {"sku": variant["variant_sku"], "qty": 1,
                                      "price_vnd": 1_000_000, "payment": "COD"})

    def test_a_chosen_variant_without_its_own_quote_is_quoted_first(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=0, heard_price=900_000, variant_quoted=False)
        view = checkout_view(state)
        self.assertEqual(view["status"], "needs_quote")
        self.assertEqual(view["target_sku"], variant["variant_sku"])
        # Without a quote for that variant the model's order is passed through untouched.
        self.assertEqual(model_orders(state, parent)["sku"], parent)

    def test_a_variant_priced_differently_from_what_was_heard_is_not_ordered(self):
        for parent in VARIANT_PRODUCTS:
            surcharged = [v for v in RESOLVER.variants(parent) if v["price_delta_vnd"]]
            if not surcharged:
                continue
            variant = surcharged[0]
            with self.subTest(parent=parent):
                state = walk(parent, variant, heard_price=1_000_000,
                             variant_price=1_000_000 + variant["price_delta_vnd"])
                view = checkout_view(state)
                self.assertNotEqual(view["status"], "ready")
                self.assertEqual(order_refusal(state, {"sku": variant["variant_sku"]},
                                               "Ok lên đơn cho mình nhé"), "price_not_disclosed")

    def test_words_the_customer_never_said_are_not_an_agreement(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000,
                     final_words="Để mình hỏi thêm đã.")
        for invented in ("Chốt đơn luôn", "khách đồng ý mua", "", None):
            with self.subTest(invented=invented):
                self.assertEqual(order_refusal(state, {"sku": parent}, invented),
                                 "customer_confirmation_required")

    def test_any_wording_the_customer_used_is_accepted_as_cited(self):
        """The check is structural: what counts as agreement is the model's reading."""
        import random

        rng = random.Random(20261115)
        openers = ["Thôi", "Ừ thôi", "Ờ", "Vậy", "Ok", "Thế thì", "Dạ"]
        middles = ["cũng được", "được rồi", "chốt", "lấy luôn", "làm đơn", "đặt giúp"]
        tails = ["em nhé", "cho chị", "đi em", "nha shop", ""]
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        for _ in range(25):
            words = " ".join(w for w in (rng.choice(openers), rng.choice(middles),
                                          rng.choice(tails)) if w)
            question = rng.choice(["Có quà gì không em?", "Giao mấy ngày?", ""])
            state = walk(parent, variant, variant_price=800_000, heard_price=800_000,
                         final_words=f"{question} {words}.".strip())
            with self.subTest(words=words):
                self.assertTrue(confirmation_in_transcript(state, words))
                self.assertTrue(confirmation_in_transcript(state, words.upper() + "!"))
                self.assertIsNone(order_refusal(state, {"sku": parent}, words))

    def test_an_agreement_from_long_ago_is_not_current(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000,
                     final_words="Ok lên đơn cho mình nhé.")
        for index in range(3):
            state["messages"].append(HumanMessage(content=f"Câu hỏi khác số {index}?",
                                                  additional_kwargs={"turn_id": f"x{index}"}))
        self.assertFalse(confirmation_in_transcript(state, "Ok lên đơn cho mình nhé"))

    def test_an_unresolved_customer_is_never_ordered_for(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000, resolved=False)
        self.assertEqual(checkout_view(state)["status"], "needs_identity")

    def test_size_only_leaves_the_colour_to_ask_for(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000,
                     variant_quoted=False)
        state["perception"]["entities"] = [e for e in state["perception"]["entities"]
                                           if e["name"] != "color"]
        view = checkout_view(state)
        self.assertEqual(view["status"], "needs_variant")
        self.assertEqual(view["missing"], ["color"])

    def test_model_order_with_the_parent_sku_is_rewritten_to_the_quoted_variant(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=750_000, heard_price=750_000)
        args = assemble_order_create(state, {"sku": parent, "qty": 1, "price_vnd": 1})
        self.assertEqual(args, {"sku": variant["variant_sku"], "qty": 1,
                                "price_vnd": 750_000, "payment": "COD"})

    def test_payment_follows_the_customer(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=750_000, heard_price=750_000)
        state["perception"]["entities"].append(entity("payment", "bank", "t2"))
        self.assertEqual(model_orders(state, parent)["payment"], "bank")


class ConsentLanguageTests(unittest.TestCase):
    """A product word inside a deferral or a hypothetical is not a decision."""

    def test_deferrals_and_hypotheticals_are_not_order_requests(self):
        from ecommerce_callcenter_agent.agent.turn_kind import has_order_intent

        for text in ("Để cô bàn với ông xã xem có lấy cái quạt này không.",
                     "Nếu lấy cái nồi này thì có tặng gì không em",
                     "Chú định đặt hàng nhưng chưa kịp chốt.",
                     "Mai anh tính lấy máy, hôm nay chưa.",
                     "Trước khi chốt đơn em kiểm tra giúp chị tồn kho nhé."):
            with self.subTest(text=text):
                self.assertFalse(has_order_intent(text))
        for text in ("Ừ chốt đơn cái quạt đứng cho cô nhé.", "Lấy luôn em ơi", "Đặt hàng giúp chú nhé"):
            with self.subTest(text=text):
                self.assertTrue(has_order_intent(text))


    def test_a_longer_yes_to_the_agent_confirmation_question_is_consent(self):
        from ecommerce_callcenter_agent.agent.turn_kind import consents_to_order

        prompt = "Tổng 890.000đ, cô xác nhận để em lên đơn nhé?"
        for text in ("Ừ đúng rồi em. Cô nhận hàng buổi chiều nhé, cảm ơn em.",
                     "Vâng, xác nhận đơn giúp cô."):
            with self.subTest(text=text):
                self.assertTrue(consents_to_order(text, prompt))
        for text in ("Đúng rồi nhưng có giảm thêm không em?", "Vâng, để cô hỏi con gái đã.",
                     "Thôi chưa lấy đâu em."):
            with self.subTest(text=text):
                self.assertFalse(consents_to_order(text, prompt))
        # A yes to something that was not a confirmation question is not consent.
        self.assertFalse(consents_to_order("ok em", "Dạ quạt này bảo hành 12 tháng ạ."))


class ExchangeVariantTests(unittest.TestCase):
    def test_an_invented_variant_is_resolved_from_the_ordered_product(self):
        from ecommerce_callcenter_agent.agent.checkout import assemble_order_update

        for parent in VARIANT_PRODUCTS:
            ordered = RESOLVER.variants(parent)[0]
            other_size = next(v["size"] for v in RESOLVER.variants(parent)
                              if v["size"] != ordered["size"])
            state = {"call_brief": {"orders": [{"order_id": "O-1", "sku": ordered["variant_sku"]}]},
                     "perception": {"entities": [entity("size_new", other_size, "t1")]},
                     "messages": [], "orchestration": {}}
            with self.subTest(parent=parent):
                args = assemble_order_update(state, {"order_id": "O-1", "action": "exchange_size",
                                                     "new_variant_sku": parent + "-INVENTED"})
                chosen = RESOLVER.variant(args["new_variant_sku"])
                self.assertEqual((str(chosen["size"]), chosen["color"]),
                                 (str(other_size), ordered["color"]))


class NamedProductTests(unittest.TestCase):
    """The product the customer names in words wins over what was quoted or remembered."""

    def test_a_named_product_overrides_the_remembered_one(self):
        plain = [sku for sku, p in RESOLVER.products.items()
                 if not p.get("variants") and not p["attributes"].get("discontinued")
                 and not p["attributes"].get("bundle_of")]
        remembered, named = plain[0], plain[1]
        name = RESOLVER.product(named)["name"]
        state = {
            "turn_id": "t1", "call_date": "2026-10-20", "identity": {"status": "resolved"},
            "call_brief": {"is_returning": True,
                           "products_advised": [{"sku": remembered, "price_quoted_vnd": 1}]},
            "messages": [*quote_pair("c0", remembered, 1, "t1"),
                         HumanMessage(content=f"Nhà anh chọn {name} rồi, lên đơn nhé.",
                                      additional_kwargs={"turn_id": "t1"})],
            "perception": {"entities": []}, "working_slots": {}, "cart": [],
            "orchestration": {"tool_outcomes": []},
        }
        self.assertEqual(checkout_view(state)["focus"]["parent_sku"], named)

    def test_a_stated_colour_replaces_a_quoted_variant_of_another_colour(self):
        parent = VARIANT_PRODUCTS[0]
        variants = RESOLVER.variants(parent)
        quoted = variants[0]
        other = next(v for v in variants if v["size"] == quoted["size"] and v["color"] != quoted["color"])
        state = walk(parent, quoted, variant_price=900_000, heard_price=900_000)
        state["perception"]["entities"] = [entity("sku", parent, "t1"),
                                           entity("size", other["size"], "t2"),
                                           entity("color", other["color"], "t2")]
        self.assertEqual(checkout_view(state)["target_sku"], other["variant_sku"])

    def test_the_applied_promotion_travels_with_the_order(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000)
        for message in state["messages"]:
            if isinstance(message, ToolMessage) and variant["variant_sku"] in message.content:
                payload = json.loads(message.content)
                payload["data"]["applied_promos"] = [
                    {"promo_code": "FREE-COD", "type": "freecod", "discount_vnd": 0},
                    {"promo_code": "PROMO-X", "type": "percent", "discount_vnd": 80_000}]
                message.content = json.dumps(payload)
        # The code that changed the price, not the first one listed, and over a 0đ code
        # the model named itself.
        self.assertEqual(model_orders(state, parent)["promo_code"], "PROMO-X")
        args = assemble_order_create(state, {"sku": parent, "qty": 1, "price_vnd": 1,
                                             "promo_code": "FREE-COD"})
        self.assertEqual(args["promo_code"], "PROMO-X")


    def test_order_quote_builds_empty_cart_and_accepts_exact_grouped_units(self):
        sku = next(iter(RESOLVER.products))
        state = {
            "turn_id": "turn-new",
            "call_date": "2026-11-15",
            "cart": [],
            "quote_snapshot": None,
            "orchestration": {"tool_outcomes": [{
                "id": "quote-call",
                "name": "pricing_quote_order",
                "trace": {"args": {"lines": [{"sku": sku, "qty": 3}],
                                   "on": "2026-11-15"}},
                "payload": {"ok": True, "data": {"units": [
                    {"sku": sku, "final_price_vnd": 42_000} for _ in range(3)
                ]}},
            }]},
        }
        state.update(capture_quote(state))
        self.assertEqual(state["cart"], [{"line_id": f"line-{sku}", "sku": sku, "qty": 3}])
        call = {"name": "order_create", "args": {"lines": [
            {"sku": sku, "qty": 3, "price_vnd": 42_000}]}}
        self.assertTrue(check_order_quote(call, state).allowed)
        call["args"]["lines"][0]["price_vnd"] = 42_001
        self.assertEqual(check_order_quote(call, state).code, "quote_price_mismatch")
        call["args"]["lines"][0].update(qty=2, price_vnd=42_000)
        self.assertEqual(check_order_quote(call, state).code, "quote_price_mismatch")

    def test_malformed_empty_cart_quote_does_not_create_basket(self):
        state = {"cart": [], "orchestration": {"tool_outcomes": [{
            "name": "pricing_quote_order",
            "trace": {"args": {"lines": [{"sku": "invalid-product", "qty": True}],
                               "on": "2026-11-15"}},
            "payload": {"ok": True, "data": {"units": [
                {"sku": "invalid-product", "final_price_vnd": 1}]}},
        }]}}
        patch = capture_quote(state)
        self.assertNotIn("cart", patch)
        self.assertNotIn("quote_snapshot", patch)
    def test_order_quote_args_override_named_cart_when_state_cart_is_empty(self):
        sku = next(iter(RESOLVER.products))
        name = RESOLVER.product(sku)["name"]
        state = {
            "turn_id": "turn-new",
            "call_date": "2026-11-15",
            "cart": [],
            "perception": {"entities": [{
                "name": "product_name", "value": name,
                "source_turn_id": "turn-new",
            }]},
            "quote_snapshot": None,
            "orchestration": {"tool_outcomes": [
                {"name": "catalog_search", "payload": {"ok": True, "data": {
                    "items": [{"sku": sku, "name": name}]}}},
                {"name": "pricing_quote_order",
                 "trace": {"args": {"lines": [{"sku": sku, "qty": 3}],
                                    "on": "2026-11-15"}},
                 "payload": {"ok": True, "data": {"units": [
                     {"sku": sku, "final_price_vnd": 42000} for _ in range(3)
                 ]}}},
            ]},
        }
        state.update(capture_quote(state))
        self.assertEqual(state["cart"][0]["qty"], 3)
        self.assertEqual(state["quote_snapshot"]["cart_snapshot"][0]["qty"], 3)


class MultiUnitOrderTests(unittest.TestCase):
    def test_multiple_lines_get_cod_and_unique_quote_discount(self):
        sku = next(iter(RESOLVER.products))
        state = {
            "turn_id": "new-turn",
            "orchestration": {"tool_outcomes": [{
                "name": "pricing_quote_order",
                "trace": {"args": {}},
                "payload": {"ok": True, "data": {"units": [
                    {"sku": sku, "applied_promos": [
                        {"promo_code": "SAVE-A", "discount_vnd": 1200}]},
                    {"sku": sku, "applied_promos": [
                        {"promo_code": "SAVE-A", "discount_vnd": 1200}]},
                ]}},
            }]},
        }
        original = {"lines": [{"sku": sku, "qty": 2, "price_vnd": 5000}]}
        result = assemble_order_create(state, original)
        self.assertEqual(result["payment"], "COD")
        self.assertEqual(result["promo_code"], "SAVE-A")
        self.assertEqual(result["lines"], original["lines"])

    def test_multiple_quote_discounts_do_not_invent_one_order_promo(self):
        sku = next(iter(RESOLVER.products))
        state = {"orchestration": {"tool_outcomes": [{
            "name": "pricing_quote_order", "trace": {"args": {}},
            "payload": {"ok": True, "data": {"units": [
                {"sku": sku, "applied_promos": [
                    {"promo_code": "SAVE-A", "discount_vnd": 1200}]},
                {"sku": sku, "applied_promos": [
                    {"promo_code": "SAVE-B", "discount_vnd": 900}]},
            ]}},
        }]}}
        result = assemble_order_create(state, {"lines": [{"sku": sku, "qty": 2}]})
        self.assertNotIn("promo_code", result)


    def test_other_basket_quote_cannot_supply_promo_and_invalid_payment_is_preserved(self):
        sku, other = list(RESOLVER.products)[:2]
        state = {"orchestration": {"tool_outcomes": [
            {"name": "pricing_quote_order", "payload": {"ok": True, "data": {
                "units": [{"sku": other, "final_price_vnd": 5000,
                           "applied_promos": [
                               {"promo_code": "STALE", "discount_vnd": 4000}]},
                          {"sku": other, "final_price_vnd": 5000,
                           "applied_promos": [
                               {"promo_code": "STALE", "discount_vnd": 4000}]}]}}},
            {"name": "pricing_quote_order", "payload": {"ok": True, "data": {
                "units": [{"sku": sku, "final_price_vnd": 5000, "applied_promos": []},
                          {"sku": sku, "final_price_vnd": 5000, "applied_promos": []}]}}},
        ]}}
        result = assemble_order_create(
            state, {"lines": [{"sku": sku, "qty": 2}], "payment": "unsupported"})
        self.assertEqual(result["payment"], "unsupported")
        self.assertNotIn("promo_code", result)

    def test_malformed_order_lines_do_not_receive_quote_promo(self):
        sku = next(iter(RESOLVER.products))
        state = {"orchestration": {"tool_outcomes": [{
            "name": "pricing_quote_order", "payload": {"ok": True, "data": {
                "units": [{"sku": sku, "applied_promos": [
                    {"promo_code": "SAVE-A", "discount_vnd": 1200}]}]}}
        }]}}
        result = assemble_order_create(state, {"lines": [{"sku": sku, "qty": True}]})
        self.assertNotIn("promo_code", result)

class PreviousCallPriceTests(unittest.TestCase):
    """A price heard on an earlier call counts as heard, unless today's price differs."""

    def state(self, previous_price: int, today: int) -> dict:
        sku = next(sku for sku, p in RESOLVER.products.items() if not p.get("variants"))
        return {
            "turn_id": "t1", "call_date": "2026-10-20",
            "identity": {"status": "resolved"},
            "call_brief": {"is_returning": True, "products_advised": [
                {"sku": sku, "price_quoted_vnd": previous_price, "quoted_on": "2026-10-15"}]},
            "messages": [HumanMessage(content="Ok lên đơn cho anh nhé.",
                                      additional_kwargs={"turn_id": "t1"}),
                         *quote_pair("c1", sku, today, "t1")],
            "perception": {"entities": []}, "working_slots": {}, "cart": [],
            "orchestration": {"tool_outcomes": []}, "_sku": sku,
        }

    def test_unchanged_price_from_an_earlier_call_is_enough(self):
        state = self.state(5_490_000, 5_490_000)
        self.assertEqual(checkout_view(state)["status"], "ready")
        self.assertIsNone(order_refusal(state, {"sku": state["_sku"]}, "lên đơn cho anh"))

    def test_a_changed_price_must_be_told_before_ordering(self):
        state = self.state(5_490_000, 5_290_000)
        self.assertNotEqual(checkout_view(state)["status"], "ready")
        self.assertEqual(order_refusal(state, {"sku": state["_sku"]}, "lên đơn cho anh"),
                         "price_not_disclosed")


if __name__ == "__main__":
    unittest.main()
