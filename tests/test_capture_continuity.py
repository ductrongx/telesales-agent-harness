"""A later call must be able to place a slot on a product only memory remembers.

Scenario EXT-SUPERSEDE-01 recorded one revision of ``need.color`` instead of three.
Perception heard every change of mind -- ``đen``, then ``trắng``, then ``xám``, each
stamped with the right turn -- and the two later ones were never written.

The chain had five stages and failed at the second. Colour is product-scoped, so
``_slot_ref`` needs a product to hang it on, and it takes that product from *this
session's* working slots. On a call-back the customer says "đôi sneaker hôm trước"
and never names the product again, so there was no product slot, no colour slot, and
nothing for ``confirmed_slots`` to carry. The candidate therefore stayed ``stated``,
met a stored ``confirmed`` value, and was deferred -- leaving no receipt and no audit
row, which is why the evidence looked like perception had simply missed the words.

The product is not actually unknown at that moment: identity resolved and the profile
was recalled. Read from ``retrieval_context`` rather than from ``call_brief``, because
the brief is budget-shed and dropping ``product_advised`` under a tight budget would
bring the whole failure back in a form that only shows up on long calls.

Scoping to a remembered product is a privacy decision as much as a correctness one, so
the customer check is asserted here too: the fact must belong to the caller.
"""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.memory import _confirmed_canonical_keys
from ecommerce_callcenter_agent.agent.working import observe_slots

PRODUCT = "Giày sneaker Urban Classic"
CUSTOMER = "C012"


def later_call_state(*, said, entities, profile_data, customer=CUSTOMER, slots=None):
    """A call-back turn: identity resolved, memory recalled, no product slot yet."""
    return {
        "turn_id": "call_2-t2",
        "session_id": "EXT:call_2",
        "messages": [HumanMessage(content=said,
                                  additional_kwargs={"turn_id": "call_2-t2"})],
        "perception": {"intent": "doi_mau", "entities": list(entities),
                       "uncertainties": []},
        "working_slots": dict(slots or {}),
        "confirmed_slots": {},
        "identity": {"status": "resolved", "customer_ref": customer},
        "retrieval_context": {"profile": {"data": profile_data}},
    }


def colour_entity(value="trắng", quote=None):
    """A colour entity with its own evidence slice.

    The quote matters: ``observe_slots`` judges confirmation from the entity's
    evidence, not from the whole turn, and the two differ in practice. Perception
    quoted "cho anh màu trắng đi em" for the real call-back -- the sentence around
    it said "không lấy màu đen nữa", but that is not what the slice carried.
    """
    return {"name": "color", "value": value, "source_turn_id": "call_2-t2",
            "source_text": quote or f"cho anh màu {value} đi em"}


def remembered(product=PRODUCT, customer=CUSTOMER, status="active"):
    return {"product_advised": {"value": product, "customer_ref": customer,
                                "lifecycle_status": status}}


class RememberedScopeTests(unittest.TestCase):
    def test_a_colour_said_on_a_call_back_is_placed_on_the_remembered_product(self):
        """The regression itself: before the fix this patch had no colour slot."""
        state = later_call_state(said="Anh đổi ý rồi, cho anh màu trắng đi em.",
                                 entities=[colour_entity()],
                                 profile_data=remembered())

        patch = observe_slots(state)

        self.assertIn(f"product:{PRODUCT}/color", patch["working_slots"])
        slot = patch["working_slots"][f"product:{PRODUCT}/color"]
        self.assertEqual(slot["value"], "trắng")

    def test_a_decided_colour_reaches_the_canonical_key_the_reconciler_checks(self):
        """A confirmed slot is only useful if it maps to ``need.color``.

        The two layers speak different vocabularies -- slot refs and canonical keys --
        and the supersede depends on the translation between them landing. This is the
        call-3 utterance, whose evidence slice does carry a directive.
        """
        state = later_call_state(
            said="Anh suy nghĩ lại, anh lấy màu xám em nhé.",
            entities=[colour_entity("xám",
                                    quote="thôi không lấy trắng nữa, anh lấy màu xám em nhé")],
            profile_data=remembered())

        patch = observe_slots(state)

        self.assertEqual(_confirmed_canonical_keys({**state, **patch}),
                         frozenset({"need.color"}))

    def test_a_colour_named_without_a_directive_is_stated_and_not_confirmed(self):
        """What this fix does *not* do, asserted so it is not mistaken for done.

        "cho anh màu trắng đi em" is a choice in ordinary speech, but ``_DIRECTIVE``
        does not match it, so the slot is ``stated``. The slot now exists, which is
        this commit's job; turning a stated change of mind into a write is the
        reconciler's, and it currently drops it with no record at all.
        """
        state = later_call_state(said="Anh đổi ý rồi, cho anh màu trắng đi em.",
                                 entities=[colour_entity()],
                                 profile_data=remembered())

        patch = observe_slots(state)

        self.assertEqual(
            patch["working_slots"][f"product:{PRODUCT}/color"]["status"], "stated")
        self.assertNotIn("need.color", _confirmed_canonical_keys({**state, **patch}))

    def test_a_product_named_in_this_session_still_wins_over_the_remembered_one(self):
        """Memory is the fallback, never an override: the live call is the truth."""
        here = "Giày chạy bộ Trail Pro"
        state = later_call_state(
            said="Anh lấy màu trắng nhé em.", entities=[colour_entity()],
            profile_data=remembered(),
            slots={"session:self/product": {
                "name": "product", "scope": "session:self", "value": here,
                "status": "confirmed", "evidence": [], "source_turn_id": "call_2-t1"}})

        patch = observe_slots(state)

        self.assertIn(f"product:{here}/color", patch["working_slots"])
        self.assertNotIn(f"product:{PRODUCT}/color", patch["working_slots"])


class ScopeSafetyTests(unittest.TestCase):
    """A remembered product is private data, so it carries the caller's checks."""

    def test_another_customers_product_is_never_used_as_a_scope(self):
        state = later_call_state(said="Anh lấy màu trắng nhé em.",
                                 entities=[colour_entity()],
                                 profile_data=remembered(customer="C999"))

        patch = observe_slots(state)

        self.assertNotIn(f"product:{PRODUCT}/color", patch.get("working_slots", {}))

    def test_a_withdrawn_fact_is_not_used_as_a_scope(self):
        state = later_call_state(said="Anh lấy màu trắng nhé em.",
                                 entities=[colour_entity()],
                                 profile_data=remembered(status="superseded"))

        patch = observe_slots(state)

        self.assertNotIn(f"product:{PRODUCT}/color", patch.get("working_slots", {}))

    def test_an_unresolved_caller_gets_no_remembered_scope(self):
        """Before identity is verified, nothing private may shape this turn."""
        state = later_call_state(said="Anh lấy màu trắng nhé em.",
                                 entities=[colour_entity()],
                                 profile_data=remembered())
        state["identity"] = {"status": "unresolved", "customer_ref": None}

        patch = observe_slots(state)

        self.assertNotIn(f"product:{PRODUCT}/color", patch.get("working_slots", {}))


if __name__ == "__main__":
    unittest.main()
