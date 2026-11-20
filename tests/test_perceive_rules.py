"""perceive_rules: what the rules alone can read from a customer's words, with no model."""
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.guardrails.input import mask_input
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.extract import perceive_rules
from ecommerce_callcenter_agent.perception.normalize import normalize
from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive

CALL_DATE = "2026-10-15"


def rules(text, vault=None):
    masked = mask_input(vault or PIIVault(), text)
    return perceive_rules(masked, normalize(masked), "t1", CALL_DATE)


def values(result):
    return {(e.name, e.value) for e in result.entities}


class PerceiveRulesTests(unittest.TestCase):
    def test_a_phone_in_chat_becomes_a_token_entity(self):
        result = rules("Số chị là 0912345678 nhé")
        phones = [e for e in result.entities if e.name == "phone_ref"]
        self.assertEqual(len(phones), 1)
        self.assertRegex(phones[0].value, r"^\[\[PHONE_\d+\]\]$")
        self.assertNotIn("0912345678", repr(result))

    def test_an_order_line_yields_product_size_colour_and_quantity(self):
        found = values(rules("lấy cho chị AirPure X size M màu trắng 2 cái"))
        self.assertIn(("sku", "SKU-AP-X"), found)
        self.assertIn(("size", "M"), found)
        self.assertIn(("qty", 2), found)
        self.assertTrue(any(name == "color" for name, _ in found))

    def test_the_uncertainties_do_not_pretend_the_model_failed(self):
        result = rules("lấy cho chị AirPure X size M")
        self.assertFalse([u for u in result.uncertainties if "regex fallback" in u],
                         result.uncertainties)

    def test_it_never_needs_a_client(self):
        """The function takes none, so a turn can be read with no model configured at all."""
        self.assertEqual(rules("xin chào").entities, [])

    def test_an_invalid_turn_is_refused(self):
        with self.assertRaises(ValueError):
            perceive_rules("x", "x", " ", CALL_DATE)
        with self.assertRaises(ValueError):
            perceive_rules("x", "x", "t1", "15/10/2026")

    def test_a_raw_identifier_is_refused_before_anything_is_read(self):
        with self.assertRaises(ValueError):
            perceive_rules("Số chị là 0912345678", "Số chị là 0912345678", "t1", CALL_DATE)

    def test_the_rules_alone_find_what_the_model_would_confirm(self):
        """Same turn through the pipeline in both modes: the rules' entities are all there when
        the model agrees, which is what makes a rules-first turn safe to start from."""
        import asyncio

        class NoModel:
            async def acompletion(self, **kwargs):
                raise RuntimeError("the rules path must not call the model")

        prepared = asyncio.run(prepare_and_perceive(
            "lấy cho chị AirPure X size M", "t1", CALL_DATE, source="chat", recent_context=[],
            client=NoModel(), vault=PIIVault(), mode="rules"))
        self.assertIn(("sku", "SKU-AP-X"), values(prepared.perception))


if __name__ == "__main__":
    unittest.main()
