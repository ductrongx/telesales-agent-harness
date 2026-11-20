"""W2: a session's summary and outcome are built from structured data when it closes.

Before this, nothing that closed a session passed a summary or an outcome, so episodes closed
with no summary and a journey could never move to "waiting for a decision" or "ordering".
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.memory import MemoryServices, close_session
from ecommerce_callcenter_agent.memory.episode_summary import (
    MAX_SUMMARY_CHARS, MIN_SUMMARY_CHARS, summarize_session,
)
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_journey_runtime import (
    CALL_A, CUSTOMER, Commerce, Script, asks_about, ask,
)

SKU = "SKU-AP-X"


def human(text, turn="t1"):
    return HumanMessage(content=text, additional_kwargs={"turn_id": turn})


def tool(call_id, name, args, data, *, ok=True, turn="t1"):
    payload = {"ok": ok, "data": data} if ok else {"ok": False, "data": None,
                                                    "error": {"code": "boom"}}
    return [AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": args}],
                      additional_kwargs={"turn_id": turn}),
            ToolMessage(content=json.dumps(payload), tool_call_id=call_id,
                        additional_kwargs={"turn_id": turn})]


def quote(call_id="q1", sku=SKU, price=4890000):
    return tool(call_id, "pricing_get_quote", {"sku": sku},
                {"sku": sku, "final_price_vnd": price, "applied_promos": []})


def state(*messages, call_date="2026-10-20"):
    flat = [m for item in messages for m in (item if isinstance(item, list) else [item])]
    return {"messages": flat, "call_date": call_date, "turn_id": "t1", "session_id": "s1"}


class OutcomeTests(unittest.TestCase):
    def test_a_quote_a_deferral_and_a_callback_is_a_call_back(self):
        summary = summarize_session(state(
            human("Cho chị hỏi giá máy lọc"), quote(),
            human("để chị hỏi chồng đã nhé", turn="t2"),
            tool("c1", "schedule_callback", {"callback_at": "2026-10-23T20:00"},
                 {"callback_at": "2026-10-23T20:00"}, turn="t2")))
        self.assertEqual(summary.outcome, EpisodeOutcome.HEN_GOI_LAI)
        for part in ("AirPure X", "4.890.000đ", "hỏi người nhà", "hẹn gọi lại 23/10 20:00"):
            self.assertIn(part, summary.text)
        self.assertTrue(summary.text.startswith("Cuộc 20/10: "))

    def test_a_deferral_alone_is_a_call_back_with_the_softer_reason(self):
        summary = summarize_session(state(human("để chị suy nghĩ thêm nhé")))
        self.assertEqual(summary.outcome, EpisodeOutcome.HEN_GOI_LAI)
        self.assertIn("cân nhắc thêm", summary.text)

    def test_a_created_order_is_a_closed_sale_and_names_the_order(self):
        summary = summarize_session(state(
            human("lên đơn cho chị"), quote(),
            tool("o1", "order_create", {"sku": SKU}, {"order_id": "OD123"})))
        self.assertEqual(summary.outcome, EpisodeOutcome.CHOT_DON)
        self.assertIn("OD123", summary.text)

    def test_an_order_beats_a_handoff_and_a_handoff_beats_a_callback(self):
        both = summarize_session(state(
            tool("o1", "order_create", {}, {"order_id": "OD1"}),
            tool("h1", "handoff_transfer", {}, {"ticket": "T"})))
        self.assertEqual(both.outcome, EpisodeOutcome.CHOT_DON)
        handed = summarize_session(state(
            human("để chị hỏi chồng"), tool("h1", "handoff_transfer", {}, {"ticket": "T"})))
        self.assertEqual(handed.outcome, EpisodeOutcome.CHUYEN_MAY)
        self.assertIn("đã chuyển nhân viên", handed.text)

    def test_declining_is_a_refusal(self):
        summary = summarize_session(state(human("Giá máy này bao nhiêu"), quote(),
                                          human("thôi chị không mua đâu", turn="t2")))
        self.assertEqual(summary.outcome, EpisodeOutcome.TU_CHOI)
        self.assertIn("khách từ chối", summary.text)

    def test_nothing_happening_is_other_with_a_valid_text(self):
        summary = summarize_session(state(human("xin chào")))
        self.assertEqual(summary.outcome, EpisodeOutcome.KHAC)
        self.assertRegex(summary.text, r"^Cuộc \d\d/\d\d: .+\.$")

    def test_every_outcome_makes_a_text_an_episode_will_accept(self):
        """An episode rejects a summary under 20 characters, so closing a bare session used to
        raise. Every shape of session has to clear that floor.
        """
        sessions = (
            state(human("xin chào")),
            state(human("thôi chị không mua đâu")),
            state(human("để chị suy nghĩ thêm")),
            state(tool("h1", "handoff_transfer", {}, {"ticket": "T"})),
            state(tool("o1", "order_create", {}, {"order_id": "1"})),
            state(human("xin chào"), call_date="not-a-date"),
        )
        for session in sessions:
            with self.subTest(outcome=summarize_session(session).outcome):
                text = summarize_session(session).text
                self.assertGreaterEqual(len(text), MIN_SUMMARY_CHARS, text)
                self.assertLessEqual(len(text), 800)

    def test_a_failed_tool_is_not_counted(self):
        summary = summarize_session(state(
            tool("o1", "order_create", {"sku": SKU}, None, ok=False),
            tool("q1", "pricing_get_quote", {"sku": SKU}, None, ok=False)))
        self.assertEqual(summary.outcome, EpisodeOutcome.KHAC)
        self.assertNotIn("AirPure", summary.text)
        self.assertIsNone(summary.facts["order_id"])


class TextTests(unittest.TestCase):
    def test_no_phone_number_reaches_the_text(self):
        summary = summarize_session(state(
            human("Số của chị là 0912345678, địa chỉ 12 Thái Hà"), quote(),
            human("để chị hỏi chồng nhé, gọi lại số 0912345678", turn="t2")))
        self.assertIsNone(re.search(r"\d{9,}", summary.text))
        self.assertNotIn("Thái Hà", summary.text)

    def test_the_text_is_bounded(self):
        many = [tool(f"q{i}", "pricing_get_quote", {"sku": SKU},
                     {"sku": SKU, "final_price_vnd": 1000000 + i}) for i in range(30)]
        self.assertLessEqual(len(summarize_session(state(*many)).text), MAX_SUMMARY_CHARS)

    def test_at_most_two_products_are_named(self):
        skus = ("SKU-AP-X", "SKU-AP-Y", "SKU-XM-4L")
        summary = summarize_session(state(*[quote(f"q{i}", sku) for i, sku in enumerate(skus)]))
        self.assertLessEqual(summary.text.count("AirPure") + summary.text.count("Xiaomi"), 2)

    def test_a_search_with_many_hits_names_no_product(self):
        summary = summarize_session(state(tool(
            "s1", "catalog_search", {"query": "máy lọc"},
            {"items": [{"sku": "A", "name": "Máy một"}, {"sku": "B", "name": "Máy hai"}],
             "total": 2})))
        self.assertNotIn("Máy một", summary.text)


class ClosingTests(unittest.IsolatedAsyncioTestCase):
    """``close_session`` with a real store: the episode and the journey both move."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)

    async def _run_call(self, session):
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime

        runtime = AgentRuntime(
            Script(asks_about(SKU), {"reply": "Dạ vâng, chị cứ trao đổi với nhà ạ."}),
            crm_client=Commerce(), memory=self.services, turn_timeout=60)
        await runtime.run(ask("Chị hỏi máy lọc nhé.", session=session, turn="t0",
                              call_date=CALL_A))
        await runtime.run(ask("Để chị hỏi chồng đã nhé.", session=session, turn="t1",
                              call_date=CALL_A))
        return runtime

    async def test_closing_without_a_summary_builds_one_and_advances_the_journey(self):
        runtime = await self._run_call("call-a")
        runtime.close_session(await runtime.session_state("call-a"))
        episode = self.store.load_episode_by_session("call-a")
        self.assertTrue(episode.summary_text)
        self.assertEqual(str(episode.outcome), "hen_goi_lai")
        journeys = self.services.recall_engine(CALL_A).open_journeys(CUSTOMER, limit=8)
        self.assertEqual(str(journeys[0].status), "waiting_decision")

    async def test_a_bare_session_still_closes(self):
        """The case that broke every evaluation run: nothing to summarise, so the text was
        shorter than the episode allows and the close itself raised."""
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime

        runtime = AgentRuntime(Script(asks_about(SKU)), crm_client=Commerce(),
                               memory=self.services, turn_timeout=60)
        await runtime.run(ask("Chị hỏi máy lọc nhé.", session="call-bare", turn="t0",
                              call_date=CALL_A))
        runtime.close_session(await runtime.session_state("call-bare"))
        episode = self.store.load_episode_by_session("call-bare")
        self.assertEqual(str(episode.status), "closed")
        self.assertGreaterEqual(len(episode.summary_text), MIN_SUMMARY_CHARS)

    async def test_an_explicit_summary_and_outcome_still_win(self):
        runtime = await self._run_call("call-b")
        runtime.close_session(await runtime.session_state("call-b"),
                              summary_text="Tóm tắt do bên gọi đưa.",
                              outcome=EpisodeOutcome.KHAC)
        episode = self.store.load_episode_by_session("call-b")
        self.assertEqual(episode.summary_text, "Tóm tắt do bên gọi đưa.")
        self.assertEqual(str(episode.outcome), "khac")

    async def test_a_summariser_that_fails_does_not_stop_the_close(self):
        from unittest.mock import patch

        runtime = await self._run_call("call-c")
        with patch("ecommerce_callcenter_agent.memory.episode_summary.summarize_session",
                   side_effect=RuntimeError("boom")):
            runtime.close_session(await runtime.session_state("call-c"))
        self.assertEqual(str(self.store.load_episode_by_session("call-c").status), "closed")


if __name__ == "__main__":
    unittest.main()
