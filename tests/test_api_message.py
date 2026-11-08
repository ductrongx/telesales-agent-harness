"""Exercise HTTP contracts through the application lifespan and real harness."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from tempfile import SpooledTemporaryFile
import unittest
from unittest.mock import patch

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services, open_services
from ecommerce_callcenter_agent.api.settings import Settings
from tests.test_harness import ScriptedClient


class ApiMessageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = ScriptedClient("one", "two", "other", "three")
        self.runtime = AgentRuntime(self.client, turn_timeout=120)
        self.closed = False

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(self.runtime)
            finally:
                self.closed = True

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.assertTrue(self.closed)
        self.assertIsNone(self.app.state.services)

    def payload(self, session="a", turn="t1", message="hello"):
        return {"session_id": session, "turn_id": turn, "message": message,
                "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}}

    async def test_sessions_history_replay_conflict_and_business_date(self):
        first = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["reply"], "one")
        self.assertEqual(first.headers["cache-control"], "no-store")
        replay = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(replay.json(), first.json())
        conflict = await self.http.post("/agent/message", json=self.payload(message="changed"))
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["error"]["code"], "turn_conflict")
        other = await self.http.post("/agent/message", json=self.payload("b", "t1", "isolated"))
        self.assertEqual(other.json()["reply"], "two")
        await self.http.post("/agent/message", json=self.payload("a", "t2", "continue"))
        self.assertEqual([m["content"] for m in self.client.histories[-1] if m["role"] != "system"],
                         ["hello", "one", "continue"])
        self.assertEqual((await self.runtime.session_state("a"))["call_date"], "2026-10-20")
        self.assertNotIn("isolated", repr(self.client.histories[-1]))

    async def test_staff_takeover_does_not_replay_previous_ai_reply(self):
        await self.http.post("/agent/message", json=self.payload())
        history = deepcopy(self.client.histories)
        extraction = deepcopy(self.client.extractions)
        await self.runtime.set_owner("a", "staff-demo")
        response = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "staff_owned")
        self.assertIsNone(response.json()["reply"])
        self.assertEqual(self.client.histories, history)
        self.assertEqual(self.client.extractions, extraction)

    async def test_validation_does_not_echo_pii_or_allow_privilege_fields(self):
        for field in ("owner", "identity", "customer_ref", "state", "visibility", "tool_results"):
            with self.subTest(field=field):
                response = await self.http.post("/agent/message", json={**self.payload(), field: "0912345678"})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"error": {"code": "validation_error", "message": "Yêu cầu không hợp lệ."}})
        response = await self.http.post("/agent/message", json={**self.payload(), "identifiers": {"owner": "staff"}})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(await self.runtime.session_state("a"), {})

    async def test_invalid_ids_dates_and_json_do_not_echo_input(self):
        for change in ({"session_id": "0912345678"}, {"turn_id": "private@example.com"},
                       {"call_date": "2026-02-30"}, {"message": " "}):
            response = await self.http.post("/agent/message", json={**self.payload(), **change})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("0912345678", response.text)
            self.assertNotIn("private@example.com", response.text)
        response = await self.http.post("/agent/message", content='{"message":"0912345678"',
                                        headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("0912345678", response.text)

    async def test_runtime_failure_preserves_failed_agent_response_without_provider_details(self):
        self.client.results = iter([RuntimeError("private provider detail 0912345678 key-secret")])
        response = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["status"], "failed")
        self.assertEqual(response.json()["error"]["code"], "execution_error")
        self.assertIsNone(response.json()["reply"])
        self.assertNotIn("key-secret", response.text)
        self.assertNotIn("0912345678", response.text)
        replay = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(replay.json(), response.json())

    async def test_agent_timeout_maps_to_failed_response(self):
        async def stall(**kwargs):
            await asyncio.Event().wait()
        self.client.acompletion = stall
        self.runtime.turn_timeout = 0.01
        response = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["code"], "turn_timeout")
        self.assertIsNone((await self.runtime.session_state("a"))["final_response"])

    async def test_input_and_final_output_use_runtime_masking(self):
        self.client.results = iter(["Liên hệ 0912345678"])
        response = await self.http.post("/agent/message", json=self.payload(message="Số của tôi 0912345678"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("0912345678", response.text)
        self.assertNotIn("0912345678", repr(self.client.histories))
        self.assertNotIn("0912345678", repr(await self.runtime.session_state("a")))

    async def test_audio_unavailable_never_runs_agent_and_closes_spooled_upload(self):
        files = []
        def spool(*args, **kwargs):
            file = SpooledTemporaryFile(*args, **kwargs)
            files.append(file)
            return file
        import json
        with patch("starlette.formparsers.SpooledTemporaryFile", side_effect=spool):
            response = await self.http.post("/perception/audio", files={
                "file": ("../../private-0912345678.wav", b"RIFF-not-a-real-audio", "audio/wav"),
                "metadata": (None, json.dumps({k: v for k, v in self.payload().items()
                                               if k in {"session_id", "turn_id", "channel", "call_date"}})),
            })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "audio_pipeline_unavailable")
        self.assertNotIn("0912345678", response.text)
        self.assertTrue(all(file.closed for file in files))
        self.assertEqual(await self.runtime.session_state("a"), {})
        self.assertEqual(self.client.histories, [])
        self.assertEqual(self.client.extractions, [])

    async def test_audio_metadata_and_missing_file_are_safe_validation_errors(self):
        response = await self.http.post("/perception/audio", files={"metadata": (None, "{}")})
        self.assertEqual(response.status_code, 422)
        response = await self.http.post("/perception/audio", files={
            "file": ("test.wav", b"data"), "metadata": (None, '{"owner":"0912345678"}')})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("0912345678", response.text)

    async def test_actual_body_limits_apply_without_content_length(self):
        self.app.state.settings.json_max_bytes = 128
        self.app.state.settings.upload_max_bytes = 64
        async def oversized():
            yield b"a" * 80
            yield b"b" * 80
        response = await self.http.post("/agent/message", content=oversized(),
                                        headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(await self.runtime.session_state("a"), {})
        response = await self.http.post("/perception/audio", files={
            "file": ("test.wav", b"a" * 512), "metadata": (None, "{}")})
        self.assertEqual(response.status_code, 413)

    async def test_file_size_limit_closes_upload_after_multipart_parsing(self):
        import json
        self.app.state.settings.upload_max_bytes = 4
        uploads = []
        def spool(*args, **kwargs):
            file = SpooledTemporaryFile(*args, **kwargs)
            uploads.append(file)
            return file
        metadata = {k: v for k, v in self.payload().items()
                    if k in {"session_id", "turn_id", "channel", "call_date"}}
        with patch("starlette.formparsers.SpooledTemporaryFile", side_effect=spool):
            response = await self.http.post("/perception/audio", files={
                "file": ("test.wav", b"12345"), "metadata": (None, json.dumps(metadata))})
        self.assertEqual(response.status_code, 413)
        self.assertTrue(all(file.closed for file in uploads))

    async def test_http_boundary_disables_inherited_tracing(self):
        from langsmith import tracing_context
        from langsmith.run_helpers import get_tracing_context
        enabled = []
        original = self.client.acompletion
        async def capture(**kwargs):
            enabled.append(get_tracing_context().get("enabled"))
            return await original(**kwargs)
        self.client.acompletion = capture
        with tracing_context(enabled=True):
            response = await self.http.post("/agent/message", json=self.payload())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(enabled, [False, False])

    async def test_cancelled_body_never_creates_temporary_upload(self):
        async def cancelled():
            yield b"partial multipart"
            raise asyncio.CancelledError()
        with patch("starlette.formparsers.SpooledTemporaryFile") as spool:
            with self.assertRaises(asyncio.CancelledError):
                await self.http.post("/perception/audio", content=cancelled(),
                                     headers={"Content-Type": "multipart/form-data; boundary=test"})
        spool.assert_not_called()
        self.assertEqual(await self.runtime.session_state("a"), {})

    async def test_openapi_advertises_real_contracts_and_audio_unavailability(self):
        response = await self.http.get("/openapi.json")
        paths = response.json()["paths"]
        self.assertIn("application/json", paths["/agent/message"]["post"]["requestBody"]["content"])
        self.assertIn("multipart/form-data", paths["/perception/audio"]["post"]["requestBody"]["content"])
        self.assertIn("503", paths["/perception/audio"]["post"]["responses"])
        self.assertNotIn("200", paths["/perception/audio"]["post"]["responses"])


class ApiLifespanTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_mcp_discovery_closes_connected_transport(self):
        class BrokenMCP:
            connected = False
            closed = False
            async def __aenter__(self):
                self.connected = True
                raise RuntimeError("provider-private-secret")
            async def aclose(self):
                self.connected = False
                self.closed = True
        crm = BrokenMCP()
        with patch("ecommerce_callcenter_agent.api.services.LLMClient"), \
             patch("ecommerce_callcenter_agent.api.services.CommerceMCPClient.from_config", return_value=crm):
            app = create_app(Settings())
            with self.assertRaisesRegex(RuntimeError, "Không thể khởi tạo") as error:
                async with app.router.lifespan_context(app):
                    self.fail("Startup must fail")
        self.assertTrue(crm.closed)
        self.assertFalse(crm.connected)
        self.assertNotIn("provider-private-secret", str(error.exception))
        self.assertIsNone(app.state.services)
