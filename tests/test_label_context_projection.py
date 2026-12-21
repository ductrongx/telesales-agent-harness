"""Prompt compression must preserve canonical evidence and variant alternatives."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset/generation"))
from label_test.context import build_context, prompt_context, resolve_oracle_requests
from label_test.contracts import load_contracts
from label_test.models import OracleRequest
from seed_data import SeedData
from tests.test_label_test import row_for


class LabelContextProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed = SeedData.load()
        cls.contracts = load_contracts()

    def context(self):
        row = row_for(self.seed, "C001", "J001")
        return build_context({"customer_id": "C001", "journey_id": "J001", "level": "M1"}, [row], self.seed, self.contracts)

    def test_projection_preserves_resolvable_evidence_and_canonical_payload(self):
        ctx = self.context()
        before = deepcopy(ctx["payload"])
        projected = prompt_context(ctx["payload"])
        self.assertEqual(ctx["payload"], before)
        self.assertLess(len(json.dumps(projected)), len(json.dumps(before)))
        for session in projected["source_sessions"]:
            self.assertNotIn("turns", session)
            for source_id in session["turn_ids"]:
                self.assertIn(source_id, projected["evidence_sources"])
        for call in projected["oracle_by_call"].values():
            for source_id in [*call["products"].values(), call["orders"]]:
                self.assertIn(source_id, projected["evidence_sources"])
        for source in projected["evidence_sources"].values():
            self.assertNotIn("value", source)
        self.assertIn("products", ctx["payload"]["oracle_by_call"]["call_1"])
        self.assertIn("turns", ctx["payload"]["source_sessions"][0])

    def test_spoken_alternative_and_unchosen_color_variants_remain_available(self):
        row = row_for(self.seed, "C001", "J001")
        row["sessions"][0]["turns"][0]["text"] = "Chị muốn xem RunLite 1 và SKU-AP-X."
        ctx = build_context({"customer_id": "C001", "journey_id": "J001", "level": "M1"}, [row], self.seed, self.contracts)
        products = ctx["payload"]["oracle_by_call"]["call_1"]["products"]
        self.assertIn("SKU-AP-X", products)
        self.assertIn("SKU-SN-RUN1-43-DEN", products)
        colors = {item["variant"]["color"] for item in products.values()
                  if item.get("variant") and item["sku"].startswith("SKU-SN-RUN1-43-")}
        self.assertGreater(len(colors), 1)
        self.assertNotIn("SKU-SN-RUN2", products)

    def test_resolving_same_basket_is_idempotent_and_refs_are_real(self):
        ctx = self.context()
        request = OracleRequest(call="call_1", lines=[{"sku": "SKU-AP-Y", "qty": 2}],
                                source_ids=["S001-1:1"])
        resolve_oracle_requests(ctx, [request])
        first = deepcopy(ctx["payload"]["oracle_by_call"]["call_1"]["basket_quotes"])
        resolve_oracle_requests(ctx, [request])
        self.assertEqual(ctx["payload"]["oracle_by_call"]["call_1"]["basket_quotes"], first)
        prompt = prompt_context(ctx["payload"])
        refs = prompt["oracle_by_call"]["call_1"]["basket_quotes"]
        self.assertEqual(len(refs), 1)
        self.assertEqual(json.loads(prompt["evidence_sources"][refs[0]]["text"]), first[0])


if __name__ == "__main__":
    unittest.main()
