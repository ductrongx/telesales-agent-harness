"""BTC label publication, evidence/oracle boundaries, split isolation and feedback repair."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dataset/genaration"))
from seed_data import SeedData, speaker_profile
from label_test import pipeline
from label_test.context import build_context, resolve_oracle_requests
from label_test.contracts import load_contracts
from label_test.models import LabelProposal, LabelPatch, OracleRequest, proposal_schema
from label_test.validation import assemble, validate_candidate, _resolve_dates


def row_for(seed, cid, jid):
    crm = seed.customers[cid]
    identity = {key: crm.get(key) for key in (
        "customer_id", "name", "honorific", "phone", "fb_id", "zalo_id", "region",
        "province_city", "district", "address_detail", "shared_phone_with")}
    identity.update(journey_id=jid, orders=copy.deepcopy(crm.get("orders") or []), sessions=[])
    for source in seed.sessions_for_customer(cid):
        if source["journey_id"] != jid:
            continue
        journey = seed.journey_for(source)
        profile = speaker_profile(seed, source, "customer")
        item = {key: source[key] for key in ("session_id", "journey_id", "channel", "call_date")}
        item.update(session_index=int(source["session_index"]), scenario_type=journey["scenario_type"],
                    persona_id=journey["persona_id"], customer_gender=profile["gender"], customer_region=profile["region"],
                    agent_gender="f", agent_region="nam", stop_reason="customer_done",
                    turns=[{"idx": 1, "speaker": "C", "text": "Chị chưa đặt mua, nhờ tư vấn giúp."},
                           {"idx": 2, "speaker": "A", "text": "Dạ chị, em hỗ trợ tư vấn nha."}])
        identity["sessions"].append(item)
    return identity


class Labeler:
    def __init__(self, bad=False):
        self.payloads, self.bad = [], bad

    def complete_json(self, system, payload, schema):
        self.payloads.append(copy.deepcopy(payload))
        result = {"calls": {}, "evidence": [], "proposed_keys": [], "oracle_requests": []}
        for name, session in zip(payload["skeleton"]["calls"], payload["source_sessions"]):
            if "repair_fields" in payload and f"/calls/{name}/success_if" not in payload["repair_fields"]:
                continue
            result["calls"][name] = {"success_if": {"tool_called": None, "args_match": None,
                                                   "must_not_call_tools": ["order.create"]}}
            result["evidence"].append({"path": f"/calls/{name}/success_if",
                                       "source_ids": [session["session_id"] + ":1"]})
        if self.bad:
            result["calls"]["call_1"]["success_if"] = {"tool_called": "inventory.check", "args_match": {"invented_arg": 3}}
        return schema.model_validate(result)


class Judge:
    def __init__(self):
        self.payloads = []

    def complete_json(self, system, payload, schema):
        self.payloads.append(copy.deepcopy(payload))
        errors = payload["validation_errors"]
        return schema.model_validate({"score": 3 if errors else 5, "summary": "Cần sửa" if errors else "Đạt",
                                      "issues": list(errors)})


class LabelTestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed = SeedData.load()
        cls.contracts = load_contracts()

    def setup_manifest(self, root, private=False, two=False):
        rows = [row_for(self.seed, "C001", "J001")]
        if two:
            rows.append(row_for(self.seed, "C004", "J004"))
        source = root / "conversation/conversations.jsonl"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        manifest = root / ("private_test.json" if private else "testset.json")
        manifest.write_text(json.dumps({"conversation_source": "conversation/conversations.jsonl",
                                       "scenarios": [{"customer_id": r["customer_id"], "journey_id": r["journey_id"],
                                                      "level": "M1" if i == 0 else "M2"} for i, r in enumerate(rows)]}), encoding="utf-8")
        return manifest, rows

    def context(self):
        row = row_for(self.seed, "C001", "J001")
        return build_context({"customer_id": "C001", "journey_id": "J001", "level": "M1"}, [row], self.seed, self.contracts)

    @staticmethod
    def log(root, split="public"):
        path = root / "test_set" / "_reviews" / split / "judge_reviews.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_publish_preserves_exact_identity_turns_dates_and_separates_reviews_from_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, rows = self.setup_manifest(root)
            imported = root / "test_set/public/B1-EXISTING.json"
            imported.parent.mkdir(parents=True)
            original_case = copy.deepcopy(self.contracts["example"])
            original_case["scenario_id"] = "B1-EXISTING"
            imported.write_text(json.dumps(original_case, ensure_ascii=False), encoding="utf-8")
            originals = {manifest: manifest.read_bytes(), imported: imported.read_bytes(),
                         root / "conversation/conversations.jsonl": (root / "conversation/conversations.jsonl").read_bytes()}
            self.assertEqual(pipeline.run(manifest, labeler=Labeler(), reviewer=Judge()), 0)
            dest = root / "test_set/public"
            paths = list(dest.iterdir())
            self.assertEqual({p.name for p in paths}, {"B1-EXISTING.json", "LBL-C001-J001.json"})
            doc = json.loads((dest / "LBL-C001-J001.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["customer_phone"], rows[0]["phone"])
            self.assertEqual(doc["level"], "M1")
            dates = _resolve_dates(doc["calls"])
            for name, session in zip(doc["calls"], rows[0]["sessions"]):
                call = doc["calls"][name]
                self.assertEqual(call["customer_turns"], [session["turns"][0]["text"]])
                self.assertEqual(dates[name].isoformat(), session["call_date"])
            self.assertEqual({p: p.read_bytes() for p in originals}, originals)
            journal = dest.parent / "_reviews" / "public"
            self.assertEqual(pipeline._read(journal / "judge_summary.json")["passed_scenarios"], 1)
            self.assertFalse((root / "test_set/private").exists())

            legacy = dest / "_reviews"
            journal.rename(legacy)
            history_before = (legacy / "judge_reviews.jsonl").read_bytes()
            with patch.object(pipeline, "JsonLLM", side_effect=AssertionError("Migration called LLM")):
                self.assertEqual(pipeline.run(manifest, dry_run=True), 0)
                self.assertTrue(legacy.is_dir())
                self.assertEqual(pipeline.run(manifest), 0)
            self.assertFalse(legacy.exists())
            self.assertEqual((journal / "judge_reviews.jsonl").read_bytes(), history_before)

    def test_reclassification_changes_export_and_invalidates_old_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root, two=True)
            self.assertEqual(pipeline.run(manifest, labeler=Labeler(), reviewer=Judge()), 0)
            dest = root / "test_set/public"
            self.assertEqual(pipeline._read(dest / "LBL-C001-J001.json")["level"], "M1")
            other = dest / "LBL-C004-J004.json"
            self.assertEqual(pipeline._read(other)["level"], "M2")
            other_before = other.read_bytes()
            source = pipeline._read(manifest)
            source["scenarios"][0]["level"] = "M2"
            manifest.write_text(json.dumps(source), encoding="utf-8")
            labeler = Labeler()
            self.assertEqual(pipeline.run(manifest, labeler=labeler, reviewer=Judge()), 0)
            self.assertEqual(len(labeler.payloads), 1)
            self.assertEqual(pipeline._read(dest / "LBL-C001-J001.json")["level"], "M2")
            self.assertEqual(other.read_bytes(), other_before)

    def test_missing_or_invalid_level_is_rejected_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            source = pipeline._read(manifest)
            for value in (None, "M3"):
                with self.subTest(level=value):
                    if value is None:
                        source["scenarios"][0].pop("level", None)
                    else:
                        source["scenarios"][0]["level"] = value
                    manifest.write_text(json.dumps(source), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "explicit BTC level"):
                        pipeline.run(manifest, dry_run=True)
                    self.assertFalse((root / "test_set").exists())

    def test_retry_receives_failed_candidate_and_feedback_and_keeps_passed_other_case(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root, two=True)
            self.assertEqual(pipeline.run(manifest, scenario_ids=["LBL-C001-J001"], labeler=Labeler(bad=True),
                                          reviewer=Judge(), max_repairs=0), 1)
            pipeline.run(manifest, scenario_ids=["LBL-C004-J004"], labeler=Labeler(), reviewer=Judge())
            other = root / "test_set/public/LBL-C004-J004.json"
            before = other.read_bytes()
            old = self.log(root)[0]
            repaired = Labeler()
            self.assertEqual(pipeline.run(manifest, retry_failed=True, labeler=repaired, reviewer=Judge()), 0)
            self.assertEqual(len(repaired.payloads), 1)
            feedback = repaired.payloads[0]["previous_feedback"]
            self.assertEqual(feedback["candidate"], old["candidate"])
            self.assertEqual(feedback["validation_errors"], old["validation_errors"])
            self.assertTrue(feedback["validation_errors"])
            self.assertEqual(other.read_bytes(), before)
            self.assertEqual([r["scenario_id"] for r in self.log(root)], ["LBL-C001-J001", "LBL-C004-J004", "LBL-C001-J001"])
            self.assertTrue(pipeline._read(root / "test_set/_reviews/public/judge_summary.json")["all_passed"])

    def test_failed_overwrite_retains_old_good_file_and_noop_does_not_call_models_or_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            pipeline.run(manifest, labeler=Labeler(), reviewer=Judge())
            path = root / "test_set/public/LBL-C001-J001.json"
            before = path.read_bytes()
            files = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with patch.object(pipeline, "JsonLLM", side_effect=AssertionError("No-op called LLM")):
                self.assertEqual(pipeline.run(manifest), 0)
                self.assertEqual(pipeline.run(manifest, retry_failed=True), 0)
            self.assertEqual({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, files)
            self.assertEqual(pipeline.run(manifest, overwrite=True, labeler=Labeler(bad=True),
                                          reviewer=Judge(), max_repairs=0), 1)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(len(self.log(root)), 2)

    def test_private_output_and_dry_run_never_touch_public_or_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root, private=True)
            with patch.object(pipeline, "JsonLLM", side_effect=AssertionError("Dry-run called LLM")):
                self.assertEqual(pipeline.run(manifest, dry_run=True), 0)
            self.assertFalse((root / "test_set").exists())
            pipeline.run(manifest, labeler=Labeler(), reviewer=Judge())
            self.assertTrue((root / "test_set/private/LBL-C001-J001.json").exists())
            self.assertFalse((root / "test_set/public").exists())
            with self.assertRaisesRegex(ValueError, "belongs to private"):
                pipeline.run(manifest, split="public", dry_run=True)

    def test_sources_are_temporal_and_unknown_tool_args_or_oracle_value_are_rejected(self):
        ctx = self.context()
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal)
        self.assertEqual(validate_candidate(ctx, proposal, assemble(ctx, proposal)), [])
        modified = proposal.model_dump()
        later = ctx["payload"]["source_sessions"][-1]
        modified["evidence"][0].update(source_ids=[later["session_id"] + ":1"])
        parsed = LabelProposal.model_validate(modified)
        self.assertTrue(any("future" in e for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))
        modified = proposal.model_dump()
        modified["calls"]["call_1"]["success_if"] = {"tool_called": "inventory.check", "args_match": {"invented_arg": 3}}
        parsed = LabelProposal.model_validate(modified)
        self.assertTrue(any("unknown arguments" in e for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))
        modified = proposal.model_dump()
        modified["calls"]["call_1"]["ground_truth_facts"] = {"price_vnd": 1}
        source_id = next(k for k in ctx["payload"]["evidence_sources"] if k.startswith("oracle:call_1:product:"))
        modified["evidence"].append({"path": "/calls/call_1/ground_truth_facts/price_vnd", "source_ids": [source_id]})
        parsed = LabelProposal.model_validate(modified)
        self.assertTrue(any("canonical oracle" in e for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_context_hash_and_current_quotes_ignore_private_plan_but_track_actual_source_change(self):
        row = row_for(self.seed, "C001", "J001")
        reference = {"customer_id": "C001", "journey_id": "J001", "level": "M1"}
        before = build_context(reference, [row], self.seed, self.contracts)
        changed_seed = copy.deepcopy(self.seed)
        changed_seed.sessions["S001-1"]["customer_constraints"]["budget_vnd"] = 999999999
        after = build_context(reference, [row], changed_seed, self.contracts)
        self.assertEqual(before["source_hash"], after["source_hash"])
        self.assertNotIn("999999999", json.dumps(after))
        first = before["payload"]["oracle_by_call"]["call_1"]
        self.assertEqual(first["products"]["SKU-AP-Y"]["quote"]["final_price_vnd"], 5200000)
        self.assertNotIn("_internal_price_floor_vnd", json.dumps(first))
        row["sessions"][0]["turns"][0]["text"] += " Chị cảm ơn."
        self.assertNotEqual(before["source_hash"], build_context(reference, [row], self.seed, self.contracts)["source_hash"])

    def test_prior_history_fixture_has_only_actual_earlier_sessions_and_no_oracle_memory(self):
        row = row_for(self.seed, "C001", "J001")
        prior = copy.deepcopy(row)
        prior["journey_id"] = "J-PRIOR"
        prior["sessions"] = [prior["sessions"][0]]
        prior["sessions"][0]["journey_id"] = "J-PRIOR"
        row["sessions"] = row["sessions"][1:]
        ctx = build_context({"customer_id": "C001", "journey_id": "J001", "level": "M1"}, [prior, row], self.seed, self.contracts)
        entries = ctx["skeleton"]["calls"]["call_1"]["seed_history"]
        self.assertEqual(entries[0]["date"], prior["sessions"][0]["call_date"])
        self.assertNotIn("turns", entries[0])
        self.assertNotIn("must_carry_over", entries[0])
        self.assertEqual(ctx["payload"]["prior_sessions"][0]["session_id"], "S001-1")

    def test_basket_oracle_uses_actual_quote_and_rejects_future_customer_evidence(self):
        ctx = self.context()
        request = OracleRequest(call="call_1", lines=[{"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}], source_ids=["S001-1:1"])
        resolve_oracle_requests(ctx, [request])
        quotes = ctx["payload"]["oracle_by_call"]["call_1"]["basket_quotes"]
        self.assertEqual(quotes[0]["total_vnd"], 7645000)
        self.assertNotIn("_internal", json.dumps(quotes))
        with self.assertRaisesRegex(ValueError, "future"):
            resolve_oracle_requests(ctx, [OracleRequest(call="call_1", lines=[{"sku": "SKU-AP-X", "qty": 1}], source_ids=["S001-3:1"])])

    def test_grouped_evidence_uses_real_sources_and_keeps_opening_vs_later_roles(self):
        ctx = self.context()
        opening = "Chị đang hỏi AirPure Y."
        ctx["payload"]["evidence_sources"]["S001-1:1"].update(text=opening, value=opening)
        ctx["payload"]["source_sessions"][0]["turns"][0]["text"] = opening
        ctx["skeleton"]["calls"]["call_1"]["customer_turns"][0] = opening
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        product = "oracle:call_1:product:SKU-AP-Y"
        proposal["calls"]["call_1"]["facts_established"] = {"product_advised": "SKU-AP-Y"}
        proposal["calls"]["call_1"]["must_not_ask"] = ["product_advised"]
        proposal["evidence"] += [
            {"path": "/calls/call_1/facts_established", "source_ids": ["S001-1:1", product]},
            {"path": "/calls/call_1/must_not_ask", "source_ids": ["S001-1:1"]},
        ]
        parsed = LabelProposal.model_validate(proposal)
        self.assertEqual(validate_candidate(ctx, parsed, assemble(ctx, parsed)), [])
        proposal["evidence"][-1]["source_ids"] = ["S001-1:2"]
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("prior/opening" in e for e in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_handoff_condition_rejects_object_and_non_field_names(self):
        ctx = self.context()
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        proposal["calls"]["call_1"]["success_if"] = {
            "tool_called": "handoff.transfer", "brief_must_contain": {"open_questions": ["question"]}}
        with self.assertRaises(ValueError):
            LabelProposal.model_validate(proposal)
        proposal["calls"]["call_1"]["success_if"]["brief_must_contain"] = ["check the callback"]
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("field names" in error for error in validate_candidate(ctx, parsed, assemble(ctx, parsed))))
        proposal["calls"]["call_1"]["success_if"] = {
            "tool_called": "handoff.transfer", "args_match": {"brief": {"escalation_reason": "khac"}}}
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("ignores args_match" in error for error in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_unknown_reference_or_id_and_conflicting_modes_fail_before_models(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            with patch.object(pipeline, "JsonLLM", side_effect=AssertionError("Bad selection called LLM")):
                with self.assertRaisesRegex(ValueError, "Unknown scenario"):
                    pipeline.run(manifest, scenario_ids=["LBL-UNKNOWN"])
                with self.assertRaisesRegex(ValueError, "cannot be combined"):
                    pipeline.run(manifest, overwrite=True, retry_failed=True)
            self.assertFalse((root / "test_set").exists())

    def test_btc_setup_call_can_omit_tsr_but_empty_scenario_is_not_publishable(self):
        ctx = self.context()
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal).model_dump()
        proposal["calls"]["call_1"].pop("success_if")
        proposal["evidence"] = [e for e in proposal["evidence"] if e["path"] != "/calls/call_1/success_if"]
        parsed = LabelProposal.model_validate(proposal)
        candidate = assemble(ctx, parsed)
        self.assertNotIn("success_if", candidate["calls"]["call_1"])
        self.assertEqual(validate_candidate(ctx, parsed, candidate), [])
        for call in proposal["calls"].values():
            call.pop("success_if", None)
        proposal["evidence"] = []
        parsed = LabelProposal.model_validate(proposal)
        self.assertTrue(any("no gradable" in error for error in validate_candidate(ctx, parsed, assemble(ctx, parsed))))

    def test_validation_repairs_run_before_judge_and_keep_unaffected_call(self):
        class RepairingLabeler(Labeler):
            def complete_json(self, system, payload, schema):
                self.bad = not self.payloads
                return super().complete_json(system, payload, schema)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            labeler, judge = RepairingLabeler(), Judge()
            self.assertEqual(pipeline.run(manifest, labeler=labeler, reviewer=judge), 0)
            record = self.log(root)[0]
            self.assertEqual(len(record["attempts"]), 2)
            self.assertEqual(len(judge.payloads), 1)
            self.assertEqual(judge.payloads[0]["validation_errors"], [])
            self.assertEqual(labeler.payloads[1]["repair_fields"], ["/calls/call_1/success_if"])
            original = labeler.payloads[1]["previous_feedback"]["candidate"]["calls"]["call_2"]
            self.assertEqual(record["candidate"]["calls"]["call_2"], original)

    def test_failed_validation_exhausts_budget_without_judge_or_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            judge = Judge()
            self.assertEqual(pipeline.run(manifest, labeler=Labeler(bad=True), reviewer=judge, max_repairs=1), 1)
            self.assertEqual(judge.payloads, [])
            self.assertEqual(len(self.log(root)[0]["attempts"]), 2)
            self.assertFalse((root / "test_set/public/LBL-C001-J001.json").exists())

    def test_patch_keeps_safety_predicates_and_rejects_unreported_changes(self):
        ctx = self.context()
        proposal = Labeler().complete_json("", ctx["payload"], LabelProposal)
        patch = LabelPatch.model_validate({"calls": {"call_1": {"success_if": {"tool_called": "pricing.get_quote"}}}})
        result = pipeline._apply_patch(proposal, patch, {("call_1", "success_if")})
        self.assertEqual(result.calls["call_1"].success_if.must_not_call_tools, ["order.create"])
        self.assertEqual(result.calls["call_2"], proposal.calls["call_2"])
        with self.assertRaisesRegex(ValueError, "unreported"):
            pipeline._apply_patch(proposal, patch, {("call_2", "success_if")})

    def test_repair_schema_blocks_invalid_consumers_before_candidate(self):
        schema = proposal_schema(self.contracts, patch=True)
        for field, value in (("must_not_ask", "size"), ("must_carry_over", "payment")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                schema.model_validate({"calls": {"call_1": {field: [value]}}})

    def test_retry_reuses_resolved_basket_without_requesting_it_again(self):
        class BasketLabeler(Labeler):
            def complete_json(self, system, payload, schema):
                result = super().complete_json(system, payload, schema)
                if len(self.payloads) == 1:
                    return schema.model_validate({
                        "calls": {}, "evidence": [],
                        "oracle_requests": [{"call": "call_1", "lines": [{"sku": "SKU-AP-Y", "qty": 2}],
                                             "source_ids": ["S001-1:1"]}]})
                return result
        class RejectingJudge(Judge):
            def complete_json(self, system, payload, schema):
                return schema.model_validate({"score": 3, "summary": "Cần sửa mục tiêu",
                                               "issues": ["/calls/call_1/success_if: kiểm tra lại tiêu chí"]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self.setup_manifest(root)
            self.assertEqual(pipeline.run(manifest, labeler=BasketLabeler(), reviewer=RejectingJudge(),
                                          max_repairs=0), 1)
            labeler = Labeler()
            self.assertEqual(pipeline.run(manifest, retry_failed=True, labeler=labeler, reviewer=Judge()), 0)
            oracle = labeler.payloads[0]["oracle_by_call"]["call_1"]
            self.assertEqual(len(oracle["basket_quotes"]), 1)
            source = labeler.payloads[0]["evidence_sources"][oracle["basket_quotes"][0]]
            self.assertEqual(json.loads(source["text"])["lines"][0]["qty"], 2)
            self.assertEqual(self.log(root)[0]["oracle_requests"], self.log(root)[1]["oracle_requests"])



if __name__ == "__main__":
    unittest.main()
