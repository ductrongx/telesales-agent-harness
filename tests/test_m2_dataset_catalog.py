"""Exercise dataset catalog selection using local fixtures and stubbed model responses."""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.catalog.provider import MODE_ENV, active_catalog

from tests.test_generate_dataset import generation
from tests.test_label_test import Judge, Labeler, build_context, load_contracts, pipeline, row_for
from tests.test_load_ground_truth import FakeLLM, exporter
from catalog_metadata import check_output_profile, record_output_profile


class DatasetCatalogTests(unittest.TestCase):
    def test_extended_seed_target_role_payload_and_dry_run(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {MODE_ENV: "extended"}):
            root = Path(directory)
            seed_dir = root / "seed"
            shutil.copytree(generation.INPUT_DIR, seed_dir)
            sku = active_catalog().products()[40]["sku"]
            sessions_path = seed_dir / "session.jsonl"
            sessions = [json.loads(line) for line in sessions_path.read_bytes().splitlines()]
            source = next(s for s in sessions if s["session_id"] == "S001-1")
            source["target_sku"] = sku
            sessions_path.write_text("".join(json.dumps(s) + "\n" for s in sessions), encoding="utf-8")

            data = generation.SeedData.load(seed_dir)
            session = data.sessions["S001-1"]
            customer = generation.customer_payload(data, session, [], [])
            sales = generation.sales_payload(data, session, [], [])
            self.assertEqual(customer["private_plan"]["products_of_interest"][0]["sku"], sku)
            self.assertEqual(len(sales["source_facts"]["catalog_index"]), 100)
            self.assertIn(sku, {p["sku"] for p in sales["source_facts"]["products"]})

            output = root / "output"
            args = generation.parse_args(["--input-dir", str(seed_dir), "--output-dir", str(output),
                                          "--customer", "C001", "--dry-run"])
            with patch.object(generation, "JsonLLM", side_effect=AssertionError("dry-run called model")):
                with redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(generation.run(args), 0)
            self.assertIn("100 base products", stdout.getvalue())
            self.assertFalse(output.exists())
            os.environ.pop(MODE_ENV)
            with self.assertRaisesRegex(ValueError, "Unknown SKU"):
                generation.SeedData.load(seed_dir)

    def test_extended_label_oracle_ground_truth_and_metadata_are_profile_bound(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {MODE_ENV: "extended"}):
            root = Path(directory)
            catalog = active_catalog()
            product = catalog.products()[40]
            sku = product["sku"]
            data = generation.SeedData.load()
            row = row_for(data, "C001", "J001")
            row["sessions"][0]["turns"][0]["text"] = f"Cho hỏi mẫu {product['name']}."
            reference = {"customer_id": "C001", "journey_id": "J001", "level": "M1"}
            context = build_context(reference, [row], data, load_contracts())
            oracle = context["payload"]["oracle_by_call"]["call_1"]["products"][sku]
            self.assertEqual(oracle["quote"]["list_price_vnd"], product["list_price_vnd"])
            self.assertEqual(oracle["inventory"]["qty"], product["stock"])

            record_output_profile(root, catalog)
            source = root / "conversation/conversations.jsonl"
            source.parent.mkdir()
            source.write_text(json.dumps(row) + "\n", encoding="utf-8")
            references = root / "testset.json"
            references.write_text(json.dumps({"conversation_source": "conversation/conversations.jsonl",
                                              "scenarios": [reference]}), encoding="utf-8")
            self.assertEqual(pipeline.run(references, labeler=Labeler(), reviewer=Judge()), 0)
            label_meta = root / "test_set/_reviews/public/catalog_metadata.json"
            self.assertEqual(json.loads(label_meta.read_bytes()), catalog.metadata())

            turns = [{"idx": 1, "speaker": "C", "text": "Cho hỏi mẫu này.", "entities": {"sku": sku}},
                     {"idx": 2, "speaker": "A", "text": "Dạ, em hỗ trợ tư vấn ạ.", "entities": {}}]
            doc = exporter.export(root, dialogue_ids=["S001-1"], llm=FakeLLM(turns=turns))
            self.assertEqual(doc.dialogues[0].entities["sku"], sku)
            asr_meta = root / "asr/catalog_metadata.json"
            self.assertEqual(json.loads(asr_meta.read_bytes()), catalog.metadata())
            os.environ.pop(MODE_ENV)
            with self.assertRaisesRegex(ValueError, "Catalog mode or hash differs"):
                check_output_profile(root, active_catalog())
