"""Release acceptance for the memory subsystem at M1 scope.

These are not more unit tests. Each one is an acceptance item someone would otherwise have to
demonstrate by hand at a review, written so it can be re-run:

* **A1** — a fact learnt in one call is used in the next, across a **runtime restart**. The
  graph's checkpointer is in-memory, so a new runtime starts with no conversation state at
  all; anything the second call knows came from the store and nowhere else.
* **A2** — two customers who share a phone number do not share memory. Run against the real
  BTC seed over the real MCP server, because the point is what the actual resolver does with
  the actual fixture, not what a stub was told to return.
* **A3** — the baseline cannot reach history even when the store is full of it.

The phone number for A2 is read from the dataset at runtime and never written into this file.
``tests/test_evidence_sanitation.py`` scans the tree for real CRM identifiers, and a test that
hard-coded one would be the leak it is testing against.
"""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.request import DATA_BLOCK_HEADER
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[3]
SEED = ROOT / "dataset" / "btc" / "catalog" / "crm_seed.json"
CUSTOMER = "C001"
PHONE = "0901234567"
CALL_1 = "2026-10-15"
CALL_2 = "2026-10-18"


def shared_phone() -> tuple[str, list[str]]:
    """The one phone number the BTC seed gives to two customers, read from the seed.

    Returned rather than written down, so this file holds no real identifier. If the seed
    ever stops containing a shared number, the test skips and says so instead of passing
    vacuously.
    """
    document = json.loads(SEED.read_text(encoding="utf-8"))
    rows = document if isinstance(document, list) else next(
        value for value in document.values() if isinstance(value, list))
    by_phone: dict[str, list[str]] = {}
    for row in rows:
        if row.get("phone"):
            by_phone.setdefault(row["phone"], []).append(row["customer_id"])
    for phone, ids in by_phone.items():
        if len(ids) > 1:
            return phone, sorted(ids)
    raise unittest.SkipTest("the seed no longer contains a shared phone number")


class Speaking:
    """A scripted model that reports one entity and answers in Vietnamese.

    Scripted because the acceptance question is whether the *system* carries a value across a
    restart. A sampled model would make two runs two different conversations and the result
    would say something about the sampler instead.
    """

    def __init__(self, *replies, entity=None):
        self.replies = list(replies)
        self.entity = entity
        self.seen_prompts: list[str] = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            found = []
            if self.entity and self.entity["source_text"] in payload["text"]:
                found = [dict(self.entity, source_turn_id=payload["turn_id"])]
            return ModelResponse(choices=[{"message": {"role": "assistant",
                "content": json.dumps({"intent": "tu_van", "entities": found,
                                        "uncertainties": []})}}])
        self.seen_prompts.append(json.dumps(messages, ensure_ascii=False))
        reply = self.replies.pop(0) if self.replies else "Dạ em đã ghi nhận ạ."
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": reply}}])


class StubCRM:
    def __init__(self, customer_id=CUSTOMER, phone=PHONE):
        self.customer_id, self.phone = customer_id, phone

    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        return SimpleNamespace(ok=True, data={
            "found": True, "customer_id": self.customer_id,
            "customer": {"customer_id": self.customer_id, "name": "Khách A",
                         "phone": self.phone},
            "sessions": []})


class AcceptanceBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "memory.sqlite3"
        policy = patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       new=lambda *args, **kwargs: SearchResult("no_result"))
        policy.start()
        self.addCleanup(policy.stop)

    def open_services(self) -> MemoryServices:
        store = SqliteMemoryStore(self.db)
        self.addCleanup(store.close)
        store.migrate()
        return MemoryServices(store=store)


class A1RestartTests(AcceptanceBase):
    """A1 — memory outlives the process that wrote it."""

    AREA_ENTITY = {"name": "room_area_m2", "value": 22,
                   "source_text": "phòng em 22 mét vuông"}

    async def first_call(self) -> None:
        services = self.open_services()
        client = Speaking("Dạ phòng 22m2 em gợi ý bản 1HP ạ.", entity=self.AREA_ENTITY)
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=services,
                               turn_timeout=30)
        response = await runtime.run(AgentRequest(
            session_id="call-A", turn_id="A1", message="phòng em 22 mét vuông",
            channel="hotline", call_date=CALL_1, identifiers={"phone": PHONE}))
        self.assertEqual(response.status, "completed")
        runtime.close_session(
            await runtime.session_state("call-A"),
            summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, hẹn gọi lại sau.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        # Everything this process held goes away with it.
        services.store.close()

    async def test_the_second_call_knows_what_the_first_one_learnt(self):
        await self.first_call()

        services = self.open_services()
        self.addCleanup(services.store.close)
        client = Speaking("Dạ vẫn phòng 22 mét vuông của chị đúng không ạ?")
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=services,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="call-B", turn_id="B1", message="chị gọi lại về hôm trước",
            channel="hotline", call_date=CALL_2, identifiers={"phone": PHONE}))

        state = await runtime.session_state("call-B")
        profile = state["retrieval_context"]["profile"]
        self.assertEqual(profile["data"]["room_area_m2"]["value"], 22)
        self.assertIn("room_area_m2", profile["must_not_ask"])

    async def test_the_new_runtime_starts_with_no_conversation_state(self):
        """What makes A1 meaningful: the second call cannot be remembering the first."""
        await self.first_call()

        services = self.open_services()
        self.addCleanup(services.store.close)
        runtime = AgentRuntime(Speaking("Dạ em xin nghe ạ."), crm_client=StubCRM(),
                               memory=services, turn_timeout=30)
        self.assertEqual(await runtime.session_state("call-A"), {})

    async def test_the_brief_presents_the_earlier_call_as_history(self):
        await self.first_call()
        services = self.open_services()
        self.addCleanup(services.store.close)
        brief = services.recall_engine(CALL_2).call_brief(
            customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertTrue(brief["is_returning"])
        self.assertEqual(brief["n_previous_sessions"], 1)
        self.assertEqual(brief["last_session"]["session_id"], "call-A")
        self.assertEqual(brief["last_session"]["outcome"], "hen_goi_lai")
        self.assertIn("room_area_m2", brief["must_not_ask"])

    async def test_the_remembered_value_reaches_the_model_prompt(self):
        """Available is not the same as delivered; this checks it actually arrives."""
        await self.first_call()
        services = self.open_services()
        self.addCleanup(services.store.close)
        client = Speaking("Dạ vẫn phòng 22 mét vuông chứ ạ?")
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=services,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="call-B", turn_id="B1", message="chị gọi lại về hôm trước",
            channel="hotline", call_date=CALL_2, identifiers={"phone": PHONE}))
        prompts = " ".join(client.seen_prompts)
        self.assertIn("room_area_m2", prompts)
        self.assertIn("22", prompts)


class A2SharedPhoneTests(unittest.IsolatedAsyncioTestCase):
    """A2 — the real seed, the real resolver, over the real MCP server."""

    @classmethod
    def setUpClass(cls):
        if not SEED.is_file():
            raise unittest.SkipTest(f"CRM seed not available at {SEED}")
        cls.phone, cls.customer_ids = shared_phone()

    async def asyncSetUp(self):
        policy = patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       new=lambda *args, **kwargs: SearchResult("no_result"))
        policy.start()
        self.addCleanup(policy.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)
        self.crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.crm.__aenter__()
        self.addAsyncCleanup(self.crm.__aexit__, None, None, None)

    def counts(self) -> dict[str, int]:
        return {table: self.store._conn.execute(
            f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
            for table in ("profile_fact", "episode", "episode_event", "evidence_ref",
                          "operation_ledger")}

    async def test_the_fixture_really_is_ambiguous(self):
        """Guard against the acceptance passing because the fixture stopped being hard.

        Asked through the resolver rather than by calling the tool. ``crm.get_customer`` is
        trusted-only and the client refuses it without a ``TrustedContext`` the host
        supplies, which is the guard working: a test that reached around it would be testing
        a path the agent does not have.
        """
        from ecommerce_callcenter_agent.identity.resolver import resolve_identity

        self.assertEqual(len(self.customer_ids), 2)
        result = await resolve_identity({"phone": self.phone}, None, self.crm)
        self.assertEqual(result.identity_status, "ambiguous")
        self.assertEqual(result.reason, "multiple_candidates")
        self.assertIsNone(result.customer_ref)
        self.assertEqual(len(result.matches), 2)

    async def test_an_ambiguous_caller_is_attributed_to_nobody(self):
        client = Speaking("Dạ anh/chị cho em xin thêm một thông tin để em tra đúng ạ.",
                          entity={"name": "room_area_m2", "value": 22,
                                  "source_text": "phòng em 22 mét vuông"})
        runtime = AgentRuntime(client, crm_client=self.crm, memory=self.services,
                               turn_timeout=30)
        response = await runtime.run(AgentRequest(
            session_id="shared-1", turn_id="t1", message="phòng em 22 mét vuông",
            channel="hotline", call_date=CALL_1, identifiers={"phone": self.phone}))
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.identity_status, "ambiguous")

        self.assertEqual(self.counts(), {name: 0 for name in self.counts()})
        for customer_id in self.customer_ids:
            with self.subTest(customer=customer_id):
                self.assertEqual(
                    self.services.recall_engine(CALL_1).profile_view(customer_id).facts,
                    ())

    async def test_the_fact_waits_for_a_speaker_without_naming_a_customer(self):
        """An unresolved speaker's facts are deferred, not refused: they are replayed to the
        customer once the speaker is resolved, and until then name nobody."""
        client = Speaking("Dạ em xin thêm thông tin ạ.",
                          entity={"name": "room_area_m2", "value": 22,
                                  "source_text": "phòng em 22 mét vuông"})
        runtime = AgentRuntime(client, crm_client=self.crm, memory=self.services,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="shared-1", turn_id="t1", message="phòng em 22 mét vuông",
            channel="hotline", call_date=CALL_1, identifiers={"phone": self.phone}))
        await runtime.flush_memory()
        state = await runtime.session_state("shared-1")
        deferred = state.get("deferred_candidates") or []
        self.assertIn("trait.room_area_m2", {item["canonical_key"] for item in deferred})
        self.assertNotIn("customer_ref", json.dumps(deferred))
        self.assertEqual(self.store._conn.execute(
            "SELECT COUNT(*) FROM admission_audit").fetchone()[0], 0)

    async def test_neither_candidates_history_reaches_the_model(self):
        """One of the two has a prior session; the other does not. Neither may be shown."""
        client = Speaking("Dạ em xin thêm thông tin ạ.")
        runtime = AgentRuntime(client, crm_client=self.crm, memory=self.services,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="shared-1", turn_id="t1", message="cho em hỏi",
            channel="hotline", call_date=CALL_1, identifiers={"phone": self.phone}))
        prompts = " ".join(client.seen_prompts)
        for customer_id in self.customer_ids:
            with self.subTest(customer=customer_id):
                # Memory never offered a profile, so no customer id can appear through it.
                self.assertNotIn(f'"customer_ref": "{customer_id}"', prompts)
        state = await runtime.session_state("shared-1")
        self.assertIsNone(state["retrieval_context"]["profile"]["customer_ref"])
        self.assertEqual(state["retrieval_context"]["profile"]["data"], {})


class A3BaselineTests(AcceptanceBase):
    """A3 — the baseline cannot reach a store that is full of history."""

    async def populate(self) -> None:
        services = self.open_services()
        client = Speaking("Dạ em ghi nhận ạ.",
                          entity={"name": "room_area_m2", "value": 22,
                                  "source_text": "phòng em 22 mét vuông"})
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=services,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="call-A", turn_id="A1", message="phòng em 22 mét vuông",
            channel="hotline", call_date=CALL_1, identifiers={"phone": PHONE}))
        runtime.close_session(
            await runtime.session_state("call-A"),
            summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, hẹn gọi lại sau.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        services.store.close()

    async def test_the_baseline_sees_no_profile_however_full_the_store_is(self):
        await self.populate()
        verify = self.open_services()
        self.addCleanup(verify.store.close)
        self.assertEqual(
            len(verify.recall_engine(CALL_2).profile_view(CUSTOMER).facts), 1)

        client = Speaking("Dạ phòng chị bao nhiêu mét vuông ạ?")
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=None,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="call-B", turn_id="B1", message="chị gọi lại về hôm trước",
            channel="hotline", call_date=CALL_2, identifiers={"phone": PHONE}))

        state = await runtime.session_state("call-B")
        status = state["retrieval_context"]["status"]
        self.assertIn(status["policy_status"], {"ok", "no_result"})
        self.assertEqual(state["retrieval_context"]["policy"]["refreshed_for_turn_id"], "B1")
        self.assertEqual(status["episodic_status"], "not_configured")
        self.assertEqual(status["profile_status"], "not_configured")
        self.assertEqual(status["errors"], [])
        self.assertEqual(state["retrieval_context"]["profile"]["data"], {})
        model_data = [
            json.loads(message["content"].removeprefix(DATA_BLOCK_HEADER))
            for prompt in client.seen_prompts
            for message in json.loads(prompt)
            if message["content"].startswith(DATA_BLOCK_HEADER)
        ]
        self.assertTrue(model_data)
        for data in model_data:
            self.assertEqual(data["call_brief"]["profile_facts"], {})
            self.assertEqual(data["call_brief"]["n_previous_sessions"], 0)

    async def test_the_baseline_writes_nothing_back(self):
        """No side channel: a baseline run must not populate the store for a later one."""
        client = Speaking("Dạ em nghe ạ.",
                          entity={"name": "room_area_m2", "value": 22,
                                  "source_text": "phòng em 22 mét vuông"})
        runtime = AgentRuntime(client, crm_client=StubCRM(), memory=None,
                               turn_timeout=30)
        await runtime.run(AgentRequest(
            session_id="call-B", turn_id="B1", message="phòng em 22 mét vuông",
            channel="hotline", call_date=CALL_1, identifiers={"phone": PHONE}))
        verify = self.open_services()
        self.addCleanup(verify.store.close)
        self.assertEqual(verify.recall_engine(CALL_1).profile_view(CUSTOMER).facts, ())


if __name__ == "__main__":
    unittest.main()
