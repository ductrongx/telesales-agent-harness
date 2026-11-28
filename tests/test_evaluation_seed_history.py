"""CRM fixture visibility follows scenario/call boundaries, not eval file load time."""
import json
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.evaluation.runner import BASELINE, FULL, RunConfig, ScenarioRunner
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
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
        self.prompts = []

    async def acompletion(self, *, messages, **kwargs):
        self.prompts.extend(message["content"] for message in messages
                            if isinstance(message.get("content"), str))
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
            phone = customer["phone"]
            address = "73 Đường Kiểm Thử, Đống Đa, Hà Nội"
            previous_sessions = [
                {"session_id": "TEST-SUMMARY", "date": "2026-10-01", "channel": "hotline",
                 "summary": f"Phòng em 22 mét vuông. Số điện thoại {phone}.",
                 "outcome": "hen_goi_lai"},
                {"session_id": "TEST-FACTS", "date": "2026-10-02", "channel": "hotline",
                 "summary": "Đã trao đổi về máy lọc, chưa chốt mẫu.",
                 "facts": [
                     {"field": "budget_vnd", "value": 6000000, "as_of": "2026-10-02"},
                     {"field": "address", "value": address, "as_of": "2026-10-02"},
                 ],
                 "outcome": "hen_goi_lai"},
            ]
            question = "Em tư vấn giúp chị cách chọn máy lọc không khí cho phòng nhé."
            first = {
                "scenario_id": "A", "customer_phone": phone,
                "customer_name": customer["name"], "honorific": customer["honorific"],
                "calls": {
                    "call_1": {"call_date": "2026-10-15", "channel": "hotline",
                               "customer_turns": [question]},
                    "call_2": {"days_later": 1, "channel": "hotline",
                               "customer_turns": [question],
                               "seed_history": previous_sessions},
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
                    self.assertEqual(len(clients), 2)
                    for client, call_date, expect_history in (
                        (clients[0], "2026-10-15", False),
                        (clients[0], "2026-10-16", with_memory),
                        (clients[1], "2026-10-15", False),
                    ):
                        contexts = [c for c in client.contexts if c["call_date"] == call_date]
                        self.assertTrue(contexts, f"missing model context for {call_date}")
                        expected_ids = ({entry["session_id"] for entry in previous_sessions}
                                        if expect_history else set())
                        for context in contexts:
                            sessions = context["identity"]["customer"].get("sessions", [])
                            self.assertEqual({s["session_id"] for s in sessions}, expected_ids)
                    for client in clients:
                        self.assertTrue(all(phone not in prompt and address not in prompt
                                            for prompt in client.prompts),
                                        "raw phone or street address in a model prompt")
                    audit = [json.loads(line) for line in trace.with_suffix(
                        ".annotations.jsonl").read_text(encoding="utf-8").splitlines()]
                    recalled = {(row["scenario_id"], row["call"]): {
                        fact["key"]: fact["value"] for fact in row["prior_facts"]
                    } for row in audit if row["turn"] == 1}
                    self.assertEqual(recalled, {
                        ("A", "call_1"): {},
                        ("A", "call_2"): (
                            {"room_area_m2": 22, "budget_vnd": 6000000, "address": "****"}
                            if with_memory else {}),
                        ("B", "call_1"): {},
                    })
                    rows = [json.loads(line) for line in trace.read_text(
                        encoding="utf-8").splitlines()]
                    customer_rows = [row for row in rows if row["customer_text"]]
                    self.assertEqual([row["memory_writes"] for row in customer_rows],
                                     [[], [], []])
                    self.assertFalse(any(
                        tool["name"].startswith("evaluation.")
                        for row in rows for tool in row["tool_calls"]))
                    for suffix in (".annotations.jsonl", ".raw.jsonl", ".brief.jsonl"):
                        diagnostic = trace.with_suffix(suffix).read_text(encoding="utf-8")
                        self.assertTrue(phone not in diagnostic and address not in diagnostic,
                                        f"raw phone or street address in {suffix}")
                    if with_memory:
                        store = SqliteMemoryStore(root / name / "A.sqlite3")
                        try:
                            episode = store.load_episode_by_session("TEST-SUMMARY")
                            self.assertIn("22 mét vuông", episode.summary_text)
                            self.assertTrue(phone not in episode.summary_text,
                                            "raw CRM phone in the stored summary")
                        finally:
                            store.close()
