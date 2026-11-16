import unittest

from ecommerce_callcenter_agent.agent.contracts import Entity
from ecommerce_callcenter_agent.perception.extract import _response_format


class PerceptionWireSchemaTests(unittest.TestCase):
    def test_every_strict_entity_branch_requires_polarity_without_breaking_old_payloads(self):
        schema = _response_format(["turn-1"])["json_schema"]["schema"]
        for branch in schema["$defs"]["Entity"]["anyOf"]:
            with self.subTest(names=branch["properties"]["name"]):
                self.assertEqual(set(branch["required"]), set(branch["properties"]))
                self.assertIn("polarity", branch["required"])
        legacy = Entity(name="qty", value=1, source_turn_id="turn-1", source_text="1 chiếc")
        self.assertEqual(legacy.polarity, "assert")


if __name__ == "__main__":
    unittest.main()
