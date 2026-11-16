"""Why the order guard refused, recorded without changing what it refuses.

Three of the seven official scenarios ended at this guard. The agent attempted
``order.create`` with well-formed arguments and was refused, so ``order.create = 0``
in the trace was never an absence of intent -- but the record carried only a
``reason_code``, and ``quote_price_mismatch`` covers three unrelated failures: a cart
snapshot that cannot be read, a basket that does not match the quoted one, and a real
price difference. The audit could name the category and go no further.

Two properties, and the first is the one that makes this safe to add at all.

**The decision is unchanged.** Every allow and every refusal must be exactly what it
was before, because instrumentation that alters admission is not instrumentation. The
tests below assert the decision, not the trace, for each path.

**The refusal names its predicate.** Including the reason ``quote_status`` itself gave,
so "no snapshot at all" is distinguishable from "a snapshot invalidated by a changed
cart" -- both of which arrive as ``quote_required``.

The record also has to be safe to keep. ``args`` carries a delivery address and a
resolved phone; neither explains a quote predicate, so neither is written.
"""
import json
import os
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.guardrails.action import check_order_quote

#: Synthetic, and deliberately not a number from the CRM seed. An earlier draft used a
#: real seed phone here, which the evidence-sanitation test caught: a customer
#: identifier must not appear in source, even as a value a test is asserting is absent.
ADDRESS = "12 Duong Thu Nghiem, Quan Ao, TP Gia Dinh"
PHONE = "0000000000"


def call(**args):
    return {"name": "order_create", "args": args}


def state(*, cart=None, snapshot=None, call_date="2026-10-20", turn="call_2-t3"):
    return {"turn_id": turn, "call_date": call_date, "cart": cart or [],
            "quote_snapshot": snapshot}


def snapshot(*, skus=(("SKU-XM-4P", 1, 5490000),), quoted_on="2026-10-20",
             source_tool="pricing_get_quote"):
    return {"quoted_on": quoted_on, "source_tool": source_tool,
            "cart_snapshot": [{"sku": s, "qty": q} for s, q, _ in skus],
            "quotes": [{"sku": s, "final_price_vnd": p} for s, _, p in skus]}


def cart(*skus):
    return [{"sku": s, "qty": q} for s, q in skus]


class _Trace:
    """Captures what the guard recorded, by pointing the trace at a temp file."""

    def __init__(self, path):
        self.path = path

    def rows(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]


class GuardTraceTestCase(unittest.TestCase):
    def setUp(self):
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False)
        handle.close()
        self.trace = _Trace(handle.name)
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
        patcher = patch.dict(os.environ, {"SUDO_CAPTURE_TRACE": handle.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def last(self):
        rows = [r for r in self.trace.rows() if r.get("stage") == "guard"]
        self.assertTrue(rows, "the guard recorded nothing")
        return rows[-1]


class DecisionUnchangedTests(GuardTraceTestCase):
    """The admission outcome for every path, asserted independently of the trace."""

    def test_a_matching_single_line_order_is_allowed(self):
        decision = check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}],
                 address=ADDRESS, customer_phone=PHONE),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        self.assertTrue(decision.allowed)
        self.assertIsNone(decision.code)

    def test_a_missing_snapshot_still_requires_a_quote(self):
        decision = check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}]),
            state(snapshot=None))

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "quote_required")

    def test_a_basket_that_differs_is_still_a_price_mismatch(self):
        """Ordering something other than what the matching cart holds.

        The cart and the snapshot must agree first: ``quote_status`` treats any
        divergence between them as stale and short-circuits to ``quote_required``, so
        ``basket_mismatch`` only means "the lines submitted are not the cart that was
        quoted" -- never "the snapshot drifted from the cart".
        """
        decision = check_order_quote(
            call(lines=[{"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4890000}]),
            state(cart=cart(("SKU-AP-Y", 1)),
                  snapshot=snapshot(skus=(("SKU-AP-Y", 1, 4890000),))))

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "quote_price_mismatch")

    def test_a_different_price_is_still_a_price_mismatch(self):
        decision = check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}]),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "quote_price_mismatch")

    def test_a_legacy_single_unit_order_is_still_allowed(self):
        decision = check_order_quote(
            call(sku="SKU-XM-4P", price_vnd=5490000, qty=1), state())

        self.assertTrue(decision.allowed)

    def test_a_legacy_multi_unit_order_still_needs_lines(self):
        decision = check_order_quote(
            call(sku="SKU-XM-4P", price_vnd=5490000, qty=3), state())

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "order_level_quote_requires_lines")

    def test_a_multi_unit_order_still_needs_an_order_level_quote(self):
        """Reached only when the *submitted* quantity exceeds the quoted cart's.

        A cart that already holds two units is caught earlier: ``quote_status`` returns
        stale with its own ``order_level_quote_required`` reason, which surfaces as
        ``quote_required``. The branch here fires when a single-unit quote is used to
        submit two, which is the case it is actually guarding.
        """
        decision = check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 2, "price_vnd": 5490000}]),
            state(cart=cart(("SKU-XM-4P", 1)),
                  snapshot=snapshot(skus=(("SKU-XM-4P", 1, 5490000),))),
        )

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "order_level_quote_required")

    def test_another_tool_is_untouched(self):
        self.assertTrue(check_order_quote({"name": "order_update"}, state()).allowed)

    def test_the_decision_is_the_same_with_the_trace_off(self):
        """The switch must move the record, never the admission."""
        arguments = call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}])
        live = state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot())

        with patch.dict(os.environ, {"SUDO_CAPTURE_TRACE": ""}):
            without = check_order_quote(arguments, live)
        with_trace = check_order_quote(arguments, live)

        self.assertEqual((without.allowed, without.code),
                         (with_trace.allowed, with_trace.code))


class PredicateNamingTests(GuardTraceTestCase):
    def test_quote_required_says_which_reason_invalidated_the_quote(self):
        """"No snapshot" and "cart changed" both arrive as quote_required."""
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}]),
            state(cart=cart(("SKU-XM-4P", 1)),
                  snapshot=snapshot() | {"cart_snapshot": [{"sku": "SKU-OTHER", "qty": 1}]}))

        row = self.last()
        self.assertEqual(row["reason_code"], "quote_required")
        self.assertTrue(row["failed_predicate"].startswith("quote_status:"))
        self.assertEqual(row["quote_status"], "stale")

    def test_a_basket_mismatch_is_named_and_both_sides_recorded(self):
        check_order_quote(
            call(lines=[{"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4890000}]),
            state(cart=cart(("SKU-AP-Y", 1)),
                  snapshot=snapshot(skus=(("SKU-AP-Y", 1, 4890000),))
                  | {"cart_snapshot": cart(("SKU-AP-Y", 1))}))

        row = self.last()
        self.assertEqual(row["failed_predicate"], "basket_mismatch")
        self.assertEqual(row["basket_submitted"], {"SKU-AP-X": 1})
        self.assertEqual(row["basket_quoted"], {"SKU-AP-Y": 1})

    def test_a_price_mismatch_is_named_apart_from_a_basket_mismatch(self):
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}]),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        row = self.last()
        self.assertEqual(row["failed_predicate"], "unit_price_mismatch")
        self.assertEqual(row["priced_submitted"],
                         [{"sku": "SKU-XM-4P", "price_vnd": 1, "qty": 1}])
        self.assertEqual(row["priced_quoted"],
                         [{"sku": "SKU-XM-4P", "price_vnd": 5490000, "qty": 1}])

    def test_an_allowed_order_is_recorded_too(self):
        """So a run can count attempts, not only refusals."""
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}]),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        row = self.last()
        self.assertEqual(row["decision"], "allow")
        self.assertIsNone(row["failed_predicate"])

    def test_the_turn_is_identified(self):
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}]),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        self.assertEqual(self.last()["source_turn_id"], "call_2-t3")


class PrivacyTests(GuardTraceTestCase):
    def test_the_address_and_phone_are_never_written(self):
        """The record outlives the run and neither explains a quote predicate."""
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}],
                 address=ADDRESS, customer_phone=PHONE),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        rendered = json.dumps(self.last(), ensure_ascii=False)
        self.assertNotIn(ADDRESS, rendered)
        self.assertNotIn(PHONE, rendered)
        self.assertNotIn("Nguyen Hue", rendered)

    def test_only_commerce_fields_survive_from_the_lines(self):
        check_order_quote(
            call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1,
                         "note": ADDRESS}]),
            state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        line = self.last()["submitted_lines"][0]
        self.assertEqual(set(line), {"sku", "qty", "price_vnd"})

    def test_nothing_is_recorded_when_the_trace_is_off(self):
        with patch.dict(os.environ, {"SUDO_CAPTURE_TRACE": ""}):
            check_order_quote(
                call(lines=[{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}]),
                state(cart=cart(("SKU-XM-4P", 1)), snapshot=snapshot()))

        self.assertEqual([r for r in self.trace.rows() if r.get("stage") == "guard"], [])


if __name__ == "__main__":
    unittest.main()
