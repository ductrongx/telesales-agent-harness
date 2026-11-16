import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from ecommerce_callcenter_agent.improvement.candidates import generate_proposals
from ecommerce_callcenter_agent.improvement.cli import main as cli_main
from ecommerce_callcenter_agent.improvement.extraction import (
    ExemplarExtraction, GroundedStatement, ParaphrasedTurn,
)
from ecommerce_callcenter_agent.improvement.feedback import ingest_feedback
from ecommerce_callcenter_agent.improvement.models import Exemplar
from ecommerce_callcenter_agent.improvement.service import ImprovementService
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class ScriptedExtractor:
    model_alias = "mock-extractor"

    def __init__(self, result=None):
        self.result = result or ExemplarExtraction(
            decision="eligible",
            situation=GroundedStatement(
                text="Khách băn khoăn về giá trước khi cân nhắc.",
                evidence_refs=["turn:1:customer"]),
            customer_intent="price_objection",
            customer_intent_evidence_refs=["turn:1:customer"],
            customer_objection=GroundedStatement(
                text="Khách nói giá cao và đang cân nhắc.",
                evidence_refs=["turn:1:customer"]),
            effective_strategy=GroundedStatement(
                text="Agent xác nhận nhu cầu trước khi tạo đơn.",
                evidence_refs=["turn:1:agent", "tool:1:0"]),
            key_actions=[GroundedStatement(
                text="Agent xác nhận thông tin trước khi tạo đơn.",
                evidence_refs=["turn:1:agent", "tool:1:0"])],
            example_interaction=[
                ParaphrasedTurn(role="customer", content="Khách nói giá cao và còn cân nhắc.",
                                evidence_refs=["turn:1:customer"]),
                ParaphrasedTurn(role="agent", content="Agent xác nhận nhu cầu trước khi tạo đơn.",
                                evidence_refs=["turn:1:agent"])],
            interaction_is_paraphrase=True,
            why_it_worked="Trình tự xác nhận có thể góp phần giúp làm rõ quyết định của khách.",
            why_evidence_refs=["turn:1:agent", "tool:1:0"],
            evidence_refs=["turn:1:customer", "turn:1:agent", "tool:1:0"],
            insufficient_reason="",
        )
        self.evidence = None

    def extract(self, evidence, *, validator=None):
        self.evidence = evidence
        return self.result, {
            "model": self.model_alias, "model_alias": self.model_alias,
            "prompt_version": "mock", "prompt_hash": "mock",
            "input_tokens": 100, "output_tokens": 50,
            "latency_ms": 1, "attempts": 1,
            "estimated_cost_usd": None, "cost_source": "unknown",
        }


class CandidateAndReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.scenarios = self.root / "development"
        self.scenarios.mkdir()
        self.trace = self.root / "full.jsonl"
        self.report = self.root / "report.json"
        self.scenarios.joinpath("S1.json").write_text(json.dumps({
            "scenario_id": "S1", "customer_phone": "0900000000", "customer_name": "Lan",
            "calls": {"call_1": {"customer_turns": ["Giá cao quá, Lan đang cân nhắc"],
                                   "channel": "hotline",
                                   "success_if": {"tool_called": "order.create", "args_match": {"sku": "SKU"}}}}
        }), encoding="utf-8")
        rows = []
        for turn, text, tools in ((1, "Giá cao quá, Lan đang cân nhắc", [{"name": "order.create",
                "args": {"sku": "SKU", "customer_phone": "0900000000"}, "result": {"order_id": "OD600001"}}]),
                (2, "", [])):
            rows.append({"run_id": "dev-1", "config": "full", "scenario_id": "S1", "call": "call_1",
                         "turn": turn, "customer_text": text, "customer_input_mode": "clean",
                         "agent_text": "Em hiểu. Đơn OD600001 đã tạo.", "tool_calls": tools,
                         "claims": [], "questions": [], "memory_writes": [],
                         "latency": {"ttft_ms": 1, "total_ms": 1}})
        self.trace.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        from evals.reference_eval import evaluate, load_scenarios, load_trace
        self.report.write_text(json.dumps({"n_scenarios": 1,
            "system": evaluate(load_scenarios(str(self.scenarios)), load_trace(str(self.trace)))},
            ensure_ascii=False), encoding="utf-8")
        self.store = ImprovementStore(self.root / "improvement.sqlite3")
        ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        self.extractor = ScriptedExtractor()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_proposal_requires_both_feedback_sources_and_redacts_before_persist(self):
        report = generate_proposals(self.store, self.trace, self.scenarios,
                                    run_id="dev-1", extractor=self.extractor)
        self.assertEqual(len(report["created"]), 1)
        proposal = self.store.proposal(report["created"][0])
        self.assertEqual(proposal["status"], "pending")
        self.assertEqual({event["source_type"] for event in proposal["feedback"]}, {"call_outcome", "auto_eval"})
        serialized = json.dumps(proposal, ensure_ascii=False)
        for secret in ("0900000000", "Lan", "OD600001", "SKU"):
            self.assertNotIn(secret, serialized)
        self.assertNotIn("0900000000", json.dumps(self.extractor.evidence))
        self.assertNotIn("customer_phone", json.dumps(self.extractor.evidence))
        self.assertEqual(proposal["draft"]["extraction_model"], "mock-extractor")
        self.assertEqual(proposal["draft"]["extraction_validation"]["status"], "passed")

    def test_pending_rejected_and_unreleased_approved_are_not_retrieved(self):
        [proposal_id] = generate_proposals(self.store, self.trace, self.scenarios,
                                           extractor=self.extractor)["created"]
        service = ImprovementService(self.store, "baseline")
        self.assertEqual(service.retrieve_for_turn("Giá này cao quá"), (None, []))
        with self.assertRaises(ValueError):
            self.store.create_release("invalid", [proposal_id], "operator")
        self.store.review(proposal_id, "reject", "reviewer", "Evidence needs a second review")
        self.assertEqual(service.retrieve_for_turn("Giá này cao quá"), (None, []))

    def test_only_approved_release_retrieves_and_release_is_immutable(self):
        [proposal_id] = generate_proposals(self.store, self.trace, self.scenarios,
                                           extractor=self.extractor)["created"]
        self.store.review(proposal_id, "approve", "reviewer", "Verified outcome and safe language")
        release = self.store.create_release("c5-v1", [proposal_id], "reviewer")
        with self.assertRaises(Exception):
            self.store.db.execute("UPDATE releases SET manifest_json='{}'")
        service = ImprovementService(self.store, "c5-v1")
        text, ids = service.retrieve_for_turn("Giá này cao quá")
        self.assertEqual(ids, [proposal_id])
        self.assertIn("APPROVED CONVERSATION EXAMPLES", text)
        self.assertIn("not policy", text)
        self.assertEqual(service.retrieve_for_turn("Tôi muốn hỏi về kích thước") [1], [])
        self.assertEqual(release["manifest_hash"], self.store.pinned_release("c5-v1")[1]["release_id"] and release["manifest_hash"])

    def test_rollback_changes_active_pointer_and_keeps_history(self):
        [proposal_id] = generate_proposals(self.store, self.trace, self.scenarios,
                                           extractor=self.extractor)["created"]
        self.store.review(proposal_id, "approve", "reviewer", "Verified")
        created = self.store.create_release("c5-v1", [proposal_id], "reviewer")
        self.store.activate("c5-v1", "operator", "Enable measured exemplar set")
        self.assertEqual(self.store.active_release_id(), created["manifest"]["release_id"])
        self.store.activate("baseline", "operator", "Round 1 regression review")
        self.assertIsNone(self.store.active_release_id())
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM releases").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM activation_log").fetchone()[0], 2)

    def test_operator_cli_approval_release_activation_and_rollback(self):
        [proposal_id] = generate_proposals(self.store, self.trace, self.scenarios,
                                           extractor=self.extractor)["created"]
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli_main(["--db", str(self.store.path), "proposal", "approve",
                                       proposal_id, "--reviewer", "cli-operator", "--reason", "Checked"]), 0)
            self.assertEqual(cli_main(["--db", str(self.store.path), "release", "create", "c5-cli",
                                       "--approved-proposals", proposal_id, "--approved-by", "cli-operator"]), 0)
            self.assertEqual(cli_main(["--db", str(self.store.path), "release", "activate", "c5-cli",
                                       "--actor", "cli-operator", "--reason", "Enable reviewed release"]), 0)
            self.assertEqual(cli_main(["--db", str(self.store.path), "release", "rollback", "--to", "baseline",
                                       "--actor", "cli-operator", "--reason", "Complete review"]), 0)
        self.assertIn("c5-cli", output.getvalue())
        self.assertIsNone(self.store.active_release_id())


if __name__ == "__main__":
    unittest.main()
