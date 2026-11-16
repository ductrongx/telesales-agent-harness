"""A value the customer refused must never become the value the customer wants.

This is the business half of the collision. Perception returned both colours from
"khong lay mau den nua, cho anh mau trang di em", capture turned both into
``need.color`` assertions, and the write layer applied them in list order -- so the
customer's rejected colour became their current choice. Giving the two candidates
distinct ids stopped one overwriting the other; it did not stop the rejected one being
proposed at all.

The expected shape, from the review:

    "Anh lay trang, khong lay den nua"
      -> profile candidate: need.color = trang
      -> rejected choice:   den, kept as episode history
      -> supersede den -> trang, and never den -> trang -> den

Two asserted values for one key is a different case and gets a different answer. The
write layer keeps them apart now, but two current values is not an answer either, so
neither is written and the agent is given a question. Dropping both silently would be
the same class of bug as the one being fixed.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.agent.memory import ambiguous_keys, candidates_for_turn
from ecommerce_callcenter_agent.memory.models import ConfirmationStatus
from ecommerce_callcenter_agent.memory.sources import TurnSource

SESSION = "EXT:call_2"
TURN = "call_2-t2"
DAY = date(2026, 10, 4)

WHITE = "trắng"
BLACK = "đen"
GREY = "xám"

CHOSE_WHITE = "cho anh màu trắng đi em"
REFUSED_BLACK = "không lấy màu đen nữa"
ASKED_WHITE = "có màu trắng không?"


def entity(name, value, text):
    return {"name": name, "value": value, "source_turn_id": TURN, "source_text": text}


def state(*entities):
    return {
        "turn_id": TURN, "session_id": SESSION, "call_date": DAY.isoformat(),
        "channel": "hotline",
        "perception": {"intent": "doi_mau", "entities": list(entities),
                       "uncertainties": []},
        "identity": {"status": "resolved", "customer_ref": "C012"},
        "working_slots": {}, "confirmed_slots": {}, "tool_calls": [],
        "orchestration": {"tool_outcomes": []},
        "retrieval_context": {"profile": {"data": {}}},
    }


def source():
    return TurnSource(business_session_ref=SESSION, source_turn_ref=TURN,
                      call_date=DAY, btc_call_ref="call_2")


def colours(candidates):
    return [c.value for c in candidates
            if c.target == "profile_fact" and c.canonical_key == "need.color"]


class RejectedValueTests(unittest.TestCase):
    def test_the_refused_colour_is_not_proposed_as_the_choice(self):
        """The regression: this used to propose both, and den was applied last."""
        candidates = candidates_for_turn(
            state(entity("color", WHITE, CHOSE_WHITE),
                  entity("color", BLACK, REFUSED_BLACK)), source())

        self.assertEqual(colours(candidates), [WHITE])

    def test_the_order_of_the_entities_does_not_matter(self):
        reversed_order = candidates_for_turn(
            state(entity("color", BLACK, REFUSED_BLACK),
                  entity("color", WHITE, CHOSE_WHITE)), source())

        self.assertEqual(colours(reversed_order), [WHITE])

    def test_the_refusal_is_kept_as_history_rather_than_discarded(self):
        """It is why the choice changed; an agent that re-offers black has forgotten."""
        candidates = candidates_for_turn(
            state(entity("color", WHITE, CHOSE_WHITE),
                  entity("color", BLACK, REFUSED_BLACK)), source())

        events = [c for c in candidates if c.target == "episode_event"
                  and (c.payload or {}).get("rejected_value") == BLACK]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].payload["canonical_key"], "need.color")

    def test_a_refusal_alone_proposes_no_new_choice(self):
        """"Khong lay mau den nua" says what they do not want, and nothing more."""
        candidates = candidates_for_turn(
            state(entity("color", BLACK, REFUSED_BLACK)), source())

        self.assertEqual(colours(candidates), [])

    def test_a_correction_keeps_only_the_corrected_value(self):
        candidates = candidates_for_turn(
            state(entity("color", WHITE, "không phải màu trắng"),
                  entity("color", GREY, "mà là màu xám")), source())

        self.assertEqual(colours(candidates), [GREY])


class QuestionTests(unittest.TestCase):
    def test_asking_about_a_colour_is_not_choosing_it(self):
        """Captured, but only as something stated -- never as a confirmation.

        Dropping it was the first attempt and it was wrong. Customers here routinely
        state a requirement as a question: "con size 39 mau den khong?", "phong 35m2 thi
        dung may nao?". That discarded 13 of 31 entities across the official scenarios,
        and carry-over fell while the agent re-asked what capture had thrown away.
        """
        candidates = candidates_for_turn(
            state(entity("color", WHITE, ASKED_WHITE)), source())

        self.assertEqual(colours(candidates), [WHITE])
        colour = [c for c in candidates if c.canonical_key == "need.color"][0]
        self.assertEqual(colour.proposed_confirmation, ConfirmationStatus.STATED)

    def test_asking_to_see_a_colour_is_captured_but_confirms_nothing(self):
        candidates = candidates_for_turn(
            state(entity("color", WHITE,
                         "cho anh xem màu trắng đi em?")), source())

        colour = [c for c in candidates if c.canonical_key == "need.color"][0]
        self.assertEqual(colour.proposed_confirmation, ConfirmationStatus.STATED)

    def test_a_question_cannot_overwrite_a_confirmed_value(self):
        """Where the review's "no supersede" actually has to hold.

        Not at capture -- at the reconciler, which refuses a stated value against a
        fresh confirmed one unless the turn explicitly retracted it. A question
        retracts nothing.
        """
        candidates = candidates_for_turn(
            state(entity("color", WHITE, ASKED_WHITE)), source())

        colour = [c for c in candidates if c.canonical_key == "need.color"][0]
        self.assertEqual((colour.payload or {}).get("retracts"), [])


class AmbiguityTests(unittest.TestCase):
    def test_two_asserted_values_write_neither(self):
        candidates = candidates_for_turn(
            state(entity("color", WHITE, "anh lấy màu trắng"),
                  entity("color", GREY, "anh lấy màu xám")), source())

        self.assertEqual(colours(candidates), [])

    def test_the_contested_key_is_reported_so_the_agent_can_ask(self):
        from ecommerce_callcenter_agent.memory.extraction import candidates_from_entities
        from ecommerce_callcenter_agent.agent.memory import _EntityView

        entities = [_EntityView(entity("color", WHITE, "anh lấy màu trắng")),
                    _EntityView(entity("color", GREY, "anh lấy màu xám"))]
        facts = candidates_from_entities(entities, source(), turn_id=TURN)

        self.assertEqual(ambiguous_keys(facts), ("need.color",))

    def test_one_choice_and_one_refusal_is_not_ambiguous(self):
        """Only competing *assertions* are a conflict; a refusal resolves it."""
        from ecommerce_callcenter_agent.memory.extraction import candidates_from_entities
        from ecommerce_callcenter_agent.agent.memory import _EntityView

        entities = [_EntityView(entity("color", WHITE, CHOSE_WHITE)),
                    _EntityView(entity("color", BLACK, REFUSED_BLACK))]
        facts = candidates_from_entities(entities, source(), turn_id=TURN)

        self.assertEqual(ambiguous_keys(facts), ())

    def test_the_same_value_said_twice_is_not_ambiguous(self):
        candidates = candidates_for_turn(
            state(entity("color", WHITE, "anh lấy màu trắng"),
                  entity("color", WHITE, "ừ màu trắng nhé")), source())

        self.assertEqual(colours(candidates), [WHITE])


class UnrelatedKeysTests(unittest.TestCase):
    def test_a_conflict_on_one_key_does_not_drop_another(self):
        candidates = candidates_for_turn(
            state(entity("color", WHITE, "anh lấy màu trắng"),
                  entity("color", GREY, "anh lấy màu xám"),
                  entity("size", "38", "size 38 nhé")), source())

        sizes = [c.value for c in candidates if c.canonical_key == "trait.size"]
        self.assertEqual(sizes, ["38"])


if __name__ == "__main__":
    unittest.main()
