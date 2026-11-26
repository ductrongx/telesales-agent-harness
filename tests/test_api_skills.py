"""The skills routes only read: SKILL.md files and the registry are never written to."""
from contextlib import asynccontextmanager
import hashlib
from pathlib import Path
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.selector import STAGE_SKILL_ORDER
from tests.test_harness import ScriptedClient

SKILLS_DIR = Path(registry.__file__).resolve().parent


class ApiSkillsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.before = self._fingerprint()
        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=runtime)

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        self.assertEqual(self._fingerprint(), self.before, "a skill file changed")
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)

    @staticmethod
    def _fingerprint():
        return {path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(SKILLS_DIR.rglob("SKILL.md"))}

    async def test_every_allow_listed_skill_is_listed_and_loadable(self):
        body = (await self.http.get("/skills")).json()
        self.assertEqual(body["total"], len(registry.ALLOWED))
        self.assertEqual(body["total"], 9)
        self.assertEqual([s["skill_id"] for s in body["skills"]], list(registry.ALLOWED))
        self.assertEqual(body["loadable"], 9)
        self.assertEqual(body["missing"], [])
        self.assertEqual(body["stage_order"], list(STAGE_SKILL_ORDER))
        self.assertTrue(all(s["registered"] for s in body["skills"]))

    async def test_listing_reports_measured_facts_not_guesses(self):
        body = (await self.http.get("/skills")).json()
        serialized = httpx.Response(200, json=body).text
        self.assertNotIn(SKILLS_DIR.resolve().as_posix(), serialized)
        self.assertEqual(body["root"], "skills")
        for item in body["skills"]:
            with self.subTest(skill=item["skill_id"]):
                path = SKILLS_DIR / item["skill_id"] / "SKILL.md"
                raw = path.read_bytes()
                self.assertEqual(item["size_bytes"], len(raw))
                self.assertEqual(item["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertTrue(item["has_frontmatter"])
                self.assertEqual(item["source"], "repository")
                self.assertEqual(item["path"], f"{item['skill_id']}/SKILL.md")
                expected = (STAGE_SKILL_ORDER.index(item["skill_id"]) + 1
                            if item["skill_id"] in STAGE_SKILL_ORDER else None)
                self.assertEqual(item["stage_priority"], expected)

    async def test_listing_does_not_expose_server_path_from_registry_errors(self):
        with tempfile.TemporaryDirectory(prefix="Admin-skills-") as temp:
            root = Path(temp)
            (root / "handoff").mkdir()
            (root / "handoff" / "SKILL.md").write_text("invalid skill", encoding="utf-8")
            self.app.state.settings = Settings(skills_dir=root)
            try:
                response = await self.http.get("/skills")
            finally:
                self.app.state.settings = Settings()
        serialized = response.text
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(str(root), serialized)
        self.assertNotIn("Admin", serialized)
        handoff = next(skill for skill in response.json()["skills"] if skill["skill_id"] == "handoff")
        self.assertEqual(handoff["load_error"], "Skill không hợp lệ theo registry.")

    async def test_detail_returns_the_file_byte_for_byte(self):
        for skill_id in ("handoff", "order-completion"):
            with self.subTest(skill=skill_id):
                body = (await self.http.get("/skills/" + skill_id)).json()
                raw = (SKILLS_DIR / skill_id / "SKILL.md").read_bytes()
                self.assertEqual(body["content"], raw.decode("utf-8"))
                self.assertEqual(body["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(body["digest_version"], registry.load()[skill_id].version)
                self.assertEqual(body["description"], registry.load()[skill_id].description)

    async def test_an_unknown_skill_is_404_and_a_bad_id_is_422(self):
        self.assertEqual((await self.http.get("/skills/khong-co")).status_code, 404)
        # Tên thư mục có thật trong package nhưng không phải skill.
        self.assertEqual((await self.http.get("/skills/registry")).status_code, 404)
        for bad in ("HANDOFF", "handoff/../../main", "han_doff"):
            with self.subTest(skill=bad):
                self.assertIn((await self.http.get("/skills/" + bad)).status_code, (404, 422))
        # "/skills/.." bị chính client thu gọn thành "/" trước khi gửi đi, nên nó rơi vào trang
        # giao diện chứ không chạm tới router skills. Khoá lại để chắc không tệp nào lọt ra.
        collapsed = await self.http.get("/skills/..")
        self.assertNotIn("name: handoff", collapsed.text)
        self.assertNotIn("SKILL.md", collapsed.text)

    async def test_a_crafted_id_cannot_read_a_file_outside_the_skills_directory(self):
        for attempt in ("..%2F..%2Fmain", "%2Fetc%2Fpasswd", "handoff%2F..%2F..%2Fapi%2Fapp"):
            with self.subTest(attempt=attempt):
                response = await self.http.get("/skills/" + attempt)
                self.assertIn(response.status_code, (404, 422))
                self.assertNotIn("FastAPI", response.text)

    async def test_only_the_documented_write_verb_exists(self):
        """Route đọc chỉ có GET.

        POST /skills là tính năng thêm Skill do chủ dự án bổ sung (ghi SKILL.md mới, không đụng
        registry). Nó được liệt kê riêng để test không âm thầm cho qua một write verb nào khác.
        """
        schema = (await self.http.get("/openapi.json")).json()
        skill_paths = {p: item for p, item in schema["paths"].items() if p.startswith("/skills")}
        self.assertEqual(set(skill_paths), {"/skills", "/skills/{skill_id}"})
        allowed_writes = {"/skills": {"post"}}
        for path, item in skill_paths.items():
            with self.subTest(path=path):
                self.assertEqual(set(item) - {"get"}, allowed_writes.get(path, set()), path)

    async def test_no_write_verb_touches_an_existing_skill(self):
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                response = await getattr(self.http, method)("/skills/handoff")
                self.assertEqual(response.status_code, 405)
        for method in ("put", "patch", "delete"):
            with self.subTest(method=method, path="/skills"):
                self.assertEqual((await getattr(self.http, method)("/skills")).status_code, 405)

    async def test_a_missing_skill_file_is_reported_without_touching_the_others(self):
        """A directory listed in ALLOWED but empty is reported, not invented."""
        import tempfile
        with tempfile.TemporaryDirectory() as empty:
            root = Path(empty)
            (root / "handoff").mkdir()
            (root / "handoff" / "SKILL.md").write_bytes(
                (SKILLS_DIR / "handoff" / "SKILL.md").read_bytes())
            self.app.state.settings = Settings(skills_dir=root)
            try:
                body = (await self.http.get("/skills")).json()
            finally:
                self.app.state.settings = Settings()
        self.assertEqual(body["total"], 9)
        self.assertEqual(body["loadable"], 1)
        self.assertEqual(len(body["missing"]), 8)
        handoff = next(s for s in body["skills"] if s["skill_id"] == "handoff")
        self.assertTrue(handoff["exists"])
        absent = next(s for s in body["skills"] if s["skill_id"] == "product-advice")
        self.assertFalse(absent["exists"])
        self.assertEqual(absent["sha256"], "")
        self.assertIsNotNone(absent["load_error"])
        self.assertTrue(absent["registered"])


NEW_SKILL = """---
name: thu-nghiem-kiem-thu
description: Dùng khi cần kiểm thử luồng thêm Skill; không phải quy trình nghiệp vụ thật.
---

# Thử nghiệm

## Steps
1. Không làm gì cả.
"""


class ApiSkillsWriteTests(unittest.IsolatedAsyncioTestCase):
    """POST /skills ghi tệp thật, nên test chạy trên thư mục tạm.

    Thư mục skills thật của repo được chụp hash trước và sau mỗi test: nếu endpoint ghi nhầm
    vào `src/ecommerce_callcenter_agent/skills/`, test sẽ đỏ.
    """

    async def asyncSetUp(self):
        self.real_before = ApiSkillsTests._fingerprint()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "handoff").mkdir()
        (self.root / "handoff" / "SKILL.md").write_bytes(
            (SKILLS_DIR / "handoff" / "SKILL.md").read_bytes())

        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=runtime)

        self.app = create_app(Settings(skills_dir=self.root), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        self.assertEqual(ApiSkillsTests._fingerprint(), self.real_before,
                         "thư mục skills thật của repo đã bị thay đổi")
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def test_a_new_skill_is_written_inside_the_configured_directory_only(self):
        response = await self.http.post("/skills", json={"content": NEW_SKILL})
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["skill_id"], "thu-nghiem-kiem-thu")
        # Chưa nằm trong registry.ALLOWED nên agent không tự dùng; API nói đúng điều đó.
        self.assertFalse(body["registered"])
        written = self.root / "thu-nghiem-kiem-thu" / "SKILL.md"
        self.assertTrue(written.is_file())
        self.assertEqual(written.read_bytes().decode("utf-8"), NEW_SKILL)
        self.assertFalse((SKILLS_DIR / "thu-nghiem-kiem-thu").exists())

    async def test_a_new_skill_is_listed_but_marked_as_not_registered(self):
        """Thấy được trên UI, nhưng phải nói rõ agent chưa dùng.

        Thư mục mới không nằm trong ``registry.ALLOWED`` nên skill loader không nạp nó; danh
        sách và route chi tiết đều cho phép kiểm tra, kèm lý do chưa được đăng ký.
        """
        self.assertEqual((await self.http.post("/skills", json={"content": NEW_SKILL})).status_code, 201)
        listing = (await self.http.get("/skills")).json()
        self.assertEqual(listing["total"], len(registry.ALLOWED) + 1)
        item = next(s for s in listing["skills"] if s["skill_id"] == "thu-nghiem-kiem-thu")
        self.assertFalse(item["loadable"])
        self.assertIn("Chưa đăng ký", item["load_error"])
        self.assertFalse(item["registered"])
        self.assertTrue(item["exists"])
        self.assertIsNone(item["stage_priority"])
        self.assertNotIn("thu-nghiem-kiem-thu", registry.ALLOWED)
        detail = await self.http.get("/skills/thu-nghiem-kiem-thu")
        self.assertEqual(detail.status_code, 200)
        self.assertFalse(detail.json()["loadable"])
        self.assertIn("Chưa đăng ký", detail.json()["load_error"])
        self.assertFalse(detail.json()["registered"])

    async def test_an_existing_skill_cannot_be_overwritten(self):
        clash = NEW_SKILL.replace("thu-nghiem-kiem-thu", "handoff")
        before = (self.root / "handoff" / "SKILL.md").read_bytes()
        response = await self.http.post("/skills", json={"content": clash})
        self.assertEqual(response.status_code, 409)
        self.assertEqual((self.root / "handoff" / "SKILL.md").read_bytes(), before)

    async def test_content_without_valid_frontmatter_is_refused(self):
        for content in ("# Không có frontmatter", "---\nname: Khong Hop Le\n---\n\nNội dung.\n",
                        "---\nname: thieu-mo-ta\n---\n\nNội dung.\n"):
            with self.subTest(content=content[:24]):
                response = await self.http.post("/skills", json={"content": content})
                self.assertEqual(response.status_code, 422)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["handoff"])
