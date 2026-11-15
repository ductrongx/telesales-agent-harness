"""The cart's ``sku`` is an identifier commerce verified, not what the customer said.

Perception's ``sku`` carries whatever was spoken: "Xiaomi 4 Pro", "AirPure X", or an
ASR rendering of a product name. The cart stored that string in the field the order
guard matches against the quoted basket, so an order submitted with the resolved
``SKU-XM-4P`` was compared against a cart holding ``"Xiaomi 4 Pro"`` and refused as a
basket mismatch. Three of the seven official scenarios ended there, and
``order.create = 0`` across the whole benchmark was that comparison failing, not an
agent that never tried.

The contract is now the one the review set out:

* perception and working slots keep what the customer said,
* the cart keeps a canonical SKU an authoritative source confirmed,
* the quote snapshot keeps the lines a pricing tool answered for,

and the three are never interchangeable. A value that merely looks like a real SKU is
still a candidate until something answers for it.

What this deliberately does **not** do is make the guard easier to pass. An order whose
lines differ from the quoted basket is still refused; the fix is to the data the guard
is given, not to the check. The refusal cases below are as load-bearing as the
successes.
"""
import unittest

from ecommerce_callcenter_agent.agent.working import (
    PRODUCT_SLOT, SESSION_SCOPE, observe_slots, resolution_index, resolve_sku,
)

XIAOMI = {"sku": "SKU-XM-4P", "name": "Máy lọc không khí Xiaomi Smart 4 Pro",
          "variants": []}
AIRPURE_X = {"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X", "variants": []}
AIRPURE_Y = {"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y", "variants": []}
SNEAKER = {"sku": "SKU-SN-CAS", "name": "Giày sneaker Urban Classic",
           "variants": [{"variant_sku": "SKU-SN-CAS-38-TRANG", "size": 38,
                         "color": "trang"},
                        {"variant_sku": "SKU-SN-CAS-38-XAM", "size": 38,
                         "color": "xam"}]}
CATALOG = [XIAOMI, AIRPURE_X, AIRPURE_Y, SNEAKER]


def entity(name, value, text, turn="t1"):
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": text}


def product_slot(spoken, status="confirmed", turn="t0"):
    return {PRODUCT_SLOT: {"name": "product", "scope": SESSION_SCOPE, "value": spoken,
                           "status": status, "evidence": [], "source_turn_id": turn}}


def state(*, said="", entities=(), catalog=CATALOG, slots=None, cart=None,
          index=None, turn="t1"):
    from langchain_core.messages import HumanMessage

    listings = list(catalog)
    return {
        "turn_id": turn,
        "messages": [HumanMessage(content=said,
                                  additional_kwargs={"turn_id": turn})] if said else [],
        "perception": {"intent": "x", "entities": list(entities), "uncertainties": []},
        "working_slots": dict(slots or {}), "confirmed_slots": {},
        "cart": list(cart or []), "quote_snapshot": None,
        "resolved_skus": dict(index or {}),
        "tool_calls": [{"name": "catalog.search", "args": {},
                        "result": {"items": listings, "total": len(listings)}}]
        if listings else [],
    }


def cart_of(patch, before):
    return patch.get("cart", before.get("cart") or [])


class ResolutionTests(unittest.TestCase):
    def test_a_product_name_becomes_its_canonical_sku(self):
        before = state(said="Anh lấy Xiaomi Smart 4 Pro nhé.",
                       entities=[entity("sku", "Xiaomi Smart 4 Pro",
                                        "lấy Xiaomi Smart 4 Pro")])

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-XM-4P"])

    def test_a_variant_sku_resolves_to_itself(self):
        before = state(said="Anh lấy SKU-SN-CAS-38-XAM.",
                       entities=[entity("sku", "SKU-SN-CAS-38-XAM",
                                        "lấy SKU-SN-CAS-38-XAM")])

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-SN-CAS-38-XAM"])

    def test_two_candidate_products_resolve_to_nothing(self):
        """"Máy lọc không khí" matches three. Guessing is how a customer is sent the
        wrong machine, so an ambiguous product is a reason to ask."""
        before = state(said="Anh lấy máy lọc không khí.",
                       entities=[entity("sku", "máy lọc không khí",
                                        "lấy máy lọc không khí")])

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_an_unknown_product_resolves_to_nothing(self):
        before = state(said="Anh lấy máy ABC-999.",
                       entities=[entity("sku", "ABC-999", "lấy ABC-999")])

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_a_sku_shaped_string_is_still_only_a_candidate(self):
        """The review's rule: even a value that looks like a SKU must be checked."""
        before = state(said="Anh lấy SKU-NOT-REAL.", catalog=[],
                       entities=[entity("sku", "SKU-NOT-REAL", "lấy SKU-NOT-REAL")])

        self.assertEqual(cart_of(observe_slots(before), before), [])


class VariantTests(unittest.TestCase):
    """A product with variants is ordered by variant, so the cart holds one.

    BTC expects ``SKU-SN-CAS-40-DEN``, not the parent ``SKU-SN-CAS``. The cart held the
    parent, so the variant line the agent submitted never matched the quoted basket and
    the order was refused with ``cart_changed``.
    """

    def _slots(self, spoken, **attrs):
        slots = product_slot(spoken)
        for name, value in attrs.items():
            slots[f"product:{spoken}/{name}"] = {
                "name": name, "scope": f"product:{spoken}", "value": value,
                "status": "confirmed", "evidence": [], "source_turn_id": "t0"}
        return slots

    def test_size_and_colour_pin_the_variant(self):
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=self._slots("Giày sneaker Urban Classic",
                                         size=38, color="trắng"))

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-SN-CAS-38-TRANG"])

    def test_an_accented_colour_matches_the_unaccented_catalog_value(self):
        """The catalog stores "xam"; the customer says "xám"."""
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=self._slots("Giày sneaker Urban Classic",
                                         size=38, color="xám"))

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-SN-CAS-38-XAM"])

    def test_a_colour_alone_that_leaves_two_variants_commits_nothing(self):
        """Size 38 comes in two colours here, so colour alone is not a choice."""
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=self._slots("Giày sneaker Urban Classic", size=38))

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_no_attributes_at_all_commits_nothing(self):
        """The parent SKU must never stand in for a variant nobody chose."""
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=self._slots("Giày sneaker Urban Classic"))

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_a_product_without_variants_needs_no_narrowing(self):
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=self._slots("Máy lọc không khí Xiaomi Smart 4 Pro"))

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-XM-4P"])

    def test_a_parent_stays_distinguishable_after_its_listing_ages_out(self):
        """The bug this persistence exists for.

        With only a name-to-sku map kept, a parent whose catalog row had aged out of the
        turn looked exactly like a variant sku -- nothing left to narrow -- so the cart
        took the parent and the order was refused against the variant line submitted.
        The rows are kept too, so the parent is still recognisable as one.
        """
        from ecommerce_callcenter_agent.agent.working import product_rows

        before = state(said="Ừ em lên đơn cho chị đi.", catalog=[],
                       slots=self._slots("Giày sneaker Urban Classic"))
        before["resolved_skus"] = resolution_index([SNEAKER])
        before["known_products"] = product_rows([SNEAKER])

        # No attributes, so no variant is pinned -- and the parent must not stand in.
        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_the_variant_resolves_from_kept_rows_without_fresh_evidence(self):
        from ecommerce_callcenter_agent.agent.working import product_rows

        before = state(said="Ừ em lên đơn cho chị đi.", catalog=[],
                       slots=self._slots("Giày sneaker Urban Classic",
                                         size=38, color="xám"))
        before["resolved_skus"] = resolution_index([SNEAKER])
        before["known_products"] = product_rows([SNEAKER])

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-SN-CAS-38-XAM"])

    def test_a_variant_named_outright_is_used_as_given(self):
        before = state(said="Anh lấy SKU-SN-CAS-38-XAM.",
                       entities=[entity("sku", "SKU-SN-CAS-38-XAM",
                                        "lấy SKU-SN-CAS-38-XAM")])

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-SN-CAS-38-XAM"])


class IntentTests(unittest.TestCase):
    """Resolution is not permission. A resolved product is not a basket."""

    def test_asking_about_stock_does_not_create_a_cart_line(self):
        before = state(said="Còn Xiaomi Smart 4 Pro không em?",
                       entities=[entity("sku", "Xiaomi Smart 4 Pro",
                                        "Còn Xiaomi Smart 4 Pro không")])

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_asking_to_see_a_product_does_not_create_a_cart_line(self):
        before = state(said="Cho anh xem Xiaomi Smart 4 Pro.",
                       entities=[entity("sku", "Xiaomi Smart 4 Pro",
                                        "xem Xiaomi Smart 4 Pro")])

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_an_ordering_instruction_commits_the_product_in_scope(self):
        """"Len don cho chi di" names no product, and needs none: one is in hand."""
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=product_slot("Xiaomi Smart 4 Pro"),
                       index=resolution_index([XIAOMI]))

        cart = cart_of(observe_slots(before), before)

        self.assertEqual([line["sku"] for line in cart], ["SKU-XM-4P"])

    def test_an_ordering_instruction_with_no_product_in_scope_commits_nothing(self):
        before = state(said="Ừ em lên đơn cho chị đi.")

        self.assertEqual(cart_of(observe_slots(before), before), [])

    def test_an_ordering_instruction_cannot_commit_an_unresolved_product(self):
        before = state(said="Ừ em lên đơn cho chị đi.", catalog=[],
                       slots=product_slot("cái máy hôm trước"))

        self.assertEqual(cart_of(observe_slots(before), before), [])


class PersistenceTests(unittest.TestCase):
    """Resolution outlives the turn that earned it, because the evidence does not."""

    def test_a_remembered_mapping_resolves_without_fresh_catalog_evidence(self):
        """The two-turn sequence, which is where this actually has to hold.

        Built by running the turns rather than by handing in an index: the shorthand a
        customer uses is learned when the catalog is in hand, and the point is that it
        still resolves in a later turn once those results are gone. An index assembled
        by hand would prove only that the lookup works.
        """
        first = state(said="Anh xem Xiaomi Smart 4 Pro đi em.", turn="t1",
                      entities=[entity("sku", "Xiaomi Smart 4 Pro",
                                       "xem Xiaomi Smart 4 Pro", turn="t1")])
        learned = observe_slots(first)["resolved_skus"]

        # A later turn: no catalog result survives, and the customer names nothing.
        second = state(said="Ừ em lên đơn cho chị đi.", catalog=[], turn="t2",
                       slots=product_slot("Xiaomi Smart 4 Pro"), index=learned)

        cart = cart_of(observe_slots(second), second)

        self.assertEqual([line["sku"] for line in cart], ["SKU-XM-4P"])

    def test_this_turns_results_are_added_to_what_was_already_known(self):
        before = state(said="Anh lấy AirPure X.", catalog=[AIRPURE_X],
                       entities=[entity("sku", "AirPure X", "lấy AirPure X")],
                       index=resolution_index([XIAOMI]))

        patch = observe_slots(before)

        self.assertIn("sku-xm-4p", patch["resolved_skus"])
        self.assertIn("may loc khong khi airpure x", patch["resolved_skus"])

    def test_a_remembered_mapping_is_matched_exactly_and_not_by_suffix(self):
        """A suffix rule on remembered keys would let one call's shorthand resolve a
        different product later in the same conversation."""
        index = resolution_index([XIAOMI])

        self.assertIsNone(resolve_sku("Smart 4 Pro", [], index))
        self.assertEqual(resolve_sku("Máy lọc không khí Xiaomi Smart 4 Pro", [], index),
                         "SKU-XM-4P")


class ReplayTests(unittest.TestCase):
    """Re-deciding the same turn must not add the line twice."""

    def test_the_same_turn_applied_twice_leaves_one_line(self):
        before = state(said="Anh lấy Xiaomi Smart 4 Pro nhé.",
                       entities=[entity("sku", "Xiaomi Smart 4 Pro",
                                        "lấy Xiaomi Smart 4 Pro")])
        once = {**before, **observe_slots(before)}

        twice = {**once, **observe_slots(once)}

        self.assertEqual([line["sku"] for line in twice["cart"]], ["SKU-XM-4P"])
        self.assertEqual(twice["cart"][0]["qty"], 1)

    def test_an_ordering_instruction_repeated_leaves_one_line(self):
        before = state(said="Ừ em lên đơn cho chị đi.",
                       slots=product_slot("Máy lọc không khí Xiaomi Smart 4 Pro"))
        once = {**before, **observe_slots(before)}

        twice = {**once, **observe_slots(once)}

        self.assertEqual([line["sku"] for line in twice["cart"]], ["SKU-XM-4P"])


class GuardIsNotWeakenedTests(unittest.TestCase):
    """The data was wrong, so the data was fixed. The check still refuses."""

    def _decision(self, lines, cart, quotes, *, on="2026-10-20"):
        from ecommerce_callcenter_agent.guardrails.action import check_order_quote

        snapshot = {"quoted_on": on, "source_tool": "pricing_get_quote",
                    "cart_snapshot": cart, "quotes": quotes}
        return check_order_quote(
            {"name": "order_create", "args": {"lines": lines}},
            {"turn_id": "t1", "call_date": on, "cart": cart,
             "quote_snapshot": snapshot})

    def test_a_canonical_cart_matching_its_quote_is_allowed(self):
        decision = self._decision(
            [{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}],
            [{"sku": "SKU-XM-4P", "qty": 1}],
            [{"sku": "SKU-XM-4P", "final_price_vnd": 5490000}])

        self.assertTrue(decision.allowed)

    def test_a_different_sku_is_still_refused(self):
        decision = self._decision(
            [{"sku": "SKU-AP-Y", "qty": 1, "price_vnd": 5490000}],
            [{"sku": "SKU-XM-4P", "qty": 1}],
            [{"sku": "SKU-XM-4P", "final_price_vnd": 5490000}])

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "quote_price_mismatch")

    def test_a_different_quantity_is_still_refused(self):
        decision = self._decision(
            [{"sku": "SKU-XM-4P", "qty": 3, "price_vnd": 5490000}],
            [{"sku": "SKU-XM-4P", "qty": 1}],
            [{"sku": "SKU-XM-4P", "final_price_vnd": 5490000}])

        self.assertFalse(decision.allowed)

    def test_a_different_price_is_still_refused(self):
        decision = self._decision(
            [{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 1}],
            [{"sku": "SKU-XM-4P", "qty": 1}],
            [{"sku": "SKU-XM-4P", "final_price_vnd": 5490000}])

        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "quote_price_mismatch")

    def test_an_empty_cart_is_still_refused(self):
        decision = self._decision(
            [{"sku": "SKU-XM-4P", "qty": 1, "price_vnd": 5490000}], [],
            [{"sku": "SKU-XM-4P", "final_price_vnd": 5490000}])

        self.assertFalse(decision.allowed)


if __name__ == "__main__":
    unittest.main()
