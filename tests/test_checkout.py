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
    assemble_order_create, checkout_view, consent_refusal, order_refusal, retracted_skus,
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


class CheckoutConsentTests(unittest.TestCase):
    def test_address_reply_keeps_only_the_previously_accepted_offer(self):
        messages = [
            HumanMessage(content="Máy lọc AirPure Mini giá sao em?", additional_kwargs={"turn_id": "t1"}),
            *quote_pair("quote", "SKU-AP-MINI", 2_190_000, "t1"),
            AIMessage(content="Dạ AirPure Mini giá 2.190.000đ, giao COD ạ.", additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content="Chốt AirPure Mini nhé.", additional_kwargs={"turn_id": "t2"}),
            AIMessage(content="Dạ, cho em địa chỉ nhận hàng nhé.", additional_kwargs={"turn_id": "t2"}),
        ]
        args = {"sku": "SKU-AP-MINI", "qty": 1, "price_vnd": 2_190_000, "payment": "COD",
                "address": "18 Nguyễn Trãi, Quận 5, TP.HCM"}
        address = "Giao về số 18 Nguyễn Trãi, Quận 5, TP.HCM."
        for text, order, expected in (
            (address, args, None),
            (address, {**args, "sku": "SKU-AP-X"}, "customer_confirmation_required"),
            (address, {**args, "qty": 2}, "customer_confirmation_required"),
            (address, {**args, "price_vnd": 2_490_000}, "customer_confirmation_required"),
            (address, {**args, "payment": "bank"}, "customer_confirmation_required"),
            (f"{address} Giờ em trả chuyển khoản nhé.", args, "customer_confirmation_required"),
            (f"Khoan chốt nhé. {address}", args, "customer_confirmation_required"),
            (f"{address} Phí giao hàng bao nhiêu?", args, "customer_confirmation_required"),
        ):
            with self.subTest(text=text, order=order):
                state = {"turn_id": "t3", "messages": [*messages, HumanMessage(
                    content=text, additional_kwargs={"turn_id": "t3"})]}
                self.assertEqual(consent_refusal(state, args=order), expected)

        changed_price = messages[-1].model_copy(update={
            "content": "Dạ giá mới là 2.490.000đ, cho em địa chỉ giao hàng nhé.",
        })
        state = {"turn_id": "t3", "messages": [*messages[:-1], changed_price,
                 HumanMessage(content=address, additional_kwargs={"turn_id": "t3"})]}
        self.assertEqual(consent_refusal(state, args=args), "customer_confirmation_required")

    def test_delivery_instruction_answers_a_priced_checkout_offer(self):
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        args = {"sku": "SKU-AP-MINI", "qty": 1, "price_vnd": 2_190_000,
                "payment": "COD", "address": address}
        quote = [HumanMessage(content="Em báo giá AirPure Mini nhé", additional_kwargs={"turn_id": "t1"}),
                 *quote_pair("quote", "SKU-AP-MINI", 2_190_000, "t1")]
        for prompt, answer, allowed in (
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Giao về {address} giúp chị, trả tiền mặt khi nhận.", True),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Rẻ hơn năm trăm ngàn rồi! Giao COD về {address} giúp chị.", True),
            ("AirPure Mini giá 2.190.000đ. Cho em xin địa chỉ và chọn COD hay chuyển khoản để lên đơn nhé.",
             f"Địa chỉ nhận là {address}, thanh toán qua hình thức banking.", False),
            ("AirPure Mini giá 2.190.000đ. Cho em xin địa chỉ để lên đơn nhé.",
             f"Địa chỉ nhận là {address}, thanh toán COD.", True),
            ("AirPure Mini giá 2.190.000đ. Mình cho em xin địa chỉ để xuất đơn nhé.",
             f"Địa chỉ nhận là số {address}, trả tiền mặt cho shipper.", True),
            ("AirPure Mini giá 2.190.000đ. Anh cho em xin địa chỉ nhận hàng để lên đơn nhé.",
             f"Nhận tại số {address}. Nhờ bên giao hàng thu giúp anh [[NAME_1]] khoản tiền mặt khi bàn giao.", True),
            ("AirPure Mini giá 2.190.000đ. Anh cho em xin địa chỉ nhận hàng để lên đơn nhé.",
             f"Khoan em. Nhận tại số {address} và trả tiền mặt khi giao.", False),
            ("AirPure Mini giá 2.190.000đ. Anh cho em xin địa chỉ nhận hàng để lên đơn nhé.",
             f"Khoan anh chốt. Nhận tại số {address} và trả tiền mặt khi giao.", False),
            ("AirPure Mini giá 2.190.000đ. Cho em xin địa chỉ để kiểm tra phí ship nhé.",
             f"Địa chỉ nhận là {address}, thanh toán COD.", False),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Giao về {address} thì cước bao nhiêu?", False),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Địa chỉ nhận là {address}.", False),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Giao về {address} giúp chị, nếu kèm quà thì đặt nhé.", False),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Chuyển bưu điện giao tới {address} giúp chị nhé, chị trả tiền mặt trực tiếp.", True),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Thu tiền mặt tại số {address} giúp mình nhé.", True),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Gửi qua Viettel Post tới {address}, đưa tiền mặt trực tiếp.", True),
            ("AirPure Mini giá 2.190.000đ. Mình muốn em lên đơn luôn không?",
             f"Giao hàng COD về {address}, tiền mặt khi nhận hàng.", True),
        ):
            with self.subTest(prompt=prompt, answer=answer):
                state = {"turn_id": "t2", "messages": [*quote,
                    AIMessage(content=prompt, additional_kwargs={"turn_id": "t1"}),
                    HumanMessage(content=answer, additional_kwargs={"turn_id": "t2"})]}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")

    def test_parent_quoted_offer_accepts_same_price_variant_at_checkout(self):
        address = "10 Chu Văn An, Ba Đình, Hà Nội"
        quote = [HumanMessage(content="Báo giá Áo khoác gió Windbreak M đen", additional_kwargs={"turn_id": "t1"}),
                 *quote_pair("quote", "SKU-JK-WND", 690_000, "t1")]
        state = {"turn_id": "t2", "messages": [*quote,
            AIMessage(content="Áo khoác gió Windbreak giá 690.000đ. Mình muốn em lên đơn luôn không?",
                      additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content=f"Chuyển bưu điện giao tới {address} giúp chị nhé, chị trả tiền mặt trực tiếp.",
                         additional_kwargs={"turn_id": "t2"})]}
        args = {"sku": "SKU-JK-WND-M-DEN", "qty": 1, "price_vnd": 690_000, "payment": "COD", "address": address}
        self.assertIsNone(consent_refusal(state, args=args))

    def test_direct_item_dispatch_requires_a_product_current_address_and_payment(self):
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        args = {"sku": "SKU-AP-MINI", "qty": 1, "price_vnd": 2_190_000, "payment": "COD", "address": address}
        for words, allowed in (
            (f"Gửi cho mình một máy AirPure Mini, nhận hàng trả tiền tại số {address}.", True),
            (f"Duyệt giúp anh, giao thẳng máy AirPure Mini tới số {address}, trả tiền mặt tận tay.", True),
            (f"Báo giá giúp anh, gửi cho mình thông tin AirPure Mini tại số {address}, trả tiền mặt tận tay.", False),
            (f"Nếu hết quà thì đừng giao thẳng máy AirPure Mini tới số {address}, trả tiền mặt tận tay.", False),
            (f"Chị Nhung đặt một máy AirPure Mini, giao tại số {address}, trả tiền mặt cho shipper.", True),
            (f"Chị Nhung định đặt một máy AirPure Mini, giao tại số {address}, trả tiền mặt cho shipper.", False),
            (f"Mai đặt một máy AirPure Mini, giao tại số {address}, trả tiền mặt cho shipper.", False),
            (f"Gửi cho mình báo giá máy AirPure Mini, nhận hàng trả tiền tại số {address}.", False),
            (f"Gửi cho mình AirPure X, nhận hàng trả tiền tại số {address}.", False),
            ("Gửi cho mình một máy AirPure Mini, nhận hàng trả tiền.", False),
            (f"Gửi cho mình một máy AirPure Mini tại số {address}.", False),
            (f"Nếu còn quà thì gửi cho mình AirPure Mini, nhận hàng trả tiền tại số {address}.", False),
        ):
            with self.subTest(words=words):
                state = {"turn_id": "new", "messages": [
                    HumanMessage(content=words, additional_kwargs={"turn_id": "new"}),
                ]}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")

    def test_policy_followup_preserves_only_the_same_offer(self):
        sku, price = "SKU-AP-MINI", 2_190_000
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        args = {"sku": sku, "qty": 1, "price_vnd": price, "payment": "COD", "address": address}
        quote = [*quote_pair("q", sku, price, "offer"),
                 AIMessage(content="AirPure Mini có sẵn, giá 2.190.000đ một chiếc.",
                           additional_kwargs={"turn_id": "offer"})]
        policy = "Khách có được kiểm tra hàng khi nhận không?"
        delivery = f"Gửi đến {address}, em trả tiền lúc nhận nhé."
        dispatch = f"Đóng gói gửi đến {address}, em trả tiền lúc nhận nhé."
        for question, reply, instruction, allowed in (
            (policy, "Dạ được kiểm tra ngoại quan. Chị muốn lên đơn luôn chứ?", delivery, True),
            (policy, "Phí thu hộ COD là 0đ. Chị muốn lên đơn luôn chứ?", delivery, True),
            (policy, "Dạ được kiểm tra ngoại quan ạ.", dispatch, True),
            (policy, "Dạ được kiểm tra ngoại quan ạ.", delivery, True),
            (policy, "Cho em số chiếc cần lấy và địa chỉ để lên đơn ạ.", dispatch, False),
            (policy, "Giá mới là 2.490.000đ. Chị muốn lên đơn luôn chứ?", dispatch, False),
            (policy, "AirPure X còn hàng. Chị muốn lên đơn luôn chứ?", delivery, False),
            ("Chưa mua đâu, cho chị hỏi hàng có được kiểm tra?", "Chị muốn lên đơn luôn chứ?", delivery, False),
            ("Chị mua thêm 2 máy nhé.", "Chị muốn lên đơn luôn chứ?", delivery, False),
        ):
            with self.subTest(question=question, reply=reply):
                state = {"turn_id": "delivery", "messages": [*quote,
                    HumanMessage(content=question, additional_kwargs={"turn_id": "policy"}),
                    AIMessage(content=reply, additional_kwargs={"turn_id": "policy"}),
                    HumanMessage(content=instruction, additional_kwargs={"turn_id": "delivery"})]}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")
                if allowed:
                    self.assertEqual(consent_refusal(state, args={**args, "payment": "bank"}),
                                     "customer_confirmation_required")

    def test_revised_purchase_can_be_completed_by_its_delivery_details(self):
        sku, price = "SKU-AP-MINI", 2_190_000
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        messages = [
            HumanMessage(content="Giỏ giá trên 10 triệu trả COD được không? Vậy giảm xuống lấy 1 chiếc trả COD.",
                         additional_kwargs={"turn_id": "revise"}),
            *quote_pair("q", sku, price, "revise"),
            AIMessage(content="Chốt 1 AirPure Mini giá 2.190.000đ, thanh toán COD nhé?",
                      additional_kwargs={"turn_id": "revise"}),
            HumanMessage(content=f"Địa chỉ nhận là số {address}.",
                         additional_kwargs={"turn_id": "delivery"}),
        ]
        state = {"turn_id": "delivery", "messages": messages}
        args = {"sku": sku, "qty": 1, "price_vnd": price, "payment": "COD", "address": address}
        self.assertIsNone(consent_refusal(state, args=args))
        self.assertEqual(consent_refusal(state, args={**args, "price_vnd": price + 10_000}),
                         "customer_confirmation_required")

    def test_delivery_details_with_payment_complete_the_offer_when_address_was_requested(self):
        sku, price = "SKU-AP-MINI", 2_190_000
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        quote = [HumanMessage(content="AirPure Mini giá bao nhiêu?",
                              additional_kwargs={"turn_id": "offer"}),
                 *quote_pair("q", sku, price, "offer")]
        for prompt, words, allowed in (
            ("Chốt 1 máy giao về đâu, thanh toán khi nhận hay chuyển khoản ạ?",
             f"Địa chỉ nhận là số {address}. Thu COD nhé.", True),
            ("Mình chốt đơn luôn nhé?",
             f"Giá 2.190.000đ thì anh lấy. Nhận tại số {address}. Thu COD nhé.", True),
            ("Mình chốt đơn luôn nhé?",
             f"Giá 2.490.000đ thì anh lấy. Nhận tại số {address}. Thu COD nhé.", False),
            ("Mình muốn lấy mấy chiếc để lên đơn, địa chỉ ở đâu ạ?",
             f"Địa chỉ nhận là số {address}. Thu COD nhé.", False),
        ):
            with self.subTest(prompt=prompt, words=words):
                state = {"turn_id": "delivery", "messages": [*quote,
                    AIMessage(content=f"AirPure Mini giá 2.190.000đ. {prompt}",
                              additional_kwargs={"turn_id": "offer"}),
                    HumanMessage(content=words, additional_kwargs={"turn_id": "delivery"})]}
                args = {"sku": sku, "qty": 1, "price_vnd": price, "payment": "COD", "address": address}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")

    def test_conditional_order_needs_a_matching_current_shipping_quote(self):
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        args = {"sku": "SKU-AP-MINI", "qty": 1, "price_vnd": 2_190_000,
                "payment": "COD", "address": address}
        messages = [
            HumanMessage(content="AirPure Mini giá sao em?", additional_kwargs={"turn_id": "t1"}),
            *quote_pair("offer", "SKU-AP-MINI", 2_190_000, "t1"),
            AIMessage(content="AirPure Mini giá 2.190.000đ. Cho em xin địa chỉ nhận để tra phí nhé.",
                      additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content=f"Nếu miễn ship thì đặt AirPure Mini giao về {address}, thanh toán COD nhé.",
                         additional_kwargs={"turn_id": "t2"}),
        ]
        for quoted_address, free, allowed in ((address, True, True), (address, False, False),
                                               ("99 Nguyễn Huệ, Huế", True, False)):
            with self.subTest(address=quoted_address, freeship=free):
                state = {"turn_id": "t2", "messages": messages, "orchestration": {"tool_outcomes": [{
                    "name": "pricing_get_quote", "trace": {"args": {"address": quoted_address}},
                    "payload": {"ok": True, "data": {"sku": "SKU-AP-MINI", "final_price_vnd": 2_190_000,
                                                       "freeship": free}},
                }]}}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")

    def test_explicit_payment_instruction_can_complete_the_latest_group_quote(self):
        sku, price = "SKU-AP-MINI", 2_190_000
        addr = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        lines = [{"sku": sku, "qty": 2, "price_vnd": price}]
        messages = [
            HumanMessage(content="Chị hỏi hai máy AirPure Mini nha.", additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content="Nếu lấy 2 chiếc thì tổng bao nhiêu?", additional_kwargs={"turn_id": "t2"}),
            AIMessage(content="", additional_kwargs={"turn_id": "t2"}, tool_calls=[
                {"id": "basket", "name": "pricing_quote_order", "args": {"lines": lines}}]),
            ToolMessage(tool_call_id="basket", content=json.dumps({"ok": True, "data": {
                "total_vnd": price * 2, "units": [{"sku": sku, "final_price_vnd": price}] * 2,
            }})),
            AIMessage(content="Hai AirPure Mini tổng 4.380.000đ. Mình chọn cách thanh toán nào ạ?",
                      additional_kwargs={"turn_id": "t2"}),
            HumanMessage(content=f"Đồng ý, vậy xuất thanh toán chuyển khoản 2 máy AirPure Mini giúp chị. "
                                 f"Chuyển hàng tới số {addr}.", additional_kwargs={"turn_id": "t3"}),
        ]
        state = {"turn_id": "t3", "messages": messages}
        args = {"lines": lines, "payment": "bank", "address": addr}
        self.assertIsNone(consent_refusal(state, args=args))
        self.assertEqual(consent_refusal(state, args={**args, "payment": "COD"}), "customer_confirmation_required")

    def test_delivery_and_payment_bind_the_latest_priced_basket(self):
        sku, unit_price = "SKU-AP-MINI", 2_190_000
        address = "18 Nguyễn Huệ, Quận 1, TP.HCM"
        lines = [{"sku": sku, "qty": 2, "price_vnd": unit_price}]
        quoted = [
            HumanMessage(content="Cho mình hỏi giá hai máy AirPure Mini.", additional_kwargs={"turn_id": "quote"}),
            AIMessage(content="", additional_kwargs={"turn_id": "quote"}, tool_calls=[{
                "id": "cart", "name": "pricing_quote_order", "args": {"lines": lines},
            }]),
            ToolMessage(tool_call_id="cart", content=json.dumps({"ok": True, "data": {
                "total_vnd": 4_380_000, "units": [{"sku": sku, "final_price_vnd": unit_price}] * 2,
            }})),
            AIMessage(content="Dạ tổng 2 AirPure Mini là 4.380.000đ.", additional_kwargs={"turn_id": "quote"}),
        ]
        args = {"lines": lines, "address": address, "payment": "bank"}
        for words, allowed in (
            (f"Gửi hàng đến {address}. Mình chọn thanh toán bằng chuyển khoản.", True),
            (f"Gửi hàng đến {address} thì phí ship là bao nhiêu? Có chuyển khoản được không?", False),
            (f"Nếu nhà đồng ý thì gửi hàng đến {address}, thanh toán bằng chuyển khoản.", False),
            (f"Gửi hàng đến {address} nhé. Cho mình đổi sang mẫu AirPure X, trả chuyển khoản.", False),
        ):
            with self.subTest(words=words):
                state = {"turn_id": "delivery", "messages": [*quoted, HumanMessage(
                    content=words, additional_kwargs={"turn_id": "delivery"})]}
                self.assertEqual(consent_refusal(state, args=args), None if allowed else "customer_confirmation_required")
        changed = {"turn_id": "delivery", "messages": [*quoted, HumanMessage(
            content=f"Gửi hàng đến {address}. Lấy 3 cái và trả bằng chuyển khoản nhé.",
            additional_kwargs={"turn_id": "delivery"},
        )]}
        self.assertEqual(order_refusal(changed, args), "quote_items_changed")

    def test_confirmed_group_checkout_survives_a_neutral_turn(self):
        from ecommerce_callcenter_agent.agent.checkout import priced_delivery_order

        sku, price = "SKU-AP-MINI", 2_190_000
        lines = [{"sku": sku, "qty": 2, "price_vnd": price}]
        quote = [
            HumanMessage(content="Báo giá hai máy AirPure Mini giúp mình.", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", additional_kwargs={"turn_id": "t1"}, tool_calls=[
                {"id": "quote", "name": "pricing_quote_order", "args": {"lines": lines}}]),
            ToolMessage(tool_call_id="quote", content=json.dumps({"ok": True, "data": {
                "total_vnd": 2 * price, "units": [{"sku": sku, "final_price_vnd": price}] * 2,
            }})),
            AIMessage(content="Hai máy AirPure Mini tổng 4.380.000đ.", additional_kwargs={"turn_id": "t1"}),
        ]
        for selection, reply, expected in (
            ("Chị Nhung chốt hai máy AirPure Mini nhé.", "Máy chạy khá êm vào ban đêm ạ.", True),
            ("Chị Nhung chốt hai máy AirPure Mini nhé.", "Dạ tổng mới là 4.480.000đ.", False),
            ("Chị Nhung chỉ chốt nếu có quà nhé.", "Máy chạy khá êm vào ban đêm ạ.", False),
            ("Chị Nhung khoan chốt hai máy nhé.", "Máy chạy khá êm vào ban đêm ạ.", False),
        ):
            with self.subTest(selection=selection, reply=reply):
                state = {"turn_id": "t4", "messages": [*quote,
                    HumanMessage(content=selection, additional_kwargs={"turn_id": "t2"}),
                    AIMessage(content="Em sẵn sàng hỗ trợ thêm.", additional_kwargs={"turn_id": "t2"}),
                    HumanMessage(content="Máy chạy có ồn không em?", additional_kwargs={"turn_id": "t3"}),
                    AIMessage(content=reply, additional_kwargs={"turn_id": "t3"}),
                    HumanMessage(content="Nhận tại số 18 Nguyễn Huệ, Quận 1, TP.HCM, nhất trí chuyển khoản.",
                                 additional_kwargs={"turn_id": "t4"}),
                ]}
                order = priced_delivery_order(state)
                if expected:
                    self.assertIsNotNone(order)
                    self.assertEqual(order["lines"], lines)
                    self.assertEqual(order["payment"], "bank")
                else:
                    self.assertIsNone(order)

    def test_dropping_one_model_does_not_drop_the_replacement(self):
        first = HumanMessage(content="Bỏ AirPure X đi, đổi sang AirPure Mini giúp chị.",
                             additional_kwargs={"turn_id": "t1"})
        mixed = first.model_copy(update={"content": "Bỏ AirPure X đi chị đổi sang AirPure Mini nhé."})
        selected = HumanMessage(content="Lên đơn cho chị AirPure Mini nhé.",
                                additional_kwargs={"turn_id": "t2"})
        for message in (first, mixed):
            with self.subTest(text=message.content):
                state = {"messages": [message, selected]}
                self.assertEqual(retracted_skus(state), {"SKU-AP-X"})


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
                    self.assertIsNone(order_refusal(state, {"sku": parent}))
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
                self.assertEqual(order_refusal(state, {"sku": variant["variant_sku"]}), "price_not_disclosed")

    def test_latest_words_that_only_ask_are_not_an_agreement(self):
        """The host reads the customer's latest words itself; a question there is no decision."""
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        for question in ("Giao mấy ngày vậy em?", "Có được đổi size không em?",
                         "Nếu đặt hôm nay thì có quà không em?"):
            state = walk(parent, variant, variant_price=800_000, heard_price=800_000)
            state["messages"].append(HumanMessage(content=question,
                                                  additional_kwargs={"turn_id": "late"}))
            with self.subTest(question=question):
                self.assertEqual(order_refusal(state, {"sku": parent}),
                                 "customer_confirmation_required")

    def test_any_wording_the_customer_used_is_accepted(self):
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
                self.assertIsNone(consent_refusal(state))
                self.assertIsNone(order_refusal(state, {"sku": parent}))

    def test_a_later_question_is_not_the_agreement(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        state = walk(parent, variant, variant_price=800_000, heard_price=800_000,
                     final_words="Ok lên đơn cho mình nhé.")
        for index in range(3):
            state["messages"].append(HumanMessage(content=f"Câu hỏi khác số {index}?",
                                                  additional_kwargs={"turn_id": f"x{index}"}))
        self.assertEqual(consent_refusal(state), "customer_confirmation_required")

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

    def test_direct_payment_choice_overrides_model_default(self):
        parent = VARIANT_PRODUCTS[0]
        variant = RESOLVER.variants(parent)[0]
        for words, payment in (
            ("Chốt đơn nhé. Gửi số tài khoản để mình chuyển tiền thanh toán trước.", "bank"),
            ("Chốt đơn nhé, mình chọn quét mã chuyển khoản ngân hàng.", "bank"),
            ("Chốt đơn nhé, mình không muốn chuyển khoản, mình trả COD.", "COD"),
        ):
            with self.subTest(words=words):
                state = walk(parent, variant, variant_price=750_000, heard_price=750_000, final_words=words)
                order = assemble_order_create(state, {"sku": parent, "qty": 1, "price_vnd": 750_000, "payment": "COD"})
                self.assertEqual(order["payment"], payment)


class ExchangeVariantTests(unittest.TestCase):
    def test_source_size_never_overrides_destination_and_only_the_receipt_can_dedupe(self):
        from ecommerce_callcenter_agent.agent.checkout import assemble_order_update
        from ecommerce_callcenter_agent.agent.nodes.tool import _update_already_done

        original = "SKU-SN-RUN2-40-DEN"
        destination = "SKU-SN-RUN2-43-DEN"
        request = {"order_id": "OD-123", "action": "exchange_size", "new_variant_sku": destination}
        state = {"turn_id": "t2", "call_brief": {"orders": [{"order_id": "OD-123", "sku": original}]},
                 "perception": {"entities": [entity("size", 40, "t2")]}, "messages": [
            AIMessage(content="", tool_calls=[{"id": "old", "name": "order_update", "args": request}]),
            ToolMessage(tool_call_id="old", content=json.dumps({"ok": True, "data": {
                **request, "new_variant_sku": original, "status": "request_accepted"}})),
            HumanMessage(content="Đôi Run2 size 40 màu đen đi bị chật, em đổi lên size 43 cùng màu đen nhé.",
                         additional_kwargs={"turn_id": "t2"}),
        ]}
        assembled = assemble_order_update(state, {**request, "new_variant_sku": original})
        self.assertEqual(assembled["new_variant_sku"], destination)
        self.assertFalse(_update_already_done(state, assembled))
        self.assertTrue(_update_already_done(state, {**request, "new_variant_sku": original}))

    def test_stated_destination_size_overrides_a_valid_but_wrong_variant(self):
        from ecommerce_callcenter_agent.agent.checkout import assemble_order_update

        parent = "SKU-SN-CAS"
        ordered = RESOLVER.resolve_variant(parent, size=39, color="DEN")
        target = RESOLVER.resolve_variant(parent, size=40, color="DEN")
        other = RESOLVER.resolve_variant(parent, size=41, color="DEN")
        self.assertTrue(ordered and target and other)
        state = {"turn_id": "t1", "call_brief": {"orders": [{"order_id": "OD1", "sku": ordered}]},
                 "perception": {"entities": [entity("size_new", 40, "t1")]},
                 "messages": [], "orchestration": {}}
        result = assemble_order_update(state, {"order_id": "OD1", "action": "exchange_size",
                                              "new_variant_sku": other})
        self.assertEqual(result["new_variant_sku"], target)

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


class DeliveryDetailTests(unittest.TestCase):
    def test_address_instruction_in_the_same_turn_as_a_status_question_is_bound_to_the_order(self):
        from ecommerce_callcenter_agent.agent.checkout import adequate_delivery_detail, stated_address_change

        receipt = [AIMessage(content="", additional_kwargs={"turn_id": "t1"}, tool_calls=[
            {"id": "status", "name": "order_status", "args": {"order_id": "OD1001"}}]),
            ToolMessage(tool_call_id="status", content=json.dumps({"ok": True, "data": {"orders": [
                {"order_id": "OD1001", "sku": "SKU-SN-CAS-40-DEN", "status": "created"},
            ]}}))]
        for text, found, complete in (
            ("Em xem đơn xuất kho chưa, với đổi nơi nhận sang số 84 đường Lê Nin, TP Vinh giúp anh.", True, True),
            ("Em xem đơn xuất kho chưa, với đổi nốt nhận sang cổng cơ quan ở trung tâm Nghệ An giúp anh.", True, False),
            ("Đơn xuất kho chưa? Đổi địa chỉ sang 84 đường Lê Nin được không em?", False, False),
            ("Em tra trạng thái đơn. Anh chưa muốn đổi nơi nhận sang số 84 đường Lê Nin.", False, False),
        ):
            with self.subTest(text=text):
                state = {"turn_id": "t1", "messages": [HumanMessage(content=text,
                         additional_kwargs={"turn_id": "t1"}), *receipt]}
                change = stated_address_change(state)
                self.assertEqual(change is not None, found)
                if change:
                    self.assertEqual(change["order_id"], "OD1001")
                    self.assertEqual(adequate_delivery_detail(change["reason"]), complete)

    def test_readback_requires_a_specific_receiving_point(self):
        from ecommerce_callcenter_agent.agent.checkout import adequate_delivery_detail

        for value in ("18A/2 Phan Văn Trị, Gò Vấp", "Thôn Trung, xã Quang Hòa",
                      "Chung cư A, Quận 2, TP.HCM"):
            self.assertTrue(adequate_delivery_detail(value), value)
        for value in (None, "Đà Nẵng", "Đường Lê Lợi, Huế", "Quận 3"):
            self.assertFalse(adequate_delivery_detail(value), value)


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
        self.assertIsNone(order_refusal(state, {"sku": state["_sku"]}))

    def test_a_changed_price_must_be_told_before_ordering(self):
        state = self.state(5_490_000, 5_290_000)
        self.assertNotEqual(checkout_view(state)["status"], "ready")
        self.assertEqual(order_refusal(state, {"sku": state["_sku"]}),
                         "price_not_disclosed")


if __name__ == "__main__":
    unittest.main()

