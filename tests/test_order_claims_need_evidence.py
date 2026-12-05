"""An order may be reported as done only when a commerce tool says it is.

The agent told a customer "Đơn hàng Giày sneaker Urban Classic size 39 màu đen, giá
890.000 đồng, thanh toán COD đã được tạo thành công cho anh." The only tool it had
called was ``pricing.quote_order``; ``order.create`` had been refused by the action
guard. No order existed, and the customer was told one did.

Two things had gone wrong, and widening a pattern would only have fixed the smaller
one.

**Distance.** The old rule wanted "đơn hàng" next to "đã được tạo", and nine words sat
between them. A looser pattern reduces misses but starts catching questions, denials
and promises, so detection here is clause-wise with the negation read before the
assertion and the question particle after it.

**Evidence.** The rule asked only whether ``order.create`` appeared among the turn's
successful tools. That is not the same as an order existing: a quote is not an order,
and a guard refusal is not an order. What counts now is a result -- an id back from
``order.create``, a ticket back from ``order.update`` -- and a pricing call never
counts, however well it went.

A created claim and a changed claim are kept apart because their evidence differs. A
successful ``order.update`` proves a change and says nothing about a creation.

What the guard must never do is make the sentence true by acting on it. ``order_create``
has no idempotency key, so a response is not a reason to retry a write; the reply is
withheld and the turn says what is still missing.
"""
import unittest

from ecommerce_callcenter_agent.guardrails.output import grounded_output

CREATED = ("Đơn hàng Giày sneaker Urban Classic size 39 màu đen, giá 890.000 đồng, "
           "thanh toán COD đã được tạo thành công cho anh.")
UPDATED = "Đơn của anh đã được cập nhật sang size 40 ạ."
REFUSAL = "chưa"


def state(*traces):
    return {"tool_calls": list(traces)}


def quote_order(ok=True):
    result = {"units": [{"sku": "SKU-SN-CAS-39-DEN", "final_price_vnd": 890000}]}
    return {"name": "pricing.quote_order", "args": {}, "result": result if ok
            else {"error": "unavailable"}}


def order_create(order_id="OD600001", error=None):
    result = {"error": error} if error else {"order_id": order_id, "status": "created",
                                            "total_vnd": 890000}
    return {"name": "order.create", "args": {"lines": []}, "result": result}


def order_update(order_id="OD682761", error=None):
    result = {"error": error} if error else {"order_id": order_id,
                                             "action": "exchange_size",
                                             "status": "pickup_scheduled"}
    return {"name": "order.update", "args": {"order_id": order_id}, "result": result}


def order_status(orders, phone="0900000000"):
    return {"name": "order.status", "args": {"customer_phone": phone},
            "result": {"orders": orders}}


class NoEvidenceTests(unittest.TestCase):
    """Every way of having no order, with the claim made anyway."""

    def test_a_successful_quote_is_not_an_order(self):
        """The exact failure: a priced basket reported as a placed order."""
        grounded = grounded_output(CREATED, state(quote_order()))

        self.assertNotEqual(grounded, CREATED)
        self.assertIn(REFUSAL, grounded)

    def test_a_guard_refused_create_is_not_an_order(self):
        """A refused call never reaches tool_calls, so the turn looks toolless."""
        grounded = grounded_output(CREATED, state(quote_order()))

        self.assertIn(REFUSAL, grounded)

    def test_a_create_that_errored_is_not_an_order(self):
        grounded = grounded_output(CREATED, state(order_create(error="out_of_stock")))

        self.assertIn(REFUSAL, grounded)

    def test_a_create_that_returned_no_id_is_not_an_order(self):
        """An unknown outcome is not a success. It must not be reported as one."""
        trace = {"name": "order.create", "args": {}, "result": {"status": "pending"}}

        self.assertIn(REFUSAL, grounded_output(CREATED, state(trace)))

    def test_no_tools_at_all_is_not_an_order(self):
        self.assertIn(REFUSAL, grounded_output(CREATED, state()))

    def test_an_update_does_not_evidence_a_creation(self):
        """Different claims take different evidence."""
        self.assertIn(REFUSAL, grounded_output(CREATED, state(order_update())))


class WithEvidenceTests(unittest.TestCase):
    def test_a_created_order_may_be_reported(self):
        self.assertEqual(grounded_output(CREATED, state(order_create())), CREATED)

    def test_an_updated_order_may_be_reported_as_updated(self):
        trace = order_update()
        trace["result"]["status"] = "completed"
        self.assertEqual(grounded_output(UPDATED, state(trace)), UPDATED)

    def test_request_receipt_does_not_confirm_the_exchange_or_carrier(self):
        trace = order_update()
        trace["result"].update(status="request_accepted", request_id="receipt")
        receipt = "Dạ em đã tạo yêu cầu đổi đơn OD682761 ạ."
        context = state(trace)
        self.assertEqual(grounded_output(receipt, context), receipt)
        self.assertIn(REFUSAL, grounded_output(UPDATED, context))
        for claim in ("Em đã đặt lịch lấy hàng.", "Shop đã hoàn tiền.", "Em đã đổi sang size 40 rồi."):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, grounded_output(claim, context))

    def test_carrier_pickup_schedule_does_not_complete_an_exchange(self):
        trace = order_update()
        trace["result"].update(action="exchange_size", status="pickup_scheduled")
        context = state(trace)
        pickup = "Shop đã đặt lịch lấy hàng."
        self.assertEqual(grounded_output(pickup, context), pickup)
        claimed = "Shop đã đổi xong sang size 40."
        self.assertNotIn(claimed, grounded_output(claimed, context))

    def test_a_creation_does_not_evidence_a_change(self):
        """Creating an order is not changing the one the customer already had."""
        self.assertIn(REFUSAL, grounded_output(UPDATED, state(order_create())))

    def test_an_update_that_errored_is_not_a_change(self):
        self.assertIn(REFUSAL,
                      grounded_output(UPDATED, state(order_update(error="unknown_action"))))

    def test_an_existing_order_found_for_this_caller_grounds_its_existence(self):
        """A customer's earlier order is real, and order.status shows it."""
        orders = [{"order_id": "OD682761", "customer_phone": "0900000000"}]

        self.assertEqual(grounded_output(CREATED, state(order_status(orders))), CREATED)

    def test_an_order_belonging_to_someone_else_grounds_nothing(self):
        """order.status ORs its selectors, so a lookup can return another customer."""
        orders = [{"order_id": "OD999999", "customer_phone": "0911111111"}]

        self.assertIn(REFUSAL, grounded_output(CREATED, state(order_status(orders))))

    def test_a_lookup_by_order_id_alone_grounds_nothing(self):
        """With no phone sent, nothing ties the order returned to this caller."""
        trace = {"name": "order.status", "args": {"order_id": "OD682761"},
                 "result": {"orders": [{"order_id": "OD682761",
                                        "customer_phone": "0911111111"}]}}

        self.assertIn(REFUSAL, grounded_output(CREATED, state(trace)))


class TrueStatementsTests(unittest.TestCase):
    """The guard must not stop the agent saying accurate and useful things."""

    def test_saying_the_order_is_not_created_passes(self):
        reply = "Đơn chưa được tạo ạ, em cần thêm địa chỉ giao hàng."

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_asking_whether_it_was_created_passes(self):
        reply = "Đơn hàng đã được tạo chưa ạ?"

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_a_confirmation_question_passes(self):
        reply = "Đơn này đã tạo đúng không ạ?"

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_promising_to_create_passes(self):
        reply = "Em sẽ tạo đơn cho anh ngay sau khi có địa chỉ."

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_a_denial_in_one_clause_is_not_rescued_by_a_later_one(self):
        reply = "Đơn chưa được tạo. Em đã kiểm tra tồn kho rồi ạ."

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_an_unrelated_reply_is_untouched(self):
        reply = "Giày sneaker Urban Classic size 40 màu đen còn 5 đôi ạ."

        self.assertEqual(
            grounded_output(reply, state({"name": "inventory.check", "args": {},
                                          "result": {"sku": "x", "in_stock": True,
                                                     "qty": 5}})),
            reply)


class NoSelfHealingTests(unittest.TestCase):
    """The guard withholds the claim. It never performs the action to justify it."""

    def test_the_refusal_does_not_call_any_tool(self):
        called = []

        class Tracking(dict):
            def get(self, key, default=None):
                called.append(key)
                return super().get(key, default)

        grounded_output(CREATED, Tracking(tool_calls=[quote_order()]))

        self.assertNotIn("order.create", called)

    def test_the_refusal_text_says_what_is_missing_rather_than_claiming_success(self):
        grounded = grounded_output(CREATED, state(quote_order()))

        self.assertIn("xác minh", grounded)
        self.assertNotIn("thành công", grounded)


if __name__ == "__main__":
    unittest.main()
