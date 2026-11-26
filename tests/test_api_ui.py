"""The bundled operator UI is served by the same app, on the same origin, as the API."""
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import UI_DIRECTORY, create_app, mount_ui
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.test_harness import ScriptedClient


class ApiUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        store.migrate()
        self.store = store
        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=runtime, chat=ChatService(store, runtime))
            finally:
                store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def test_the_shell_answers_every_spa_route_so_deep_links_survive_a_refresh(self):
        self.assertTrue(self.app.state.ui_mounted)
        for path in ("/", "/chat", "/chat/8f3a91c4-0000-4000-8000-000000000001",
                     "/workspace", "/workspace/queue", "/workspace/knowledge/documents"):
            with self.subTest(path=path):
                response = await self.http.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.headers["content-type"].startswith("text/html"))
                self.assertIn('<div id="app"', response.text)

    async def test_assets_are_served_from_one_root_and_missing_files_are_not_html(self):
        for path, expected_type in (("/assets/app.js", "javascript"),
                                    ("/assets/styles.css", "text/css"),
                                    ("/assets/demo.js", "javascript")):
            with self.subTest(path=path):
                response = await self.http.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(expected_type, response.headers["content-type"])
        # A nested asset request must 404 rather than return the HTML shell: a browser would
        # otherwise parse a document as a stylesheet or a script and fail without a message.
        for path in ("/workspace/assets/styles.css", "/chat/x/app.js", "/favicon.ico"):
            with self.subTest(path=path):
                response = await self.http.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("text/html", response.headers["content-type"])

    async def test_serving_the_ui_adds_no_operation_to_the_api_contract(self):
        schema = (await self.http.get("/openapi.json")).json()
        self.assertNotIn("/", schema["paths"])
        self.assertFalse([path for path in schema["paths"] if path.startswith(("/assets", "/workspace/{", "/chat/{"))])
        operations = [(path, method) for path, item in schema["paths"].items()
                      for method in item if method in ("get", "post", "put", "patch", "delete")]
        # 20 nghiệp vụ ban đầu + 5 route /policy (4 đọc + 1 ghi) + 3 route /skills (2 đọc + 1 ghi)
        # + 10 route /voice (tạo, liệt kê, SSE, utterance, hangup, offer, takeover, staff/say,
        # staff/offer, release). Con số cố định ở đây để một route mới lọt vào schema sẽ bị phát hiện.
        # 38 + 3 route sổ lịch gọi lại (/staff/callbacks, /{id}, /{id}/outcome)
        # + 6 route C.5 vòng phản hồi (feedback: list/create/status, gaps: list/detail/resolve)
        # + 8 route C.5 ví dụ/bài học/kịch bản (exemplars, releases, lessons: list/detail/promote,
        #   skills review, experiments: list/create/detail/results).
        self.assertEqual(len(operations), 57)

    async def test_business_routes_keep_priority_over_the_shell(self):
        response = await self.http.get("/conversations?limit=1")
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/json", response.headers["content-type"])

    async def test_improvement_status_uses_configured_reviewer_not_os_username(self):
        self.app.state.settings = Settings(default_reviewer="reviewer-configured")
        response = await self.http.get("/improvement/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["default_reviewer"], "reviewer-configured")
        self.assertNotIn("Admin", body["default_reviewer"])

    async def test_improvement_status_has_safe_empty_reviewer_when_unconfigured(self):
        self.app.state.settings = Settings()
        response = await self.http.get("/improvement/status")
        self.assertEqual(response.json()["default_reviewer"], "")

    async def test_chat_and_workspace_receive_readable_message_and_preview(self):
        conversation = self.store.create_conversation(
            channel="web_chat", call_date="2026-11-24", identifiers={})
        conversation_id = conversation["id"]
        self.store.begin_message(
            conversation_id, client_message_id="m1", sender_type="customer",
            sender_id=conversation_id,
            content="sđt 0912345678; địa chỉ: 12 Lê Lợi Q1; cũ [[PHONE_1]]")
        messages = (await self.http.get(f"/conversations/{conversation_id}/messages")).json()
        conversations = (await self.http.get("/conversations")).json()
        message = messages["messages"][0]["content"]
        preview = conversations["conversations"][0]["last_message"]["content"]
        # Khung chat hiện đúng câu khách đã gõ; hộp thư là màn nhiều khách nên vẫn che.
        self.assertIn("0912345678", message)
        self.assertIn("******5678", preview)
        for content in (message, preview):
            self.assertIn("12 Lê Lợi Q1", content)
            self.assertIn("[thông tin đã ẩn]", content)
            self.assertNotIn("[[PHONE_1]]", content)

    def test_a_deployment_without_the_frontend_directory_mounts_nothing(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertFalse(mount_ui(self.app, Path(empty)))

    def test_the_shipped_frontend_is_where_the_app_looks_for_it(self):
        self.assertTrue((UI_DIRECTORY / "index.html").is_file())
        self.assertTrue((UI_DIRECTORY / "assets" / "app.js").is_file())
