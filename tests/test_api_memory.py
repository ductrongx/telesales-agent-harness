"""Optional API memory survives app lifespans without persisting graph sessions."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_acceptance import Speaking


ROOT = Path(__file__).resolve().parents[1]


def payload(session, message, call_date="2026-10-15"):
    customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
    phone = next(row["phone"] for row in customers if row["customer_id"] == "C001")
    return {"session_id": session, "turn_id": "t1", "message": message,
            "channel": "hotline", "call_date": call_date, "identifiers": {"phone": phone}}


class ApiMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_staff_context_uses_verified_customer_not_brief_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(chat_db=Path(directory) / "chat.sqlite3",
                                memory_db=Path(directory) / "memory.sqlite3", agent_timeout=30)
            model = Speaking("Dạ em ghi nhận phòng 37 mét vuông.", entity={
                "name": "room_area_m2", "value": 37, "source_text": "phòng em 37 mét vuông"})
            with patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=model):
                app = create_app(settings)
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://api") as http:
                        created = await http.post("/conversations", json={
                            "channel": "hotline", "call_date": "2026-10-15",
                            "identifiers": payload("unused", "unused")["identifiers"]})
                        conversation_id = created.json()["conversation"]["id"]
                        sent = await http.post(f"/conversations/{conversation_id}/messages", json={
                            "client_message_id": "context-origin", "content": "phòng em 37 mét vuông"})
                        self.assertEqual(sent.status_code, 200)
                        # An explicit producer input; it must not select a different
                        # customer's memory even when a brief names that customer.
                        await app.state.services.runtime.graph.aupdate_state(
                            {"configurable": {"thread_id": conversation_id}}, {
                                "handoff_status": "queued", "handoff_turn_id": "context-origin",
                                "handoff_ticket_id": "HT-context",
                                "handoff_brief": {"customer_id": "C002",
                                                  "conversation_summary": "Staff requested."},
                            }, as_node="orchestrator")
                        context = (await http.get(
                            f"/staff/conversations/{conversation_id}/context")).json()
                        self.assertEqual(context["identity"]["customer_ref"], "C001")
                        self.assertEqual(context["memory"]["status"], "available")
                        self.assertEqual(
                            context["memory"]["data"]["profile"]["data"]["room_area_m2"]["value"], 37)

            with patch("ecommerce_callcenter_agent.api.services.LLMClient",
                       return_value=Speaking("must not run")):
                app = create_app(settings)
                async with app.router.lifespan_context(app):
                    self.assertEqual(await app.state.services.runtime.session_state(conversation_id), {})
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://api") as http:
                        context = (await http.get(
                            f"/staff/conversations/{conversation_id}/context")).json()
                        self.assertEqual(context["identity"]["customer_ref"], "C001")
                        self.assertEqual(context["handoff"]["external_ticket_id"], "HT-context")
                        self.assertEqual(
                            context["memory"]["data"]["profile"]["data"]["room_area_m2"]["value"], 37)

    async def test_memory_survives_restart_but_graph_history_does_not_and_baseline_stays_off(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(memory_db=Path(directory) / "nested/memory.sqlite3", agent_timeout=30)
            first_model = Speaking("Dạ em ghi nhận phòng 37 mét vuông.", entity={
                "name": "room_area_m2", "value": 37, "source_text": "phòng em 37 mét vuông"})
            with patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=first_model):
                app = create_app(settings)
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as http:
                        response = await http.post("/agent/message", json=payload("first-call", "phòng em 37 mét vuông"))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["identity_status"], "resolved")
                    store = app.state.services.runtime.context.memory.store
            with self.assertRaises(sqlite3.ProgrammingError):
                store.schema_version()

            second_model = Speaking("Dạ vẫn phòng 37 mét vuông đúng không ạ?")
            with patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=second_model):
                app = create_app(settings)
                async with app.router.lifespan_context(app):
                    runtime = app.state.services.runtime
                    self.assertEqual(await runtime.session_state("first-call"), {})
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as http:
                        response = await http.post("/agent/message", json=payload("second-call", "em gọi lại", "2026-10-18"))
                    self.assertEqual(response.status_code, 200)
                    state = await runtime.session_state("second-call")
                    self.assertEqual(state["retrieval_context"]["profile"]["data"]["room_area_m2"]["value"], 37)
                    self.assertIn("room_area_m2", " ".join(second_model.seen_prompts))

            # A configured file is not a global implicit default: baseline must not read it.
            with patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=Speaking("Dạ em xin nghe.")):
                app = create_app(Settings(agent_timeout=30))
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as http:
                        response = await http.post("/agent/message", json=payload("baseline-call", "em gọi lại", "2026-10-18"))
                    self.assertEqual(response.status_code, 200)
                    state = await app.state.services.runtime.session_state("baseline-call")
                    self.assertNotIn("room_area_m2", state["retrieval_context"]["profile"]["data"])

    async def test_migration_failure_closes_store_and_does_not_start_app(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "newer.sqlite3"
            # Simulate a database written by a newer build; do not silently fall back to no-memory.
            with SqliteMemoryStore(path) as store:
                store.migrate()
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute("UPDATE schema_migrations SET version = 999 WHERE version = (SELECT max(version) FROM schema_migrations)")
            opened = []
            def open_store(*args, **kwargs):
                store = SqliteMemoryStore(*args, **kwargs)
                opened.append(store)
                return store
            with patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=Speaking()), \
                 patch("ecommerce_callcenter_agent.memory.sqlite_store.SqliteMemoryStore", side_effect=open_store):
                app = create_app(Settings(memory_db=path))
                with self.assertRaises(RuntimeError):
                    async with app.router.lifespan_context(app):
                        self.fail("Unsupported database must prevent startup")
            self.assertIsNone(app.state.services)
            for store in opened:
                with self.assertRaises(sqlite3.ProgrammingError):
                    store.schema_version()

    async def test_configured_semantic_memory_is_used_by_api_calls_after_worker_sync(self):
        from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
        from tests.memory.e2e.test_s4_three_session_supersede import RecordingGateway

        gateway = RecordingGateway()
        model = Speaking("Dạ em ghi nhận phòng 37 mét vuông.", entity={
            "name": "room_area_m2", "value": 37, "source_text": "phòng em 37 mét vuông"})
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict("os.environ", {"SUDO_MEM0_RUNTIME": "1",
                                          "SUDO_MEM0_TRANSPORT": "local"}), \
                patch("ecommerce_callcenter_agent.memory.mem0_gateway.LocalMem0Gateway.open",
                      return_value=gateway), \
                patch("ecommerce_callcenter_agent.api.services.LLMClient", return_value=model):
            app = create_app(Settings(memory_db=Path(directory) / "memory.sqlite3",
                                      agent_timeout=30))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://api") as http:
                    first = await http.post("/agent/message", json=payload(
                        "semantic-first", "phòng em 37 mét vuông"))
                    self.assertEqual(first.status_code, 200)
                    services = app.state.services.runtime.context.memory
                    worker = BatchWorker(services.semantic_queue, gateway)
                    worker.drain()
                    second = await http.post("/agent/message", json=payload(
                        "semantic-second", "chị gọi lại", "2026-10-18"))
                    self.assertEqual(second.status_code, 200)
                state = await app.state.services.runtime.session_state("semantic-second")
                self.assertTrue(any("37" in item["text"]
                                    for item in state["call_brief"]["recalled"]))
