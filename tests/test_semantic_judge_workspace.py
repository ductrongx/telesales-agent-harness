"""Judge feedback shows up on the existing Bài học & Cải tiến page, with no UI change.

The page reads ``/improvement/feedback``, ``/improvement/gaps`` and ``/improvement/lessons``.
Because the judge publishes through the same store those endpoints read, the work for the
workspace is to verify -- not to build. These tests go through the real FastAPI app.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.improvement import judge_feedback as JF
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from tests.test_harness import ScriptedClient
from tests.test_semantic_judge_feedback import MANIFEST, finding


class WorkspaceVisibilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.scenarios = root / "dev_scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "DEV-01.json").write_text(
            json.dumps({"scenario_id": "DEV-01", "calls": {"call_1": {}}}),
            encoding="utf-8")
        improvement_db = root / "improvement.sqlite3"
        with ImprovementStore(improvement_db) as store:
            store.migrate()
            JF.publish_findings(
                store,
                [finding("knowledge_gap"),
                 finding("memory_retrieval", finding_id="sjf_mem", criterion_id="J02"),
                 finding("simulator_defect", finding_id="sjf_sim", criterion_id="J10")],
                run_manifest=MANIFEST, scenarios_dir=self.scenarios)

        chat = ChatStore(root / "chat.sqlite3")
        chat.migrate()
        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=runtime, chat=ChatService(chat, runtime))
            finally:
                chat.close()

        self.app = create_app(Settings(improvement_db=improvement_db),
                              service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def test_the_feedback_list_shows_what_the_judge_published(self):
        response = await self.http.get("/improvement/feedback?limit=50")
        self.assertEqual(response.status_code, 200)
        rows = response.json()["feedback"]
        self.assertEqual(len(rows), 2)  # the simulator defect was never published
        self.assertTrue(all(row["source_type"] == "system" for row in rows))
        self.assertTrue(all(row["reporter_id"] == JF.REPORTER for row in rows))
        self.assertTrue(all(row["status"] in ("pending", "linked") for row in rows))

    async def test_a_reviewer_can_see_where_a_judge_finding_came_from(self):
        rows = (await self.http.get("/improvement/feedback?limit=50")).json()["feedback"]
        provenance = rows[0]["payload"]["judge_provenance"]
        for key in ("finding_id", "criterion_id", "evidence_refs", "journey_id",
                    "judge_model", "rubric_version"):
            self.assertIn(key, provenance)

    async def test_the_knowledge_gap_page_shows_the_gap_the_judge_opened(self):
        gaps = (await self.http.get("/improvement/gaps?status=open")).json()["gaps"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["status"], "open")

    async def test_the_reflection_page_shows_the_lesson_and_nothing_is_promoted(self):
        lessons = (await self.http.get("/improvement/lessons")).json()["lessons"]
        self.assertEqual(len(lessons), 1)
        self.assertEqual(lessons[0]["status"], "open")
        status = (await self.http.get("/improvement/status")).json()
        self.assertIsNone(status.get("active_release_id"))

    async def test_a_simulator_defect_is_nowhere_in_the_learning_pages(self):
        feedback = (await self.http.get("/improvement/feedback?limit=50")).json()
        blob = json.dumps(feedback, ensure_ascii=False)
        self.assertNotIn("simulator_defect", blob)
        gaps = (await self.http.get("/improvement/gaps")).json()["gaps"]
        self.assertNotIn("simulator", json.dumps(gaps, ensure_ascii=False))

    async def test_promotion_still_needs_a_person_and_a_passing_review(self):
        lessons = (await self.http.get("/improvement/lessons")).json()["lessons"]
        response = await self.http.post(
            f"/improvement/lessons/{lessons[0]['id']}/promote")
        # One occurrence is not generalisable yet: C.5 refuses, which is the point.
        self.assertIn(response.status_code, (200, 409))
        if response.status_code == 409:
            self.assertIn("generalisable", response.text)
        else:
            self.assertEqual(response.json()["skill"]["status"], "candidate")


if __name__ == "__main__":
    unittest.main()
