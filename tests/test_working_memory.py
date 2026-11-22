"""Working memory: a mention is not a confirmation, and a scope is not a suggestion.

The acceptance condition for this layer is not that ``confirmed_slots`` has rows in it. It is
that the only rows in it are ones the customer actually confirmed, that a change of mind
leaves one value and not two, and that a choice made about one SKU is never shown as though it
applied to the next one.
"""
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.memory import _confirmed_canonical_keys
from ecommerce_callcenter_agent.agent.working import (
    PRODUCT_SLOT, SESSION_SCOPE, capture_quote, cart_from_evidence, is_affirmation,
    is_rejection, observe_slots, quote_status, working_projection,
)
from ecommerce_callcenter_agent.identity.context import invalidate_private_context


def entity(name, value, turn_id, source_text):
    return {"name": name, "value": value, "source_turn_id": turn_id,
            "source_text": source_text}


#: Catalog listings these tests resolve against. The cart's ``sku`` is an identifier
#: the order guard matches against a quote, so a spoken value only becomes a line once
#: an authoritative source has confirmed it -- a string that merely looks like a SKU is
#: still a candidate. Before that rule the cart stored whatever the customer said, and
#: every order was refused as a basket mismatch against the resolved SKU submitted.
CATALOG = [
    {"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X", "variants": []},
    {"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y", "variants": []},
    {"sku": "SKU-A", "name": "Sản phẩm A", "variants": []},
    {"sku": "SKU-B", "name": "Sản phẩm B", "variants": []},
]


def state(turn_id, *, said="", entities=(), slots=None, agent_said=None, confirmed=None,
          catalog=()):
    """A state slice carrying only what working memory reads."""
    messages = []
    if agent_said is not None:
        messages.append(AIMessage(content=agent_said,
                                  additional_kwargs={"turn_id": "t-prev"}))
    if said:
        messages.append(HumanMessage(content=said, additional_kwargs={"turn_id": turn_id}))
    listings = list(catalog)
    return {
        "turn_id": turn_id, "messages": messages,
        "perception": {"intent": "x", "entities": list(entities), "uncertainties": []},
        "working_slots": dict(slots or {}),
        "confirmed_slots": dict(confirmed or {}),
        "tool_calls": [{"name": "catalog.search", "args": {},
                        "result": {"items": list(listings), "total": len(listings)}}],
    }


def apply(before: dict, patch: dict) -> dict:
    return {**before, **patch}


class StatusTests(unittest.TestCase):
    def test_a_mention_is_stated_and_never_reaches_confirmed_slots(self):
        patch = observe_slots(state(
            "t1", said="Phòng ngủ chị khoảng 25 mét vuông.",
            entities=[entity("room_area_m2", 25, "t1", "25 mét vuông")]))
        slot = patch["working_slots"][f"{SESSION_SCOPE}/room_area_m2"]
        self.assertEqual(slot["status"], "stated")
        self.assertEqual(slot["evidence"], ["25 mét vuông"])
        self.assertNotIn("confirmed_slots", patch)

    def test_a_closed_question_then_yes_confirms_with_both_fragments_as_evidence(self):
        first = state("t1", said="Chị đang xem bản màu đen.",
                      entities=[entity("sku", "SKU-AP-X", "t1", "máy lọc SKU-AP-X"),
                                entity("color", "đen", "t1", "bản màu đen")])
        after_first = apply(first, observe_slots(first))

        second = state("t2", said="Đúng rồi em.", slots=after_first["working_slots"],
                       confirmed=after_first["confirmed_slots"],
                       agent_said="Dạ chị chọn bản màu đen đúng không ạ?")
        patch = observe_slots(second)

        ref = "product:SKU-AP-X/color"
        slot = patch["working_slots"][ref]
        self.assertEqual(slot["status"], "confirmed")
        self.assertEqual(patch["confirmed_slots"][ref]["value"], "đen")
        self.assertIn("bản màu đen", slot["evidence"])
        self.assertIn("Đúng rồi em.", slot["evidence"])

    def test_a_question_containing_the_word_dung_is_not_a_yes(self):
        """"Giá vẫn như hôm trước đúng không?" carries the affirmation word and means the
        opposite. Promoting on it would confirm a value the customer only asked about.
        """
        self.assertFalse(is_affirmation("Giá vẫn như hôm trước đúng không em?"))
        # No negation word anywhere in this one, so only the closed-question check can
        # refuse it. The agent asking "đúng chứ?" is not the customer saying yes.
        self.assertFalse(is_affirmation("Chị chốt bản đen đúng chứ?"))
        self.assertTrue(is_affirmation("Đúng rồi"))
        self.assertTrue(is_affirmation("ok em"))
        self.assertFalse(is_affirmation("Đúng rồi nhưng thôi chị đổi màu khác"))
        self.assertTrue(is_rejection("Không phải"))
        self.assertFalse(is_rejection("Giá đó không đúng à?"))

    def test_a_bare_yes_with_two_questions_open_confirms_neither(self):
        slots = {
            f"{SESSION_SCOPE}/room_area_m2": {
                "name": "room_area_m2", "scope": SESSION_SCOPE, "value": 25,
                "status": "pending", "evidence": ["25 mét vuông"], "source_turn_id": "t1"},
            f"{SESSION_SCOPE}/budget_vnd": {
                "name": "budget_vnd", "scope": SESSION_SCOPE, "value": 5000000,
                "status": "pending", "evidence": ["5 triệu"], "source_turn_id": "t1"},
        }
        patch = observe_slots(state("t2", said="Đúng rồi", slots=slots))
        self.assertNotIn("confirmed_slots", patch)
        self.assertNotIn("working_slots", patch)

    def test_no_removes_the_proposed_value_instead_of_demoting_it(self):
        """A denied value must not survive as "stated": that status keeps it out of the
        questions the agent may ask while still handing it to the model.
        """
        ref = f"{SESSION_SCOPE}/budget_vnd"
        slots = {ref: {"name": "budget_vnd", "scope": SESSION_SCOPE, "value": 5000000,
                       "status": "pending", "evidence": ["5 triệu"], "source_turn_id": "t1"}}
        patch = observe_slots(state("t2", said="Không phải em.", slots=slots))
        self.assertEqual(patch["working_slots"], {})

    def test_a_decision_verb_confirms_without_a_preceding_question(self):
        """"Thôi đổi sang trắng" is a choice, not information. The rule is in code and the
        quote that triggered it is the evidence, so the promotion can be audited.
        """
        patch = observe_slots(state(
            "t1", said="Thôi chị đổi sang màu trắng nhé.",
            entities=[entity("sku", "SKU-AP-X", "t1", "lấy máy SKU-AP-X"),
                      entity("color", "trắng", "t1", "đổi sang màu trắng")]))
        slot = patch["working_slots"]["product:SKU-AP-X/color"]
        self.assertEqual(slot["status"], "confirmed")
        self.assertEqual(slot["evidence"], ["đổi sang màu trắng"])


class ConflictTests(unittest.TestCase):
    def test_changing_a_value_leaves_one_active_value_in_that_scope(self):
        first = state("t1", said="Chị lấy bản đen.",
                      entities=[entity("sku", "SKU-AP-X", "t1", "lấy bản SKU-AP-X"),
                                entity("color", "đen", "t1", "lấy bản đen")])
        after = apply(first, observe_slots(first))
        self.assertEqual(after["confirmed_slots"]["product:SKU-AP-X/color"]["value"], "đen")

        second = state("t2", said="Thôi chị đổi sang trắng.", slots=after["working_slots"],
                       confirmed=after["confirmed_slots"],
                       entities=[entity("color", "trắng", "t2", "đổi sang trắng")])
        patch = observe_slots(second)

        colours = [slot for slot in patch["working_slots"].values()
                   if slot["name"] == "color"]
        self.assertEqual(len(colours), 1)
        self.assertEqual(colours[0]["value"], "trắng")
        self.assertEqual(patch["confirmed_slots"]["product:SKU-AP-X/color"]["value"], "trắng")

    def test_a_choice_about_the_old_sku_is_not_projected_onto_the_new_one(self):
        first = state("t1", said="Chị lấy bản đen của máy X.",
                      entities=[entity("sku", "SKU-AP-X", "t1", "lấy máy X"),
                                entity("color", "đen", "t1", "lấy bản đen")])
        after = apply(first, observe_slots(first))

        second = state("t2", said="Cho chị xem máy Y đi.", slots=after["working_slots"],
                       confirmed=after["confirmed_slots"],
                       entities=[entity("sku", "SKU-AP-Y", "t2", "xem máy Y")])
        after_second = apply(second, observe_slots(second))

        projection = working_projection(after_second)
        self.assertEqual(projection["current_product"], "SKU-AP-Y")
        self.assertNotIn("color", projection["confirmed"])
        self.assertNotIn("color", projection["must_not_ask_open"])
        # Kept in state, in case the customer goes back to the first product.
        self.assertIn("product:SKU-AP-X/color", after_second["working_slots"])

    def test_a_product_slot_with_no_product_is_not_recorded_but_is_reported(self):
        current = state("t1", said="Chị lấy size L.",
                        entities=[entity("size", "L", "t1", "lấy size L")])
        patch = observe_slots(current)
        self.assertNotIn("working_slots", patch)
        projection = working_projection(apply(current, patch))
        self.assertEqual(projection["needs_product_before_recording"], ["size"])

    def test_the_same_value_said_twice_does_not_reset_a_confirmation(self):
        ref = f"{SESSION_SCOPE}/room_area_m2"
        slots = {ref: {"name": "room_area_m2", "scope": SESSION_SCOPE, "value": 25,
                       "status": "confirmed", "evidence": ["25 mét vuông", "Đúng rồi"],
                       "source_turn_id": "t2"}}
        patch = observe_slots(state(
            "t3", said="Phòng 25 mét vuông đó em.", slots=slots,
            entities=[entity("room_area_m2", 25, "t3", "25 mét vuông")]))
        self.assertNotIn("working_slots", patch)


class ProjectionTests(unittest.TestCase):
    def _session(self):
        first = state("t1", said="Phòng 25m2, chị lấy máy X bản đen, ngân sách 5 triệu.",
                      entities=[entity("sku", "SKU-AP-X", "t1", "lấy máy X"),
                                entity("color", "đen", "t1", "lấy bản đen"),
                                entity("room_area_m2", 25, "t1", "Phòng 25m2"),
                                entity("budget_vnd", 5000000, "t1", "ngân sách 5 triệu")])
        return apply(first, observe_slots(first))

    def test_the_model_sees_names_and_values_not_scopes_evidence_or_state(self):
        projection = working_projection(self._session())
        self.assertEqual(projection["current_product"], "SKU-AP-X")
        self.assertEqual(projection["confirmed"]["color"], "đen")
        self.assertEqual(projection["stated"]["room_area_m2"], 25)
        self.assertEqual(projection["must_not_ask_open"],
                         ["budget_vnd", "color", "room_area_m2"])
        self.assertNotIn("evidence", repr(projection))
        self.assertNotIn("source_turn_id", repr(projection))
        self.assertNotIn("product", projection["confirmed"])

    def test_both_stated_and_confirmed_values_are_things_the_agent_may_not_ask_openly(self):
        """The brief's first KPI counts re-asking anything the customer already said, so a
        merely stated value belongs in this list even though it is not permission to act.
        """
        projection = working_projection(self._session())
        self.assertIn("room_area_m2", projection["stated"])
        self.assertIn("room_area_m2", projection["must_not_ask_open"])
        self.assertNotIn("room_area_m2", projection["confirmed"])

    def test_an_identifier_never_becomes_a_slot(self):
        patch = observe_slots(state(
            "t1", said="Số chị là <PHONE_1>.",
            entities=[entity("phone_ref", "<PHONE_1>", "t1", "<PHONE_1>")]))
        self.assertEqual(patch, {})

    def test_a_pending_confirmation_is_shown_as_the_question_still_open(self):
        first = state("t1", said="Chị xem máy X bản đen.",
                      entities=[entity("sku", "SKU-AP-X", "t1", "máy X"),
                                entity("color", "đen", "t1", "bản màu đen")])
        after = apply(first, observe_slots(first))
        second = state("t2", said="Khi nào giao được em?", slots=after["working_slots"],
                       confirmed=after["confirmed_slots"],
                       agent_said="Chị chọn bản màu đen đúng không ạ?")
        projection = working_projection(apply(second, observe_slots(second)))
        self.assertEqual(projection["pending_confirmation"],
                         [{"slot_ref": "product:SKU-AP-X/color", "proposed_value": "đen"}])
        self.assertNotIn("color", projection["confirmed"])


class BoundaryTests(unittest.TestCase):
    def test_a_speaker_change_leaves_no_slot_behind(self):
        session = state("t1", said="Phòng 25m2.",
                        entities=[entity("room_area_m2", 25, "t1", "Phòng 25m2")])
        after = apply(session, observe_slots(session))
        full = {**after, "identity": {"status": "resolved", "customer_ref": "C001",
                                      "identifiers": {}, "input_revision": 1,
                                      "checked_revision": 1, "matches": [], "reason": ""},
                "retrieval_context": {"policy": {"items": [], "sources": [],
                                                 "refreshed_for_turn_id": None}},
                "pending_items": []}
        update = invalidate_private_context(full, "t2")
        self.assertEqual(update["working_slots"], {})
        self.assertEqual(update["confirmed_slots"], {})
        self.assertEqual(working_projection(update)["must_not_ask_open"], [])

    def test_an_ambiguous_identity_still_shows_this_session_s_own_slots(self):
        """A deliberate policy, not an oversight.

        Ambiguous means we cannot tell which CRM record the caller is, not that someone else
        is speaking. The values in working memory came from the person on the line in this
        session, so hiding them would make the agent re-ask what it had just been told -- the
        exact failure the brief's first KPI measures. Misattribution is impossible by shape:
        a slot is keyed by scope and name and carries no customer reference, and the one case
        where a different person really is speaking is the speaker change above, which
        removes the group outright.
        """
        session = state("t1", said="Phòng 25m2.",
                        entities=[entity("room_area_m2", 25, "t1", "Phòng 25m2")])
        after = apply(session, observe_slots(session))
        after["identity"] = {"status": "ambiguous", "customer_ref": None,
                             "matches": [{"customer_ref": "C001"}, {"customer_ref": "C002"}]}
        projection = working_projection(after)
        self.assertEqual(projection["stated"], {"room_area_m2": 25})
        for slot in after["working_slots"].values():
            self.assertNotIn("customer_ref", slot)
        self.assertNotIn("C001", repr(projection))

    def test_the_memory_bridge_promotes_only_genuinely_confirmed_slots(self):
        """A stated value must not become a ``confirmed`` profile fact. This is the join
        between the two layers, and the whole reason ``confirmed_slots`` holds one status.
        """
        session = state("t1", said="Phòng 25m2, chị lấy máy X bản đen.",
                        entities=[entity("sku", "SKU-AP-X", "t1", "lấy máy X"),
                                  entity("color", "đen", "t1", "lấy bản đen"),
                                  entity("room_area_m2", 25, "t1", "Phòng 25m2")])
        after = apply(session, observe_slots(session))
        canonical = _confirmed_canonical_keys(after)
        self.assertIn("need.color", canonical)
        self.assertNotIn("trait.room_area_m2", canonical)

    def test_a_slot_written_by_another_path_is_not_deleted_by_this_one(self):
        """Working memory owns the scoped refs and nothing else. Deriving the whole group
        from it would silently drop the public slots the identity boundary keeps.
        """
        session = state("t1", said="Phòng 25m2.",
                        confirmed={"public:catalog": {"value": "SKU-AP-X",
                                                      "source_turn_id": "t0"}},
                        entities=[entity("room_area_m2", 25, "t1", "Phòng 25m2")])
        patch = observe_slots(session)
        self.assertNotIn("confirmed_slots", patch)

        decided = state("t2", said="Chị lấy máy X nhé.",
                        confirmed={"public:catalog": {"value": "SKU-AP-X",
                                                      "source_turn_id": "t0"}},
                        entities=[entity("sku", "SKU-AP-X", "t2", "lấy máy X")])
        self.assertIn("public:catalog", observe_slots(decided)["confirmed_slots"])

    def test_running_the_same_turn_twice_produces_no_second_update(self):
        session = state("t1", said="Phòng 25m2.",
                        entities=[entity("room_area_m2", 25, "t1", "Phòng 25m2")])
        after = apply(session, observe_slots(session))
        self.assertEqual(observe_slots(after), {})


def chose(sku, turn_id="t1", qty=None):
    """A turn in which the customer decides on a product, optionally with a quantity."""
    entities = [entity("sku", sku, turn_id, f"lấy {sku}")]
    if qty is not None:
        entities.append(entity("qty", qty, turn_id, f"lấy {qty} cái"))
    said = f"Chị lấy {sku}" + (f", {qty} cái nhé." if qty is not None else " nhé.")
    # Catalog evidence, because the cart's sku is a verified identifier: a value the
    # customer spoke only becomes a line once an authoritative source confirms it.
    return state(turn_id, said=said, entities=entities, catalog=CATALOG)


def quoted(sku, price, on, *, call_date=None, ok=True, cart=None, error=None, call_id="c1"):
    """A state slice as it stands between the tool node and observe."""
    # The tool node builds {"ok", "data", "error"}: ``data`` is whatever the client returned
    # and is present even on failure, so the ok flag is the only thing that separates a price
    # from a figure that came back alongside an error.
    payload = {"ok": ok, "data": {"sku": sku, "final_price_vnd": price}}
    if error:
        payload["ok"] = False
        payload["error"] = error
    return {
        "call_date": call_date or on,
        "cart": list(cart if cart is not None else [
            {"line_id": f"line-{sku}", "sku": sku, "qty": 1}]),
        "quote_snapshot": None,
        "orchestration": {"tool_outcomes": [{
            "id": call_id, "name": "pricing_get_quote", "payload": payload,
            "trace": {"name": "pricing.get_quote", "args": {"sku": sku, "on": on}}}]},
    }


class CartTests(unittest.TestCase):
    def test_a_decision_puts_one_line_in_the_cart_with_the_stated_quantity(self):
        patch = observe_slots(chose("SKU-AP-X", qty=2))
        self.assertEqual(patch["cart"], [{"line_id": "line-SKU-AP-X",
                                         "sku": "SKU-AP-X", "qty": 2}])

    def test_browsing_a_product_does_not_put_it_in_the_cart(self):
        """A mention is not a choice. Quoting a price for a product nobody committed to is
        how an agent ends up stating a figure the customer never asked about.
        """
        browsing = state("t1", said="Cho chị xem máy X.",
                         entities=[entity("sku", "SKU-AP-X", "t1", "xem máy X")])
        patch = observe_slots(browsing)
        self.assertNotIn("cart", patch)
        self.assertEqual(working_projection(apply(browsing, patch))["cart"], [])

    def test_a_bare_product_quote_is_a_decision_when_its_clause_says_so(self):
        """The rules extractor quotes only the product span, without the verb. The decision
        word is in the same clause of the message, so it counts (SUDO_PERCEIVE=parallel)."""
        chosen = state("t1", said="Chị lấy SKU-AP-X nhé.",
                       entities=[entity("sku", "SKU-AP-X", "t1", "SKU-AP-X")],
                       catalog=CATALOG)
        self.assertEqual([line["sku"] for line in observe_slots(chosen)["cart"]], ["SKU-AP-X"])

    def test_a_decision_word_in_another_clause_is_not_this_products_decision(self):
        from ecommerce_callcenter_agent.agent.working import _decision_in_clause

        message = "Cho chị xem AirPure X, rồi chị lấy SKU-B."
        self.assertFalse(_decision_in_clause(message, "AirPure X"))
        self.assertTrue(_decision_in_clause(message, "SKU-B"))
        self.assertTrue(_decision_in_clause("Chị lấy máy lọc AirPure X nhé", "AirPure X"))
        self.assertFalse(_decision_in_clause("Chị lấy cái khác", "không có trong câu"))

    def test_a_line_with_no_stated_quantity_is_one_unit(self):
        patch = observe_slots(chose("SKU-AP-X"))
        self.assertEqual(patch["cart"][0]["qty"], 1)

    def test_choosing_a_different_product_replaces_the_line(self):
        first = apply(chose("SKU-AP-X"), observe_slots(chose("SKU-AP-X")))
        second = state("t2", said="Thôi chị lấy SKU-AP-Y.",
                       slots=first["working_slots"], confirmed=first["confirmed_slots"],
                       entities=[entity("sku", "SKU-AP-Y", "t2", "lấy SKU-AP-Y")],
                       catalog=CATALOG)
        cart = observe_slots(second)["cart"]
        self.assertEqual([line["sku"] for line in cart], ["SKU-AP-Y"])


    def test_a_multi_product_cart_survives_an_acknowledgement_turn(self):
        first = state("t1", said="Chị lấy SKU-A và SKU-B.",
                      entities=[entity("sku", "SKU-A", "t1", "lấy SKU-A"),
                                entity("sku", "SKU-B", "t1", "lấy SKU-B")],
                      catalog=CATALOG)
        patch = observe_slots(first)
        followup = state("t2", said="Dạ đúng rồi.", slots=patch["working_slots"],
                         confirmed=patch["confirmed_slots"])
        followup["cart"] = patch["cart"]
        self.assertNotIn("cart", observe_slots(followup))

    def test_an_explicit_addition_extends_the_existing_cart(self):
        cart = [{"line_id": "line-SKU-A", "sku": "SKU-A", "qty": 1}]
        slots = {PRODUCT_SLOT: {"name": "product", "scope": SESSION_SCOPE,
                                "value": "SKU-A", "status": "confirmed",
                                "evidence": ["lấy SKU-A"], "source_turn_id": "t1"}}
        followup = state("t2", said="Chị lấy thêm SKU-B.", slots=slots,
                         entities=[entity("sku", "SKU-B", "t2", "lấy thêm SKU-B")],
                         catalog=CATALOG)
        followup["cart"] = cart
        patch = observe_slots(followup)
        self.assertEqual([line["sku"] for line in patch["cart"]], ["SKU-A", "SKU-B"])

    def test_a_quantity_only_update_rebinds_the_existing_product_line(self):
        slots = {PRODUCT_SLOT: {"name": "product", "scope": SESSION_SCOPE,
                                "value": "SKU-A", "status": "confirmed",
                                "evidence": ["lấy SKU-A"], "source_turn_id": "t1"},
                 "product:SKU-A/qty": {"name": "qty", "scope": "product:SKU-A",
                                        "value": 1, "status": "confirmed",
                                        "evidence": ["1 cái"], "source_turn_id": "t1"}}
        changed = state("t2", said="Đổi thành 2 cái.", slots=slots,
                        entities=[entity("qty", 2, "t2", "2 cái")])
        changed["cart"] = [{"line_id": "line-SKU-A", "sku": "SKU-A", "qty": 1}]
        self.assertEqual(observe_slots(changed)["cart"],
                         [{"line_id": "line-SKU-A", "sku": "SKU-A", "qty": 2}])

    def test_an_inquiry_without_a_cart_can_still_capture_a_single_item_price(self):
        result = quoted("SKU-AP-X", 100, "2026-10-20", cart=[])
        captured = capture_quote(result)
        self.assertEqual(captured["quote_snapshot"]["cart_snapshot"], [])
        self.assertEqual(captured["quote_snapshot"]["quotes"][0]["sku"], "SKU-AP-X")

class QuoteTests(unittest.TestCase):
    def test_a_successful_quote_records_the_price_its_source_and_the_business_date(self):
        cart = [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}]
        snapshot = capture_quote(quoted("SKU-AP-X", 4890000, "2026-10-20",
                                        cart=cart))["quote_snapshot"]
        self.assertEqual(snapshot["quotes"],
                         [{"sku": "SKU-AP-X", "final_price_vnd": 4890000}])
        self.assertEqual(snapshot["quoted_on"], "2026-10-20")
        self.assertEqual(snapshot["source_tool_call_ids"], ["c1"])
        self.assertEqual(snapshot["cart_snapshot"], cart)
        self.assertEqual(snapshot["revision"], 1)

    def test_a_timeout_produces_no_quote_at_all(self):
        """The contract says a timeout does not prove the call failed. It equally does not
        produce a price, and a snapshot built from one would be a figure with no commerce
        behind it.
        """
        timed_out = quoted("SKU-AP-X", 0, "2026-10-20",
                           error={"kind": "timeout", "code": "deadline"})
        self.assertEqual(capture_quote(timed_out), {})

    def test_an_ok_answer_carrying_no_price_produces_no_quote(self):
        unknown_sku = quoted("SKU-NOPE", 0, "2026-10-20")
        unknown_sku["orchestration"]["tool_outcomes"][0]["payload"]["data"] = {
            "error": "unknown_sku"}
        self.assertEqual(capture_quote(unknown_sku), {})

    def test_a_quote_with_no_business_date_in_its_arguments_is_not_recorded(self):
        no_date = quoted("SKU-AP-X", 4890000, "2026-10-20")
        no_date["orchestration"]["tool_outcomes"][0]["trace"]["args"] = {"sku": "SKU-AP-X"}
        self.assertEqual(capture_quote(no_date), {})

    def test_re_quoting_the_same_price_on_the_same_date_leaves_one_revision(self):
        first = quoted("SKU-AP-X", 4890000, "2026-10-20")
        after = {**first, **capture_quote(first)}
        self.assertEqual(after["quote_snapshot"]["revision"], 1)
        self.assertEqual(capture_quote(after), {})

    def test_order_quote_capture_uses_only_the_latest_matching_unit_results(self):
        cart = [{"line_id": "line-A", "sku": "SKU-A", "qty": 1},
                {"line_id": "line-B", "sku": "SKU-B", "qty": 1}]
        first = quoted("SKU-A", 1, "2026-10-20", cart=cart)
        outcome = first["orchestration"]["tool_outcomes"][0]
        outcome["name"] = "pricing_quote_order"
        outcome["payload"]["data"] = {"units": [
            {"sku": "SKU-A", "final_price_vnd": 100},
            {"sku": "SKU-B", "final_price_vnd": 200}]}
        outcome["trace"]["args"] = {"lines": [{"sku": "SKU-A"}, {"sku": "SKU-B"}],
                                    "on": "2026-10-20"}
        initial = capture_quote(first)["quote_snapshot"]
        second = {**first, "quote_snapshot": initial}
        second["orchestration"] = {"tool_outcomes": [
            {**outcome, "id": "c2", "payload": {"ok": True, "data": {"units": [
                {"sku": "SKU-A", "final_price_vnd": 90},
                {"sku": "SKU-B", "final_price_vnd": 190}]}}}]}
        refreshed = capture_quote(second)["quote_snapshot"]
        self.assertEqual(len(refreshed["quotes"]), 2)
        self.assertEqual([unit["final_price_vnd"] for unit in refreshed["quotes"]], [90, 190])
        mismatched = {**second, "cart": [cart[0]]}
        self.assertEqual(capture_quote(mismatched), {})


    def test_a_named_product_choice_resolves_only_through_catalog_results(self):
        chosen = state("t1", said="AirPure X với AirPure Pro giá bao nhiêu?",
                       entities=[
                           entity("product_name", "AirPure X", "t1", "AirPure X"),
                           entity("product_name", "AirPure Pro", "t1", "AirPure Pro"),
                       ])
        chosen.update({"cart": [{"line_id": "line-OLD", "sku": "SKU-OLD", "qty": 1}],
            "call_date": "2026-10-20",
            "orchestration": {"tool_outcomes": [
                {"name": "catalog_search", "payload": {"ok": True, "data": {
                    "items": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"},
                              {"sku": "SKU-AP-PRO", "name": "Máy lọc không khí AirPure Pro"}]}}},
                {"id": "q1", "name": "pricing_quote_order", "payload": {"ok": True,
                 "data": {"units": [
                     {"sku": "SKU-AP-X", "final_price_vnd": 100},
                     {"sku": "SKU-AP-PRO", "final_price_vnd": 200}]}},
                 "trace": {"args": {"lines": [{"sku": "SKU-AP-X", "qty": 1},
                                               {"sku": "SKU-AP-PRO", "qty": 1}],
                                    "on": "2026-10-20"}}},
            ]},
        })
        captured = capture_quote(chosen)
        self.assertEqual(captured["cart"], [
            {"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1},
            {"line_id": "line-SKU-AP-PRO", "sku": "SKU-AP-PRO", "qty": 1}])
        self.assertEqual(captured["quote_snapshot"]["cart_snapshot"], captured["cart"])
        followup = state("t2", said="Dạ lấy cả hai.",
                         slots=chosen.get("working_slots"))
        followup.update({"cart": captured["cart"],
                         "quote_snapshot": captured["quote_snapshot"],
                         "call_date": "2026-10-20"})
        self.assertNotIn("cart", observe_slots(followup))

    def test_a_named_product_without_an_exact_catalog_match_cannot_become_a_cart_line(self):
        chosen = state("t1", said="Chị lấy AirPure Pro nhé.",
                       entities=[entity("product_name", "AirPure Pro", "t1",
                                        "lấy AirPure Pro")])
        chosen["orchestration"] = {"tool_outcomes": [
            {"name": "catalog_search", "payload": {"ok": True, "data": {
                "items": [{"sku": "SKU-OTHER", "name": "AirPure X"}]}}},
            {"id": "q1", "name": "pricing_quote_order", "payload": {"ok": True,
             "data": {"units": [{"sku": "SKU-OTHER", "final_price_vnd": 100}]}},
             "trace": {"args": {"lines": [{"sku": "SKU-OTHER"}], "on": "2026-10-20"}}},
        ]}
        self.assertIsNone(capture_quote(chosen).get("quote_snapshot"))

    def test_short_name_matches_one_catalog_suffix_but_rejects_ambiguous_suffixes(self):
        def state_with(items):
            chosen = state("t1", said="Chị lấy AirPure Pro.",
                           entities=[entity("product_name", "AirPure Pro", "t1",
                                            "lấy AirPure Pro")])
            chosen["orchestration"] = {"tool_outcomes": [
                {"name": "catalog_search", "payload": {"ok": True, "data": {"items": items}}},
                {"name": "pricing_quote_order", "payload": {"ok": True, "data": {
                    "units": [{"sku": "SKU-AP-PRO", "final_price_vnd": 100}]}},
                 "trace": {"args": {"lines": [{"sku": "SKU-AP-PRO"}],
                                    "on": "2026-10-20"}}},
            ]}
            return chosen
        unique = state_with([{"sku": "SKU-AP-PRO", "name": "Máy lọc không khí AirPure Pro"}])
        self.assertEqual(capture_quote(unique)["cart"][0]["sku"], "SKU-AP-PRO")
        ambiguous = state_with([
            {"sku": "SKU-AP-PRO", "name": "Máy lọc không khí AirPure Pro"},
            {"sku": "SKU-ACCESSORY", "name": "Phụ kiện AirPure Pro"},
        ])
        ambiguous["cart"] = [{"line_id": "line-SKU-OLD", "sku": "SKU-OLD", "qty": 1}]
        ambiguous["quote_snapshot"] = {
            "cart_snapshot": [{"line_id": "line-SKU-OLD", "sku": "SKU-OLD", "qty": 1}],
            "quotes": [{"sku": "SKU-OLD", "final_price_vnd": 100}],
        }
        captured = capture_quote(ambiguous)
        self.assertIsNone(captured.get("quote_snapshot"))
        self.assertNotIn("cart", captured)

class QuoteValidityTests(unittest.TestCase):
    def _priced(self, *, qty=1, call_date="2026-10-20", on="2026-10-20"):
        cart = [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": qty}]
        base = quoted("SKU-AP-X", 4890000, on, call_date=call_date, cart=cart)
        return {**base, **capture_quote(base)}

    def test_an_unchanged_cart_on_the_same_business_date_is_a_price_the_agent_may_state(self):
        priced = self._priced()
        self.assertEqual(quote_status(priced), ("valid", None))
        quote = working_projection(priced)["quote"]
        self.assertEqual(quote["status"], "valid")
        self.assertEqual(quote["prices"], {"SKU-AP-X": 4890000})

    def test_changing_the_product_leaves_the_quote_stale_and_priceless(self):
        priced = self._priced()
        switched = {**priced, "cart": [{"line_id": "line-SKU-AP-Y",
                                        "sku": "SKU-AP-Y", "qty": 1}]}
        self.assertEqual(quote_status(switched), ("stale", "cart_changed"))
        quote = working_projection(switched)["quote"]
        self.assertEqual(quote["status"], "stale")
        self.assertEqual(quote["needs"], "pricing.get_quote")
        # The number is withheld, not relabelled: a stale quote offers nothing to state.
        self.assertNotIn("prices", quote)
        self.assertNotIn("4890000", repr(quote))

    def test_changing_the_quantity_requires_a_new_quote(self):
        priced = self._priced(qty=1)
        more = {**priced, "cart": [{"line_id": "line-SKU-AP-X",
                                    "sku": "SKU-AP-X", "qty": 3}]}
        self.assertEqual(quote_status(more), ("stale", "cart_changed"))
        self.assertNotIn("prices", working_projection(more)["quote"])

    def test_a_price_quoted_for_another_business_date_is_not_todays_price(self):
        """The second call of a scenario is days later. A promotion that was in force then
        may have ended, which is exactly the case the brief asks be handled gracefully.
        """
        later = self._priced(call_date="2026-10-24", on="2026-10-20")
        self.assertEqual(quote_status(later),
                         ("stale", "quoted_on_another_business_date"))
        self.assertNotIn("prices", working_projection(later)["quote"])

    def test_with_no_quote_at_all_the_agent_is_told_so_rather_than_nothing(self):
        self.assertEqual(working_projection({"cart": []})["quote"], {"status": "none"})

    def test_a_speaker_change_carries_neither_cart_nor_quote(self):
        priced = self._priced()
        full = {**priced, "working_slots": {}, "confirmed_slots": {},
                "identity": {"status": "resolved", "customer_ref": "C001",
                             "identifiers": {}, "input_revision": 1,
                             "checked_revision": 1, "matches": [], "reason": ""},
                "retrieval_context": {"policy": {"items": [], "sources": [],
                                                 "refreshed_for_turn_id": None}},
                "pending_items": [], "messages": []}
        update = invalidate_private_context(full, "t2")
        self.assertEqual(update["cart"], [])
        self.assertIsNone(update["quote_snapshot"])
        self.assertEqual(working_projection(update)["quote"], {"status": "none"})


class EpisodicTests(unittest.TestCase):
    """A lookup belongs in the episode as context, and its numbers belong nowhere else."""

    def _candidates(self, state_slice):
        import pathlib
        import tempfile

        from ecommerce_callcenter_agent.agent.memory import (
            MemoryServices, candidates_for_turn, turn_source,
        )
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        store = SqliteMemoryStore(pathlib.Path(tempfile.mkdtemp()) / "t.db")
        try:
            services = MemoryServices(store=store)
            return candidates_for_turn(state_slice,
                                       turn_source(state_slice, services))
        finally:
            store.close()

    def _turn(self, **extra):
        return {"session_id": "S1", "turn_id": "t1", "call_date": "2026-10-20",
                "channel": "hotline", "perception": {"entities": []},
                "orchestration": {"tool_outcomes": []}, "tool_calls": [], **extra}

    def test_a_lookup_reaches_the_episode_after_observe_has_cleared_the_outcomes(self):
        """``observe`` empties ``tool_outcomes`` before the turn ends, and remembering runs
        after the graph. Reading only that group meant no tool event was ever proposed.
        """
        candidates = self._candidates(self._turn(tool_calls=[{
            "name": "pricing.get_quote", "args": {"sku": "SKU-AP-X", "on": "2026-10-20"},
            "result": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}}]))
        self.assertEqual([c.target for c in candidates], ["episode_event"])
        self.assertEqual(candidates[0].payload["tool"], "pricing.get_quote")

    def test_the_price_itself_is_not_copied_into_memory(self):
        """The event records that a price was looked up for this sku on this date. Storing
        the figure would let a later call brief answer from memory what it must ask pricing.
        """
        candidates = self._candidates(self._turn(tool_calls=[{
            "name": "pricing.get_quote", "args": {"sku": "SKU-AP-X", "on": "2026-10-20"},
            "result": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}}]))
        self.assertNotIn("4890000", repr(candidates[0].payload))
        self.assertEqual(candidates[0].payload["checked_on"], "2026-10-20")

    def test_a_call_with_no_result_is_recorded_as_undecided_not_as_failed(self):
        from ecommerce_callcenter_agent.memory.models import ToolOutcome

        candidates = self._candidates(self._turn(tool_calls=[{
            "name": "inventory.check", "args": {"sku": "SKU-AP-X", "on": "2026-10-20"}}]))
        provenance = candidates[0].provenance
        self.assertEqual(provenance.tool_outcome, ToolOutcome.UNKNOWN)

    def test_the_same_lookup_is_not_proposed_twice_from_both_sources(self):
        args = {"sku": "SKU-AP-X", "on": "2026-10-20"}
        candidates = self._candidates(self._turn(
            orchestration={"tool_outcomes": [{
                "id": "c1", "name": "pricing_get_quote",
                "payload": {"ok": True, "data": {"sku": "SKU-AP-X",
                                                 "final_price_vnd": 4890000}},
                "trace": {"name": "pricing.get_quote", "args": args}}]},
            tool_calls=[{"name": "pricing.get_quote", "args": args,
                         "result": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}}]))
        self.assertEqual(len(candidates), 1)


class PromptTests(unittest.IsolatedAsyncioTestCase):
    """The projection has to reach the model, or none of the rest of this matters."""

    async def test_customer_values_do_not_become_confirmed_or_leak_raw_evidence(self):
        from ecommerce_callcenter_agent.agent.contracts import AgentRequest
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
        from ecommerce_callcenter_agent.rag.schemas import SearchResult

        class Client:
            def __init__(self):
                self.histories = []

            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    return _json_response({"intent": "hoi san pham", "uncertainties": [],
                        # Each quote is a verbatim slice of the message below; perception
                        # rejects an entity whose evidence is not.
                        "entities": [entity("sku", "SKU-AP-X", "turn-1", "lấy SKU-AP-X"),
                                     entity("color", "đen", "turn-1", "bản đen"),
                                     entity("room_area_m2", 25, "turn-1", "Phòng 25m2")]})
                self.histories.append(messages)
                return _json_response("Dạ em ghi nhận ạ.", raw=True)

        client = Client()
        runtime = AgentRuntime(client, policy_search=lambda *args, **kwargs: SearchResult("no_result"))
        response = await runtime.run(AgentRequest(
            session_id="w1", turn_id="turn-1",
            message="Phòng 25m2, chị lấy SKU-AP-X bản đen.",
            channel="web_chat", call_date="2026-10-20", identifiers={}))
        self.assertEqual(response.status, "completed")

        working = _app_data(client.histories[-1])["working"]
        # The customer's words are in the history: the prompt's view does not repeat them.
        self.assertNotIn("current_product", working)
        self.assertNotIn("stated", working)
        # Nothing was confirmed: the customer named values, and that is all. A projection
        # that reported these as confirmed would be the inflated carry-over this layer exists
        # to refuse.
        self.assertNotIn("confirmed", working)
        # Scope keys and evidence quotes stay in state. The model gets names and values,
        # which is what it needs in order not to re-ask, and nothing it could cite as proof
        # of a confirmation it never received.
        # "lấy máy X" is a decision and the product named is in scope -- but no commerce
        # tool has run this turn, so nothing has confirmed that "SKU-AP-X" names a real
        # catalog entry. The cart's sku is the identifier the order guard matches against
        # a quote, so an unverified candidate must not become a line: the cart stays
        # empty until a catalog, pricing or inventory result answers for it. A string
        # that merely looks like a SKU is still only what the customer said.
        self.assertEqual(working["cart"], [])
        self.assertNotIn("quote", working)
        flat = repr(working)
        self.assertNotIn("product:SKU-AP-X/color", flat)
        self.assertNotIn("evidence", flat)
        self.assertNotIn("bản đen", flat)


class QuoteGraphTests(unittest.IsolatedAsyncioTestCase):
    """The quote node sits between tool and observe; only the graph proves it is wired."""

    async def test_a_priced_turn_stores_the_snapshot_and_shows_it_as_valid(self):
        import json
        from pathlib import Path

        from litellm import ModelResponse

        from ecommerce_callcenter_agent.agent.contracts import AgentRequest
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
        from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

        root = Path(__file__).resolve().parents[1]
        crm = CommerceMCPClient.from_config(root / "configs/mcp.json")
        await crm.__aenter__()
        self.addAsyncCleanup(crm.__aexit__, None, None, None)

        steps = iter([
            {"role": "assistant", "tool_calls": [{
                "id": "call-quote-1", "type": "function",
                "function": {"name": "pricing_get_quote",
                             "arguments": json.dumps({"sku": "SKU-AP-X"})}}]},
            "Dạ giá bên em như vậy ạ.",
        ])

        class Model:
            def __init__(self):
                self.histories = []

            async def acompletion(self, **kwargs):
                if kwargs.get("response_format"):
                    return _json_response({"intent": "chot san pham", "uncertainties": [],
                        "entities": [entity("sku", "SKU-AP-X", "turn-1", "lấy SKU-AP-X")]})
                self.histories.append(kwargs["messages"])
                step = next(steps)
                # A tool-call step is the assistant message itself, not JSON content.
                message = {"role": "assistant", "content": step} \
                    if isinstance(step, str) else step
                return ModelResponse(choices=[{"message": message}])

        model = Model()
        runtime = AgentRuntime(model, crm_client=crm, turn_timeout=60)
        response = await runtime.run(AgentRequest(
            session_id="q1", turn_id="turn-1", message="Chị lấy SKU-AP-X nhé.",
            channel="web_chat", call_date="2026-10-15", identifiers={}))
        self.assertEqual(response.status, "completed")

        state = (await runtime.graph.aget_state(
            {"configurable": {"thread_id": "q1"}})).values
        snapshot = state["quote_snapshot"]
        self.assertEqual(snapshot["quoted_on"], "2026-10-15")
        self.assertEqual(snapshot["cart_snapshot"], state["cart"])
        # The runtime issues its own call ids, so the assertion is that the snapshot points at
        # lookups that actually ran (the prefetched quote among them), not at the id the
        # fixture supplied.
        ran = {m.tool_call_id for m in state["messages"] if getattr(m, "type", "") == "tool"}
        self.assertTrue(snapshot["source_tool_call_ids"])
        self.assertLessEqual(set(snapshot["source_tool_call_ids"]), ran)
        self.assertNotIn("call-quote-1", snapshot["source_tool_call_ids"])
        # Each distinct lookup is a revision: the prefetched quote, then the model's own.
        quotes = [m for m in state["messages"] if getattr(m, "type", "") == "tool"
                  and getattr(m, "name", "") == "pricing_get_quote"]
        self.assertEqual(snapshot["revision"], len(quotes))
        price = snapshot["quotes"][0]["final_price_vnd"]
        self.assertIsInstance(price, int)

        # The reply turn is the one that may state a price, and its prompt says so.
        checkout = _app_data(model.histories[-1])["checkout"]
        self.assertEqual(checkout["sku"], "SKU-AP-X")
        self.assertEqual(checkout["unit_price_vnd_today"], price)


def _app_data(messages) -> dict:
    """The application-data block the orchestrator appends, parsed back out."""
    import json

    marker = "Dữ liệu do ứng dụng cung cấp"
    for message in reversed(messages):
        if message["role"] == "system" and marker in message["content"]:
            return json.loads(message["content"].split("\n", 1)[1])
    raise AssertionError("the orchestrator sent no application-data block")


def _json_response(payload, *, raw=False):
    import json

    from litellm import ModelResponse

    content = payload if raw else json.dumps(payload, ensure_ascii=False)
    return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


if __name__ == "__main__":
    unittest.main()
