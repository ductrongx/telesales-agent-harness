"""The review's table, as a test: what each way of mentioning a value means.

| what the customer says                      | reading              | supersede? |
|---------------------------------------------|----------------------|------------|
| "doi sang mau trang, khong lay den nua"     | choose white, drop black | yes, to white |
| "khong lay mau den nua"                     | drop black           | no new choice |
| "cho anh xem mau trang"                     | asking to see        | no         |
| "anh chot mau xam"                          | choose grey          | yes        |
| "khong phai mau trang ma la mau xam"        | correct white to grey | yes, to grey |
| "co mau trang khong?"                       | asking about stock   | no         |

Each value is judged on the evidence slice perception attached to *it*, not on the
whole turn. That is what makes the first and fifth rows possible at all: one sentence
carries a rejection and a choice, and a turn-level scan for "khong" would mark both
spans or neither.

The question cases are the ones worth being careful about, because Vietnamese marks a
yes/no question with a trailing "khong". Read as a negation, "co mau trang khong?"
becomes a refusal the customer never made -- worse than reading it as a choice, since
the write path has a confirmation gate behind this but no gate that invents intent.
"""
import unittest

from ecommerce_callcenter_agent.memory.polarity import (
    ASSERT, INQUIRE, RETRACT, is_choice, polarity_for,
)


class ChoiceTests(unittest.TestCase):
    def test_a_plain_choice_is_asserted(self):
        self.assertEqual(polarity_for("anh lấy màu trắng"), ASSERT)

    def test_a_confirmation_is_asserted(self):
        self.assertEqual(polarity_for("anh chốt màu xám"), ASSERT)

    def test_a_switch_to_a_value_is_asserted(self):
        self.assertEqual(
            polarity_for("anh đổi sang màu trắng"), ASSERT)

    def test_a_bare_value_is_asserted(self):
        """No marker either way: assert is the conservative default."""
        self.assertEqual(polarity_for("màu trắng size 38"), ASSERT)


class RetractTests(unittest.TestCase):
    def test_the_sentence_that_caused_the_bug(self):
        """This span was read as choosing black."""
        self.assertEqual(
            polarity_for("không lấy màu đen nữa"), RETRACT)

    def test_dropping_a_value_without_naming_a_replacement(self):
        self.assertEqual(
            polarity_for("thôi không lấy trắng nữa"), RETRACT)

    def test_a_correction_marks_the_wrong_value_as_retracted(self):
        self.assertEqual(
            polarity_for("không phải màu trắng"), RETRACT)

    def test_not_wanting_a_value(self):
        self.assertEqual(
            polarity_for("anh không muốn màu đen"), RETRACT)

    def test_instead_of_marks_the_replaced_value(self):
        self.assertEqual(
            polarity_for("thay vì màu trắng"), RETRACT)


class InquireTests(unittest.TestCase):
    def test_a_yes_no_question_is_not_a_rejection(self):
        """The trailing "khong" is the question particle, not a negation."""
        self.assertEqual(
            polarity_for("có màu trắng không?"), INQUIRE)

    def test_asking_what_is_left_is_a_question(self):
        self.assertEqual(
            polarity_for("còn size 38 không em?"), INQUIRE)

    def test_asking_to_see_is_not_a_choice(self):
        self.assertEqual(
            polarity_for("cho anh xem màu trắng đi em?"), INQUIRE)

    def test_asking_a_price_is_a_question(self):
        self.assertEqual(polarity_for("giá bao nhiêu em?"), INQUIRE)


class GateTests(unittest.TestCase):
    def test_only_an_assertion_may_become_the_active_fact(self):
        self.assertTrue(is_choice(ASSERT))
        self.assertFalse(is_choice(RETRACT))
        self.assertFalse(is_choice(INQUIRE))

    def test_an_empty_slice_is_asserted_rather_than_guessed(self):
        self.assertEqual(polarity_for(""), ASSERT)
        self.assertEqual(polarity_for(None), ASSERT)


class ScopeTests(unittest.TestCase):
    """One sentence, two values, two readings -- the reason this is per-slice."""

    def test_the_rejected_and_the_chosen_colour_read_differently(self):
        chosen = "cho anh màu trắng đi em"
        rejected = "không lấy màu đen nữa"

        self.assertEqual(polarity_for(rejected), RETRACT)
        self.assertNotEqual(polarity_for(chosen), RETRACT)

    def test_a_correction_reads_the_two_halves_differently(self):
        self.assertEqual(
            polarity_for("không phải màu trắng"), RETRACT)
        self.assertEqual(polarity_for("mà là màu xám"), ASSERT)


if __name__ == "__main__":
    unittest.main()
