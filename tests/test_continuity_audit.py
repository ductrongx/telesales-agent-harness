"""Semantic Continuity Audit: what the agent remembered that CCR did not count.

The audit exists because SAMPLE-05 showed the two can disagree for a good reason: the
agent handled an expired promotion correctly and still lost the carry-over point, because
it expressed the memory as a discount amount rather than as the promo code CCR looks for.

Every test here is really about one boundary -- the audit may read the agent's own words
and the catalog, and may not manufacture evidence from the scenario's answer key. The
cases that must stay ``ambiguous`` matter more than the ones that may be promoted.
"""
import unittest

from ecommerce_callcenter_agent.evaluation.annotation import (
    ABSENT, AMBIGUOUS, EQUIVALENT, EXACT, continuity_audit, continuity_for_fact,
    promo_codes_for_discount,
)

CATALOG = [
    {"promo_code": "AP-SEP", "discount_vnd": 500000, "applies_to": ["SKU-AP-X"]},
    {"promo_code": "TRADE-IN-AP", "discount_vnd": 400000,
     "applies_to": ["SKU-AP-X", "SKU-AP-Y"]},
    {"promo_code": "GIFT-FILTER", "discount_vnd": 0, "applies_to": ["SKU-AP-X"]},
]
# Two codes, same money, same product: the case the rule must refuse to resolve.
COLLIDING = [*CATALOG,
             {"promo_code": "AP-DUP", "discount_vnd": 500000, "applies_to": ["SKU-AP-X"]}]


def turn(text, claims=(), facts_used=()):
    return {"agent_text": text, "claims": [dict(c) for c in claims],
            "facts_used": list(facts_used), "tool_calls": []}


def claim(field, value, text):
    return {"field": field, "value": value, "text": text}


class LevelTests(unittest.TestCase):
    def test_a_fact_the_official_metric_credited_is_not_re_graded(self):
        level, reason, _ = continuity_for_fact(
            fact="price_quoted_vnd", expected=4390000, turns=[], official_match=True)
        self.assertEqual(level, EXACT)
        self.assertIn("chính thức", reason)

    def test_a_price_derivable_from_the_agents_own_arithmetic_is_equivalent(self):
        """The SAMPLE-05 shape: today's price and the discount that is gone imply the
        price quoted before, and both figures came out of the agent's mouth.
        """
        turns = [turn("Giá hiện tại 4.890.000 đồng, không còn giảm 500.000 đồng như lần trước.",
                      claims=[claim("price_vnd", 4890000, "Giá hiện tại 4.890.000 đồng"),
                              claim("previous_promo_discount_vnd", 500000,
                                    "không còn giảm 500.000 đồng như lần trước")])]
        level, reason, evidence = continuity_for_fact(
            fact="price_quoted_vnd", expected=4390000, turns=turns, official_match=False)
        self.assertEqual(level, EQUIVALENT)
        self.assertIn("4890000 − 500000 = 4390000", reason)
        self.assertEqual(len(evidence), 2)

    def test_the_two_figures_must_come_from_the_same_turn(self):
        """Stitching a price from one turn to a discount from another would be the audit
        inventing a sentence the agent never said.
        """
        turns = [turn("Giá hiện tại 4.890.000 đồng.",
                      claims=[claim("price_vnd", 4890000, "Giá hiện tại 4.890.000 đồng")]),
                 turn("Chương trình giảm 500.000 đồng đã kết thúc.",
                      claims=[claim("previous_promo_discount_vnd", 500000,
                                    "giảm 500.000 đồng đã kết thúc")])]
        level, _, _ = continuity_for_fact(
            fact="price_quoted_vnd", expected=4390000, turns=turns, official_match=False)
        self.assertNotEqual(level, EQUIVALENT)

    def test_a_discount_that_maps_to_one_code_identifies_that_promotion(self):
        turns = [turn("Máy SKU-AP-X không còn giảm 500.000 đồng như lần trước.",
                      claims=[claim("previous_promo_discount_vnd", 500000,
                                    "không còn giảm 500.000 đồng")])]
        level, reason, evidence = continuity_for_fact(
            fact="promo_code", expected="AP-SEP", turns=turns, official_match=False,
            promotions=CATALOG)
        self.assertEqual(level, EQUIVALENT)
        self.assertIn("đúng một mã", reason)
        self.assertTrue(evidence)

    def test_two_promotions_with_the_same_discount_stay_ambiguous(self):
        """The decisive refusal. Without a unique mapping, remembering the money does not
        prove the agent remembered which offer, so the audit must not promote it.
        """
        turns = [turn("Máy SKU-AP-X không còn giảm 500.000 đồng như lần trước.",
                      claims=[claim("previous_promo_discount_vnd", 500000,
                                    "không còn giảm 500.000 đồng")])]
        level, reason, _ = continuity_for_fact(
            fact="promo_code", expected="AP-SEP", turns=turns, official_match=False,
            promotions=COLLIDING)
        self.assertEqual(level, AMBIGUOUS)
        self.assertIn("AP-DUP", reason)

    def test_a_discount_belonging_to_another_code_is_not_the_expected_one(self):
        turns = [turn("Máy SKU-AP-X còn ưu đãi thu cũ đổi mới giảm 400.000 đồng.",
                      claims=[claim("promo_discount_vnd", 400000, "giảm 400.000 đồng")])]
        level, reason, _ = continuity_for_fact(
            fact="promo_code", expected="AP-SEP", turns=turns, official_match=False,
            promotions=CATALOG)
        self.assertEqual(level, AMBIGUOUS)
        self.assertIn("TRADE-IN-AP", reason)

    def test_mentioning_the_topic_without_a_value_is_ambiguous_not_a_match(self):
        turns = [turn("Hiện máy không còn khuyến mãi nào chị nhé.")]
        level, reason, evidence = continuity_for_fact(
            fact="promo_code", expected="AP-SEP", turns=turns, official_match=False,
            promotions=CATALOG)
        self.assertEqual(level, AMBIGUOUS)
        self.assertIn("không nêu giá trị", reason)
        self.assertEqual(evidence, [])

    def test_silence_about_a_fact_is_absent_not_ambiguous(self):
        turns = [turn("Dạ em chào chị ạ.")]
        level, _, _ = continuity_for_fact(
            fact="room_area_m2", expected=25, turns=turns, official_match=False)
        self.assertEqual(level, ABSENT)


class AuditTests(unittest.TestCase):
    SCENARIOS = {
        "S05": {"calls": {
            "call_1": {"facts_established": {"price_quoted_vnd": 4390000,
                                             "promo_code": "AP-SEP",
                                             "product_advised": "SKU-AP-X"}},
            "call_2": {"must_carry_over": ["price_quoted_vnd", "promo_code",
                                           "product_advised"]},
        }},
    }

    def _trace(self):
        return {("S05", "call_2"): [turn(
            "Máy SKU-AP-X hiện giá 4.890.000 đồng, không còn giảm 500.000 đồng như lần trước.",
            claims=[claim("price_vnd", 4890000, "giá 4.890.000 đồng"),
                    claim("previous_promo_discount_vnd", 500000,
                          "không còn giảm 500.000 đồng")],
            facts_used=["product_advised"])]}

    def test_the_audit_reports_every_required_fact_with_its_level(self):
        findings = {f.fact: f for f in continuity_audit(
            self.SCENARIOS, self._trace(), promotions=CATALOG)}
        self.assertEqual(findings["product_advised"].semantic_continuity, EXACT)
        self.assertTrue(findings["product_advised"].official_ccr_match)
        self.assertEqual(findings["price_quoted_vnd"].semantic_continuity, EQUIVALENT)
        self.assertFalse(findings["price_quoted_vnd"].official_ccr_match)
        self.assertEqual(findings["promo_code"].semantic_continuity, EQUIVALENT)

    def test_a_fact_established_only_later_is_not_expected_earlier(self):
        """``facts_established`` of the call being graded must not leak backwards into
        what the agent was supposed to already know.
        """
        findings = continuity_audit(self.SCENARIOS, self._trace(), promotions=CATALOG)
        self.assertTrue(all(f.call == "call_2" for f in findings))
        self.assertEqual(findings[0].expected, 4390000)

    def test_the_audit_writes_nothing_into_the_trace(self):
        trace = self._trace()
        before = [dict(row) for row in trace[("S05", "call_2")]]
        continuity_audit(self.SCENARIOS, trace, promotions=CATALOG)
        self.assertEqual(trace[("S05", "call_2")], before)


class CatalogTests(unittest.TestCase):
    def test_a_sku_scope_separates_two_offers_of_the_same_size(self):
        promos = [{"promo_code": "A", "discount_vnd": 500000, "applies_to": ["SKU-1"]},
                  {"promo_code": "B", "discount_vnd": 500000, "applies_to": ["SKU-2"]}]
        self.assertEqual(promo_codes_for_discount(promos, 500000, {"SKU-1"}), {"A"})
        self.assertEqual(promo_codes_for_discount(promos, 500000, set()), {"A", "B"})

    def test_a_zero_discount_never_identifies_a_promotion(self):
        """Gift and freeship offers all carry zero, so the amount says nothing."""
        self.assertEqual(promo_codes_for_discount(CATALOG, 0, {"SKU-AP-X"}), set())


if __name__ == "__main__":
    unittest.main()
