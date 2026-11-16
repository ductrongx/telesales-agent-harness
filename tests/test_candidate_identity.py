"""One proposal, one id -- and two proposals in a turn must not share one.

``cand-{turn_id}-{canonical_key}`` assumed a turn offers at most one value per key.
"Anh doi y roi, khong lay mau den nua, cho anh mau trang di em" returns two ``color``
entities, so both ``need.color`` candidates carried the same id and both were written:

    call_2-t2  cand-call_2-t2-need.color  supersede -> rev2 trang
    call_2-t2  cand-call_2-t2-need.color  supersede -> rev3 den

The rejected colour won, on nothing but the order perception returned the entities in.
It then became the confirmed, fresh value, so the next turn's choice was refused with
``conflict_with_confirmed`` -- which is how a three-step change of mind recorded
den, trang, den, xam.

Content-addressed, not ordinal, so a retry whose entities arrive in a different order
is the same proposal rather than a new one.
"""
import unittest

from ecommerce_callcenter_agent.memory.identity import (
    ASSERT, RETRACT, candidate_identity, normalized_value,
)

TURN = dict(session_ref="EXT:call_2", turn_ref="call_2-t2", target="profile_fact",
            canonical_key="need.color")

WHITE = "trắng"
BLACK = "đen"


class SeparationTests(unittest.TestCase):
    def test_two_colours_in_one_turn_get_different_ids(self):
        """The regression: these two used to be the same string."""
        self.assertNotEqual(candidate_identity(**TURN, value=WHITE),
                            candidate_identity(**TURN, value=BLACK))

    def test_the_same_proposal_keeps_its_id(self):
        self.assertEqual(candidate_identity(**TURN, value=WHITE),
                         candidate_identity(**TURN, value=WHITE))

    def test_entity_order_does_not_change_an_id(self):
        """Ordinals would have made a reordered retry a different operation."""
        first = [candidate_identity(**TURN, value=v) for v in (WHITE, BLACK)]
        second = [candidate_identity(**TURN, value=v) for v in (BLACK, WHITE)]

        self.assertEqual(sorted(first), sorted(second))

    def test_choosing_and_rejecting_the_same_value_are_different_proposals(self):
        self.assertNotEqual(candidate_identity(**TURN, value=BLACK, polarity=ASSERT),
                            candidate_identity(**TURN, value=BLACK, polarity=RETRACT))

    def test_different_sessions_never_collide(self):
        """Two callers sharing a phone number are in different sessions."""
        other = {**TURN, "session_ref": "EXT:call_9"}

        self.assertNotEqual(candidate_identity(**TURN, value=WHITE),
                            candidate_identity(**other, value=WHITE))

    def test_different_turns_never_collide(self):
        other = {**TURN, "turn_ref": "call_2-t3"}

        self.assertNotEqual(candidate_identity(**TURN, value=WHITE),
                            candidate_identity(**other, value=WHITE))

    def test_different_keys_never_collide(self):
        other = {**TURN, "canonical_key": "trait.size"}

        self.assertNotEqual(candidate_identity(**TURN, value="38"),
                            candidate_identity(**other, value="38"))

    def test_a_subject_separates_two_products_in_one_turn(self):
        self.assertNotEqual(
            candidate_identity(**TURN, value=WHITE, subject_ref="SKU-A"),
            candidate_identity(**TURN, value=WHITE, subject_ref="SKU-B"))


class ReadabilityTests(unittest.TestCase):
    def test_the_id_still_names_its_turn_and_key(self):
        """These ids land in ledgers and audit rows that people read."""
        identity = candidate_identity(**TURN, value=WHITE)

        self.assertTrue(identity.startswith("cand-call_2-t2-need.color-"))


class NormalizationTests(unittest.TestCase):
    def test_case_and_surrounding_space_do_not_make_a_new_proposal(self):
        self.assertEqual(normalized_value("  TrẮNG "), normalized_value(WHITE))

    def test_accents_are_kept_because_they_distinguish_real_values(self):
        """The catalog stores an unaccented colour; folding would merge the two."""
        self.assertNotEqual(normalized_value("trang"), normalized_value(WHITE))

    def test_numbers_and_strings_are_not_confused(self):
        self.assertNotEqual(normalized_value(38), normalized_value("38"))

    def test_a_structured_value_is_order_insensitive(self):
        self.assertEqual(normalized_value({"a": 1, "b": 2}),
                         normalized_value({"b": 2, "a": 1}))

    def test_none_is_stable(self):
        self.assertEqual(normalized_value(None), normalized_value(None))
        self.assertNotEqual(normalized_value(None), normalized_value(""))


if __name__ == "__main__":
    unittest.main()
