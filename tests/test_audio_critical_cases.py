"""Crafted text mutations must remain visible as semantic entity errors."""
import json
from pathlib import Path
import unittest

from ecommerce_callcenter_agent.evaluation.entity_metrics import score_entities


class CriticalCasesTests(unittest.TestCase):
    def test_every_case_has_a_strict_entity_error(self):
        path = Path(__file__).resolve().parents[1] / "dataset/generated/asr/critical_error_cases.json"
        cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
        self.assertEqual(len(cases), 10)
        reference = {"dialogues": [{"id": case["id"], "entities": case["reference_entities"]}
                                   for case in cases]}
        predictions = {case["id"]: {"entities": case["hypothesis_entities"]}
                       for case in cases}
        result = score_entities(reference, predictions)
        self.assertEqual({case["id"] for case in cases},
                         {error["id"] for error in result["errors"]})
        self.assertGreater(result["critical"]["fn"], 0)
        self.assertGreater(result["critical"]["fp"], 0)


if __name__ == "__main__":
    unittest.main()
