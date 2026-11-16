"""A yes/no question without "?" is not a refusal.

Spoken and chat turns rarely carry a question mark. Treating "có giảm không" as "no" made
memory drop the quote read out in that turn. Sentences are generated from parts, with a
seed, so the rule is tested on wording nobody wrote by hand.
"""
import random
import unittest

from ecommerce_callcenter_agent.agent.working import is_rejection, is_yes_no_question

SUBJECTS = ["", "máy này", "mẫu đó", "đôi giày này", "cái nồi", "sp nay", "con này"]
PREDICATES = ["có giảm", "còn hàng", "có ship cod", "có màu đen", "còn size 41",
              "có quà tặng", "giao nhanh được", "dang co giam gi", "bảo hành lâu"]
PARTICLES = ["không", "ko", "k", "hông", "chưa"]
ADDRESS = ["", "em", "shop", "chị", "vậy", "nhỉ"]
REFUSALS = ["không em", "ko em", "thôi", "thôi không", "không cần", "chưa cần đâu",
            "không lấy đâu", "không phải", "thôi khỏi"]


class YesNoQuestionTests(unittest.TestCase):
    def test_generated_questions_are_questions_not_refusals(self):
        rng = random.Random(915)
        for _ in range(60):
            text = " ".join(w for w in (rng.choice(SUBJECTS), rng.choice(PREDICATES),
                                        rng.choice(PARTICLES), rng.choice(ADDRESS)) if w)
            with self.subTest(text=text):
                self.assertTrue(is_yes_no_question(text))
                self.assertFalse(is_rejection(text))

    def test_short_refusals_stay_refusals(self):
        for text in REFUSALS:
            with self.subTest(text=text):
                self.assertFalse(is_yes_no_question(text))
                self.assertTrue(is_rejection(text))


if __name__ == "__main__":
    unittest.main()
