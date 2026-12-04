import json
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.evaluation.runner import FULL, RunConfig, ScenarioRunner
from ecommerce_callcenter_agent.improvement.models import EvidenceRef, Exemplar
from ecommerce_callcenter_agent.improvement.runtime_signals import collect_session_policy_gaps
from ecommerce_callcenter_agent.improvement.service import ImprovementService
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from tests.memory.e2e.test_evaluation_adapter import SCENARIO, ScriptedClient, ResolvingCRM


class RecordingClient:
    seen_messages = []

    async def acompletion(self, *, messages, **kwargs):
        self.seen_messages.append(messages)
        return await ScriptedClient().acompletion(messages=messages, **kwargs)


class RecordingService:
    def __init__(self, service):
        self.service = service
        self.release_id = service.release_id
        self.queries = []

    def retrieve_for_turn(self, text):
        self.queries.append(text)
        return self.service.retrieve_for_turn(text)


class RuntimeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def test_closed_session_records_only_safe_unanswered_topics(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "improvement.sqlite3"
            def turn(turn_id, status, items):
                return {"response": {"turn_id": turn_id, "status": "completed",
                    "reply": "Em chưa có thông tin về bảo hành.",
                    "tool_calls": [{"name": "policy.search",
                        "args": {"query": "Bảo hành cho khách Lan 0901234567"},
                        "result": {"status": status, "items": items}}]}}
            unanswered = turn("turn-1", "no_result", [])
            resolved = turn("turn-2", "ok", [{"chunk_id": "BH-01"}])
            collect_session_policy_gaps(db, "already-answered", (unanswered, resolved))
            for _ in range(2):
                collect_session_policy_gaps(db, "missing-source", (unanswered,))
            with ImprovementStore(db) as store:
                (item,) = store.operator_feedback()
                self.assertEqual(item["question"], "Điều kiện bảo hành là gì?")
                self.assertNotIn("0901234567", json.dumps(item))
                (gap,) = store.gaps()
                self.assertEqual(gap["occurrence_count"], 1)

    async def test_real_runtime_wiring_injects_a_pinned_exemplar_and_writes_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scenarios = root / "scenarios"; scenarios.mkdir()
            scenario = json.loads(json.dumps(SCENARIO))
            scenario["calls"]["call_1"]["customer_turns"] = ["Giá cao quá, phòng em 22 mét vuông"]
            (scenarios / "S1.json").write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
            store = ImprovementStore(root / "improvement.sqlite3")
            exemplar = Exemplar(
                id="ex_approved", intent="price_objection", tags=["price_objection"],
                situation="Khách hàng băn khoăn về giá.",
                customer_utterance_pattern="Mức giá này có phù hợp không?",
                agent_response_pattern="Em sẽ kiểm tra thông tin hiện hành.",
                strategy=["Kiểm tra bằng công cụ."],
                guardrails=["Không hứa giảm giá."],
                source_refs=[EvidenceRef(run_id="development", scenario_id="S0", call="call_1",
                                        evidence_ref="development-trace.jsonl#S0/call_1/turn/1")])
            store.create_proposal(exemplar, "test fixture for runtime contract", [])
            store.review(exemplar.id, "approve", "test-operator", "Reviewed test fixture")
            store.create_release("c5-v1", [exemplar.id], "test-operator")
            live = AgentRuntime(RecordingClient(), improvement_service=ImprovementService(store),
                                follow_improvement_releases=True)
            self.assertIsNone(live._improvement_for_session("before").release_id)
            store.activate("c5-v1", "test-operator", "Verify live activation")
            self.assertTrue(live._improvement_for_session("after").release_id)
            self.assertIsNone(live._improvement_for_session("before").release_id)
            store.activate("baseline", "test-operator", "Verify rollback")
            self.assertIsNone(live._improvement_for_session("rolled-back").release_id)
            self.assertTrue(live._improvement_for_session("after").release_id)
            service = RecordingService(ImprovementService(store, "c5-v1"))
            RecordingClient.seen_messages = []
            trace = root / "full.jsonl"
            config = RunConfig(
                name=FULL, client_factory=RecordingClient, crm_factory=ResolvingCRM,
                db_dir=root / "memory", improvement_release="c5-v1", improvement_service=service)
            result = await ScenarioRunner(config, run_id="c5-integration").run(scenarios, trace)
            store.close()

            self.assertEqual(result.turns_failed, 0)
            sidecar = [json.loads(line) for line in trace.with_suffix(".improvement.jsonl").read_text().splitlines()]
            self.assertEqual(len(sidecar), result.rows)
            first = next(row for row in sidecar if row["call"] == "call_1" and row["turn"] == 1)
            self.assertEqual(first["release_id"], service.release_id)
            self.assertEqual(first["exemplar_ids"], [exemplar.id], repr(service.queries))
            injected = [message for messages in RecordingClient.seen_messages for message in messages
                        if "APPROVED CONVERSATION EXAMPLES" in str(
                            message.get("content", "") if isinstance(message, dict) else message.content)]
            self.assertTrue(injected)
            self.assertTrue(all(row["config"] == "full" for row in
                                (json.loads(line) for line in trace.read_text().splitlines())))


if __name__ == "__main__":
    unittest.main()
