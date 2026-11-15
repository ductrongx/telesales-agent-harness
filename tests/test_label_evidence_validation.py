"""Focused consumer-visible evidence and oracle validation regressions."""
from __future__ import annotations

import copy
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dataset/genaration"))
from label_test.context import build_context
from label_test.contracts import load_contracts
from label_test.models import LabelProposal
from label_test.validation import _oracle_values, assemble, validate_candidate
from tests.test_label_test import Labeler, row_for


class LabelEvidenceValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from seed_data import SeedData
        cls.seed = SeedData.load()
        cls.contracts = load_contracts()

    def context(self):
        row = row_for(self.seed, "C001", "J001")
        return build_context({"customer_id": "C001", "journey_id": "J001", "level": "M1"}, [row], self.seed, self.contracts)

    def proposal(self):
        ctx = self.context()
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        return ctx, proposal

    def test_basket_freeship_is_validated_from_root_oracle_value(self):
        ctx, proposal = self.proposal()
        source_id = "oracle:call_1:basket"
        ctx["payload"]["evidence_sources"][source_id] = {
            "kind": "oracle", "call": "call_1", "call_date": ctx["skeleton"]["calls"]["call_1"]["call_date"],
            "value": {"freeship": True},
        }
        proposal["calls"]["call_1"]["ground_truth_facts"] = {"freeship": True}
        proposal["evidence"].append({"path": "/calls/call_1/ground_truth_facts/freeship",
                                     "source_ids": [source_id]})
        parsed = LabelProposal.model_validate(proposal)
        errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
        self.assertFalse(any("ground_truth_facts/freeship" in error for error in errors))

    def test_product_unit_price_is_not_basket_total(self):
        product = {"quote": {"final_price_vnd": 125000, "freeship": False}}
        self.assertEqual(_oracle_values("price_vnd", product), [125000])
        self.assertEqual(_oracle_values("total_vnd", product), [])

    def test_agent_only_memory_and_carryover_are_rejected(self):
        ctx, proposal = self.proposal()
        call = proposal["calls"]["call_1"]
        call["memory_expectation"] = {"price_quoted_vnd": 1365000}
        proposal["calls"]["call_2"]["must_carry_over"] = ["price_quoted_vnd"]
        proposal["evidence"].extend([
            {"path": "/calls/call_1/memory_expectation/price_quoted_vnd", "source_ids": ["S001-1:2"]},
            {"path": "/calls/call_2/must_carry_over", "source_ids": ["S001-1:2"]},
        ])
        parsed = LabelProposal.model_validate(proposal)
        errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
        self.assertTrue(any("memory_expectation/price_quoted_vnd" in error and "allowed memory" in error
                            for error in errors))
        self.assertTrue(any("/must_carry_over" in error and "compatible speaker" in error
                            for error in errors))

    def test_leaf_citation_overrides_container_citation(self):
        ctx, proposal = self.proposal()
        call = proposal["calls"]["call_1"]
        call["facts_established"] = {"product_advised": "SKU-AP-Y"}
        proposal["evidence"].extend([
            {"path": "/calls/call_1/facts_established", "source_ids": ["S001-1:1"]},
            {"path": "/calls/call_1/facts_established/product_advised", "source_ids": ["S001-1:2"]},
        ])
        parsed = LabelProposal.model_validate(proposal)
        errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
        self.assertTrue(any("facts_established/product_advised" in error and "allowed customer speech" in error
                            for error in errors))

    def test_grouped_customer_turn_cannot_launder_agent_quote_into_memory(self):
        ctx, proposal = self.proposal()
        proposal["calls"]["call_1"]["facts_established"] = {"price_quoted_vnd": 1365000}
        proposal["evidence"].append({"path": "/calls/call_1/facts_established",
                                    "source_ids": ["S001-1:1", "S001-1:2"]})
        parsed = LabelProposal.model_validate(proposal)
        errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
        self.assertTrue(any("price_quoted_vnd: mixed agent/customer" in error for error in errors))

    def test_customer_goal_and_outcome_accept_scalar_evidence(self):
        ctx, proposal = self.proposal()
        proposal["calls"]["call_1"].update(customer_goal="Chưa đặt mua, cần tư vấn.", expected_outcome="tu_choi")
        proposal["evidence"].extend([
            {"path": "/calls/call_1/customer_goal", "source_ids": ["S001-1:1"]},
            {"path": "/calls/call_1/expected_outcome", "source_ids": ["S001-1:1"]},
        ])
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])

    def test_current_call_evidence_cannot_be_later_than_slot_call(self):
        ctx, proposal = self.proposal()
        ctx["skeleton"]["calls"]["call_1"]["call_date"] = "2026-01-01"
        future = copy.deepcopy(ctx["payload"]["evidence_sources"]["S001-1:1"])
        future.update(call="call_1", call_date="2026-01-02")
        ctx["payload"]["evidence_sources"]["FUTURE"] = future
        proposal["calls"]["call_1"]["facts_established"] = {"product_advised": "SKU-AP-Y"}
        proposal["evidence"].append({"path": "/calls/call_1/facts_established/product_advised",
                                     "source_ids": ["FUTURE"]})
        parsed = LabelProposal.model_validate(proposal)
        errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
        self.assertTrue(any("future source evidence" in error for error in errors))

    def product_proposal(self, texts):
        row = row_for(self.seed, "C024", "J024")
        for session, text in zip(row["sessions"], texts):
            session["turns"] = [{"idx": 1, "speaker": "C", "text": text}]
        ctx = build_context({"customer_id": "C024", "journey_id": "J024", "level": "M1"},
                            [row], self.seed, self.contracts)
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        return ctx, proposal

    def set_product(self, ctx, proposal, call, value):
        sid = next(s["session_id"] for name, s in zip(ctx["skeleton"]["calls"],
                   ctx["payload"]["source_sessions"]) if name == call)
        for field in ("facts_established", "memory_expectation"):
            proposal["calls"][call][field] = {"product_advised": value}
            proposal["evidence"].append({"path": f"/calls/{call}/{field}/product_advised",
                                        "source_ids": [sid + ":1"]})

    def test_product_rejects_names_joined_codes_lists_and_unknown_sku(self):
        ctx, base = self.product_proposal(["Joie Pact và Combi Sugocal."] * 3)
        for value in ("Combi Sugocal", "SKU-MB-STR1, SKU-MB-STR2",
                      ["SKU-MB-STR1", "SKU-MB-STR2"], "SKU-NOT-REAL", None):
            with self.subTest(value=value):
                proposal = copy.deepcopy(base)
                self.set_product(ctx, proposal, "call_1", value)
                parsed = LabelProposal.model_validate(proposal)
                errors = validate_candidate(ctx, parsed, assemble(ctx, parsed))
                for field in ("facts_established", "memory_expectation"):
                    self.assertTrue(any(f"/call_1/{field}/product_advised: expected ONE" in e
                                        for e in errors), errors)

    def test_product_last_mention_overwrites_within_and_between_calls(self):
        ctx, proposal = self.product_proposal([
            "Joie Pact và Combi Sugocal.",
            "SKU-MB-STR2 rồi SKU-MB-STR1.",
            "SKU-MB-STR2, SKU-MB-STR1, SKU-MB-STR2.",
        ])
        for call, sku in zip(ctx["skeleton"]["calls"],
                             ("SKU-MB-STR2", "SKU-MB-STR1", "SKU-MB-STR2")):
            self.set_product(ctx, proposal, call, sku)
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])
        wrong = copy.deepcopy(proposal)
        wrong["calls"]["call_1"]["facts_established"]["product_advised"] = "SKU-MB-STR1"
        parsed_wrong = LabelProposal.model_validate(wrong)
        self.assertTrue(any("facts_established/product_advised: last-write-wins requires SKU-MB-STR2" in e
                            for e in validate_candidate(ctx, parsed_wrong, assemble(ctx, parsed_wrong))))
        proposal["calls"]["call_2"]["memory_expectation"]["product_advised"] = "SKU-MB-STR2"
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("memory_expectation/product_advised: last-write-wins requires SKU-MB-STR1" in e
                            for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_product_memory_retains_latest_when_next_call_has_no_product(self):
        ctx, proposal = self.product_proposal(["SKU-MB-STR1 rồi SKU-MB-STR2.",
                                               "Anh gọi hỏi tiếp nhé.", "Anh cần tư vấn tiếp."])
        self.set_product(ctx, proposal, "call_1", "SKU-MB-STR2")
        proposal["calls"]["call_2"]["memory_expectation"] = {"product_advised": "SKU-MB-STR2"}
        proposal["evidence"].append({"path": "/calls/call_2/memory_expectation/product_advised",
                                    "source_ids": ["S024-1:1"]})
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])

    def test_bundle_reference_is_not_overwritten_by_its_nested_product_name(self):
        row = row_for(self.seed, "C033", "J033")
        texts = [
            "Chị xem combo AirPure Y kèm 2 màng lọc.",
            "Chị hỏi tiếp combo AirPure Y kèm hai màng lọc.",
            "Chị gọi lại vụ combo AirPure Y kèm hai màng lọc.",
        ]
        for session, text in zip(row["sessions"], texts):
            session["turns"] = [{"idx": 1, "speaker": "C", "text": text}]
        ctx = build_context({"customer_id": "C033", "journey_id": "J033", "level": "M2"},
                            [row], self.seed, self.contracts)
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        for call in ctx["skeleton"]["calls"]:
            self.set_product(ctx, proposal, call, "SKU-BDL-AIR")
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])
        proposal["calls"]["call_2"]["facts_established"]["product_advised"] = "SKU-AP-Y"
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("facts_established/product_advised: last-write-wins requires SKU-BDL-AIR" in e
                            for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_separate_product_after_bundle_still_overwrites_it(self):
        row = row_for(self.seed, "C033", "J033")
        for session in row["sessions"]:
            session["turns"] = [{"idx": 1, "speaker": "C",
                                "text": "Combo AirPure Y kèm hai màng lọc, rồi máy AirPure Y mua riêng."}]
        ctx = build_context({"customer_id": "C033", "journey_id": "J033", "level": "M2"},
                            [row], self.seed, self.contracts)
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        for call in ctx["skeleton"]["calls"]:
            self.set_product(ctx, proposal, call, "SKU-AP-Y")
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])


if __name__ == "__main__":
    unittest.main()
