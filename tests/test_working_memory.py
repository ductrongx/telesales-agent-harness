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
    PRODUCT_SLOT, SESSION_SCOPE, capture_quote, is_affirmation, is_rejection, observe_slots,
    quote_status, working_projection,
)
from ecommerce_callcenter_agent.identity.context import invalidate_private_context


def entity(name, value, turn_id, source_text):
    return {"name": name, "value": value, "source_turn_id": turn_id,
            "source_text": source_text}


def state(turn_id, *, said="", entities=(), slots=None, agent_said=None, confirmed=None):
    """A state slice carrying only what working memory reads."""
    messages = []
    if agent_said is not None:
        messages.append(AIMessage(content=agent_said,
                                  additional_kwargs={"turn_id": "t-prev"}))
    if said:
        messages.append(HumanMessage(content=said, additional_kwargs={"turn_id": turn_id}))
    return {
        "turn_id": turn_id, "messages": messages,
        "perception": {"intent": "x", "entities": list(entities), "uncertainties": []},
        "working_slots": dict(slots or {}),
        "confirmed_slots": dict(confirmed or {}),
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
    return state(turn_id, said=said, entities=entities)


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
        "call_date": call_date or on, "cart": list(cart or []), "quote_snapshot": None,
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

    def test_a_line_with_no_stated_quantity_is_one_unit(self):
        patch = observe_slots(chose("SKU-AP-X"))
        self.assertEqual(patch["cart"][0]["qty"], 1)

    def test_choosing_a_different_product_replaces_the_line(self):
        first = apply(chose("SKU-AP-X"), observe_slots(chose("SKU-AP-X")))
        second = state("t2", said="Thôi chị lấy SKU-AP-Y.",
                       slots=first["working_slots"], confirmed=first["confirmed_slots"],
                       entities=[entity("sku", "SKU-AP-Y", "t2", "lấy SKU-AP-Y")])
        cart = observe_slots(second)["cart"]
        self.assertEqual([line["sku"] for line in cart], ["SKU-AP-Y"])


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

    async def test_the_prompt_carries_the_projection_and_not_the_state_group(self):
        from ecommerce_callcenter_agent.agent.contracts import AgentRequest
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime

        class Client:
            def __init__(self):
                self.histories = []

            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    return _json_response({"intent": "hoi san pham", "uncertainties": [],
                        # Each quote is a verbatim slice of the message below; perception
                        # rejects an entity whose evidence is not.
                        "entities": [entity("sku", "SKU-AP-X", "turn-1", "lấy máy X"),
                                     entity("color", "đen", "turn-1", "bản đen"),
                                     entity("room_area_m2", 25, "turn-1", "Phòng 25m2")]})
                self.histories.append(messages)
                return _json_response("Dạ em ghi nhận ạ.", raw=True)

        client = Client()
        runtime = AgentRuntime(client)
        response = await runtime.run(AgentRequest(
            session_id="w1", turn_id="turn-1",
            message="Phòng 25m2, chị lấy máy X bản đen.",
            channel="web_chat", call_date="2026-10-20", identifiers={}))
        self.assertEqual(response.status, "completed")

        working = _app_data(client.histories[-1])["working"]
        self.assertEqual(working["current_product"], "SKU-AP-X")
        self.assertEqual(working["stated"], {"color": "đen", "room_area_m2": 25})
        self.assertEqual(working["must_not_ask_open"], ["color", "room_area_m2"])
        # Nothing was confirmed: the customer named values, and that is all. A projection
        # that reported these as confirmed would be the inflated carry-over this layer exists
        # to refuse.
        self.assertEqual(working["confirmed"], {})
        # Scope keys and evidence quotes stay in state. The model gets names and values,
        # which is what it needs in order not to re-ask, and nothing it could cite as proof
        # of a confirmation it never received.
        self.assertEqual(set(working), {"current_product", "confirmed", "stated",
                                        "pending_confirmation", "must_not_ask_open",
                                        "cart", "quote"})
        # "lấy máy X" is a decision, so the product is in the cart -- but no tool has priced
        # it, so there is no figure the agent may state.
        self.assertEqual(working["cart"], [{"sku": "SKU-AP-X", "qty": 1}])
        self.assertEqual(working["quote"], {"status": "none"})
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
        # The runtime issues its own call id, so the assertion is that the snapshot points at
        # the lookup that actually ran rather than at the id the fixture supplied.
        self.assertEqual(snapshot["source_tool_call_ids"],
                         [m.tool_call_id for m in state["messages"]
                          if getattr(m, "type", "") == "tool"])
        self.assertEqual(snapshot["revision"], 1)
        price = snapshot["quotes"][0]["final_price_vnd"]
        self.assertIsInstance(price, int)

        # The reply turn is the one that may state a price, and its prompt says so.
        quote = _app_data(model.histories[-1])["working"]["quote"]
        self.assertEqual(quote["status"], "valid")
        self.assertEqual(quote["prices"], {"SKU-AP-X": price})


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
