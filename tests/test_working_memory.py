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
    PRODUCT_SLOT, SESSION_SCOPE, is_affirmation, is_rejection, observe_slots,
    working_projection,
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
                                        "pending_confirmation", "must_not_ask_open"})
        flat = repr(working)
        self.assertNotIn("product:SKU-AP-X/color", flat)
        self.assertNotIn("evidence", flat)
        self.assertNotIn("bản đen", flat)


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
