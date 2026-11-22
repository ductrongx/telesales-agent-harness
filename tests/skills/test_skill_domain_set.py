"""The domain skill set: every document loads and follows the house format.

These are documents only. The selector still chooses just ``order-completion``; picking a
skill by stage is a later change, so nothing here may alter what the system does today.
"""
import re
import unittest

from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.selector import SKILL_ID

NEW = ("after-sales-support", "callback-scheduling", "handoff", "needs-discovery",
       "objection-handling", "price-change", "product-advice", "returning-opening")
MAX_NEW_BODY_CHARS = 1500
#: A figure with a unit is data the tools own: a price, a percentage, a number of days.
_FIGURE = re.compile(r"\d[\d.,]*\s*(đ|vnd|%|ngày|day|days)", re.IGNORECASE)


class DomainSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skills = registry.load()

    def test_all_nine_skills_load(self):
        self.assertEqual(set(self.skills), {*NEW, "order-completion"})
        self.assertEqual(list(registry.ALLOWED), sorted(registry.ALLOWED))

    def test_each_new_skill_has_the_house_sections_in_order(self):
        for name in NEW:
            with self.subTest(skill=name):
                body = self.skills[name].body
                self.assertIn("not authorisation", body.split("## Steps")[0])
                positions = [body.index(h) for h in ("## Steps", "## Do not", "## Stop when")]
                self.assertEqual(positions, sorted(positions))

    def test_each_new_skill_is_short_enough_for_the_render_budget(self):
        for name in NEW:
            with self.subTest(skill=name):
                self.assertLessEqual(len(self.skills[name].body), MAX_NEW_BODY_CHARS)

    def test_no_skill_carries_a_price_percentage_or_day_count(self):
        for name in NEW:
            with self.subTest(skill=name):
                self.assertIsNone(_FIGURE.search(self.skills[name].body))

    def test_each_description_says_when_to_use_and_when_not(self):
        for name in NEW:
            with self.subTest(skill=name):
                description = self.skills[name].description
                self.assertIn("Use", description)
                self.assertIn("Not", description)

    def test_the_selector_still_only_names_order_completion(self):
        self.assertEqual(SKILL_ID, "order-completion")


if __name__ == "__main__":
    unittest.main()
