"""CRM fixture visibility follows scenario/call boundaries, not eval file load time."""
import json
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.evaluation.runner import BASELINE, FULL, RunConfig, ScenarioRunner
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.memory.e2e.test_evaluation_adapter import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]

def crm_customer(customer_id):
    customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
        encoding="utf-8"))["customers"]
    return next(customer for customer in customers if customer["customer_id"] == customer_id)


class ContextRecorder(ScriptedClient):
    def __init__(self):
        super().__init__()
        self.contexts = []

    async def acompletion(self, *, messages, **kwargs):
        if not kwargs.get("response_format"):
            for message in messages:
                content = message.get("content")
                if not isinstance(content, str):
                    continue
                start = content.find("{")
                if start < 0:
                    continue
                try:
                    data = json.loads(content[start:])
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and "identity" in data and "working" in data:
                    self.contexts.append(data)
        return await super().acompletion(messages=messages, **kwargs)


class EvaluationSeedHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_crm_session_is_visible_only_from_its_call_without_memory_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenarios = root / "scenarios"
            scenarios.mkdir()
            customer = crm_customer("C004")
            first = {
                "scenario_id": "A", "customer_phone": customer["phone"],
                "customer_name": customer["name"], "honorific": customer["honorific"],
                "calls": {
                    "call_1": {"call_date": "2026-10-15", "channel": "hotline",
                               "customer_turns": ["Xin chào"]},
                    "call_2": {"days_later": 1, "channel": "hotline",
                               "customer_turns": ["Xin chào lần nữa"],
                               "seed_history": [{
                                   "session_id": "TEST-OLD", "date": "2026-10-01",
                                   "channel": "hotline", "summary": "Phòng 37m², chưa chốt mẫu",
                                   "outcome": "hen_goi_lai"}]},
                },
            }
            second = {**first, "scenario_id": "B", "calls": {
                "call_1": first["calls"]["call_1"]}}
            for scenario in (first, second):
                (scenarios / f"{scenario['scenario_id']}.json").write_text(
                    json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
            async with CommerceMCPClient.from_config(
                    ROOT / "configs/mcp.json", evaluation_mode=True) as crm:
                for name, with_memory in ((FULL, True), (BASELINE, False)):
                    clients = []

                    def model_factory():
                        client = ContextRecorder()
                        clients.append(client)
                        return client

                    trace = root / f"{name}.jsonl"
                    result = await ScenarioRunner(RunConfig(
                        name=name, client_factory=model_factory, crm_factory=lambda: crm,
                        crm_fixtures=True, with_memory=with_memory,
                        db_dir=root / name, turn_timeout=30,
                    )).run(scenarios, trace)
                    self.assertEqual(result.turns_failed, 0, result.failures)
                    contexts = [context for client in clients for context in client.contexts]
                    self.assertEqual([c["call_date"] for c in contexts],
                                     ["2026-10-15", "2026-10-15", "2026-10-16",
                                      "2026-10-16", "2026-10-15", "2026-10-15"])
                    histories = [c["identity"]["customer"].get("sessions", [])
                                 for c in contexts]
                    self.assertEqual(histories[0], [], "future call fixture leaked backwards")
                    self.assertEqual(histories[1], [], "final turn saw future call fixture")
                    # Earlier sessions are memory: the run with memory is given them, the run
                    # without memory (each call independent) is not.
                    expected = ([first["calls"]["call_2"]["seed_history"]] * 2
                                if with_memory else [[], []])
                    self.assertEqual(histories[2:4], expected)
                    self.assertEqual(histories[4:], [[], []], "fixture leaked into the next scenario")
                    rows = [json.loads(line) for line in trace.read_text(
                        encoding="utf-8").splitlines()]
                    customer_rows = [row for row in rows if row["customer_text"]]
                    self.assertEqual([row["memory_writes"] for row in customer_rows],
                                     [[], [], []])
                    self.assertEqual([row["facts_used"] for row in customer_rows],
                                     [[], [], []])
                    self.assertFalse(any(
                        tool["name"].startswith("evaluation.")
                        for row in rows for tool in row["tool_calls"]))
