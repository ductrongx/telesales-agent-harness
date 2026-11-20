"""Memory through the real AgentRuntime: the graph, the checkpointer and the store.

Everything else in this directory tests the bridge with hand-built state. These tests run the
actual runtime, because the wiring is where the mistakes are: a context field that is not
forwarded to the per-turn context, a patch applied to the wrong checkpoint, a write that
happens inside the turn budget and turns a slow store into a failed reply.

The first test is the one that matters most to the rest of the repository: with no memory
configured, nothing changes.
"""
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.settled import settled
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.rag.schemas import SearchResult

CUSTOMER = "C001"
PHONE = "0901234567"
CALL_DATE = "2026-10-15"


class SpeakingClient:
    """A model that reports one entity per turn and then says something.

    Perception is the only part of the agent memory depends on, so it is scripted rather than
    mocked away: the entity has to survive validation, the turn id has to match, and the text
    has to pass the PII gate for the quote to be kept.
    """

    def __init__(self, *replies, entities=()):
        self.replies = list(replies)
        self.entities = list(entities)
        self.turns = 0

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            found = [dict(item, source_turn_id=payload["turn_id"])
                     for item in self.entities[self.turns:self.turns + 1]]
            self.turns += 1
            return ModelResponse(choices=[{"message": {"role": "assistant",
                "content": json.dumps({"intent": "tu_van", "entities": found,
                                        "uncertainties": []})}}])
        reply = self.replies.pop(0) if self.replies else "Dạ em đã ghi nhận ạ."
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": reply}}])


class ResolvingCRM:
    """A CRM that recognises one phone number and publishes no commerce tools."""

    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments))
        return SimpleNamespace(ok=True, data={
            "found": True, "customer_id": CUSTOMER,
            "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
            "sessions": []})


class EmptyPolicySearch:
    def search_policy(self, query, *, context, top_k, access_context):
        return SearchResult("no_result")


def ask(message, *, session_id="sess-mem", turn_id="turn-1", identifiers=None):
    return AgentRequest(
        session_id=session_id, turn_id=turn_id, message=message, channel="web_chat",
        call_date=CALL_DATE, identifiers=identifiers if identifiers is not None
        else {"phone": PHONE})


class UnknownChannelThenPhoneCRM:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append(dict(arguments))
        if arguments.get("phone") == PHONE:
            return SimpleNamespace(ok=True, data={
                "found": True, "customer_id": CUSTOMER,
                "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
                "sessions": []})
        return SimpleNamespace(ok=True, data={"found": False})

class RuntimeWiringTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "memory.sqlite3"
        self.store = SqliteMemoryStore(self.path)
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)

    def runtime(self, client, *, crm=None, memory="default"):
        return settled(AgentRuntime(
            client, crm_client=crm,
            memory=self.services if memory == "default" else memory,
            policy_search=EmptyPolicySearch(),
            turn_timeout=30))


    # ------------------------------------------------------------------ baseline

    async def test_with_no_memory_configured_the_runtime_behaves_as_before(self):
        """The configuration every other test in this repository runs under."""
        client = SpeakingClient("Dạ em nghe ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM(), memory=None)
        response = await runtime.run(ask("phòng em 22 mét vuông"))
        self.assertEqual(response.status, "completed")
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)
        state = await runtime.session_state("sess-mem")
        status = state["retrieval_context"]["status"]
        self.assertEqual(state["retrieval_context"]["policy"]["refreshed_for_turn_id"], "turn-1")
        self.assertEqual(status["policy_status"], "no_result")
        self.assertEqual(status["episodic_status"], "not_configured")
        self.assertEqual(status["profile_status"], "not_configured")

    async def test_unknown_channel_then_phone_replays_same_speakers_typed_fact(self):
        client = SpeakingClient(
            "Dạ em đã ghi nhận diện tích 25m2 ạ.", "Dạ em chào chị ạ.",
            entities=[{"name": "room_area_m2", "value": 25,
                       "source_text": "phòng ngủ khoảng 25 mét vuông"}])
        crm = UnknownChannelThenPhoneCRM()
        runtime = self.runtime(client, crm=crm)
        first = await runtime.run(ask("Phòng ngủ khoảng 25 mét vuông",
                                      turn_id="need",
                                      identifiers={"fb_id": "fb.unmatched"}))
        self.assertEqual(first.identity_status, "not_found")
        before = await runtime.session_state("sess-mem")
        self.assertEqual(len(before["deferred_candidates"]), 1)
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM profile_fact").fetchone()[0], 0)

        phone_token = runtime._trust["sess-mem"].vault.token(PHONE, "PHONE")
        client.entities.append({"name": "phone_ref", "value": phone_token,
                                "source_text": PHONE})
        second = await runtime.run(ask("Số điện thoại của chị là 0901234567",
                                       turn_id="identify", identifiers={}))
        self.assertIn({"phone": PHONE}, crm.calls)
        self.assertEqual(second.identity_status, "resolved")
        after = await runtime.session_state("sess-mem")
        self.assertEqual(after["deferred_candidates"], [])
        self.assertEqual(self.services.recall_engine(CALL_DATE)
                         .profile_view(CUSTOMER).value_of("room_area_m2"), 25)

    async def test_extracted_identifier_narrows_ambiguity_without_losing_prior_facts(self):
        class SharedChannelCRM(UnknownChannelThenPhoneCRM):
            async def call_tool(self, name, arguments, **kwargs):
                if arguments.get("fb_id") == "fb.shared":
                    self.calls.append(dict(arguments))
                    return SimpleNamespace(ok=True, data={
                        "found": True, "ambiguous": True,
                        "candidates": [
                            {"customer_id": ref, "customer": {
                                "customer_id": ref, "name": "Khách", "phone": PHONE}}
                            for ref in (CUSTOMER, "C002")]})
                return await super().call_tool(name, arguments, **kwargs)

        client = SpeakingClient(
            "Dạ em đã ghi nhận ạ.", "Dạ em chào chị ạ.",
            entities=[{"name": "room_area_m2", "value": 25,
                       "source_text": "phòng ngủ khoảng 25 mét vuông"}])
        crm = SharedChannelCRM()
        runtime = self.runtime(client, crm=crm)
        first = await runtime.run(ask("Phòng ngủ khoảng 25 mét vuông", turn_id="need",
                                      identifiers={"fb_id": "fb.shared"}))
        self.assertEqual(first.identity_status, "ambiguous")
        phone_token = runtime._trust["sess-mem"].vault.token(PHONE, "PHONE")
        client.entities.append({"name": "phone_ref", "value": phone_token,
                                "source_text": PHONE})
        second = await runtime.run(ask("Số điện thoại của chị là 0901234567",
                                       turn_id="identify", identifiers={}))
        self.assertEqual(second.identity_status, "resolved")
        self.assertEqual(crm.calls.count({"fb_id": "fb.shared"}), 2)
        self.assertEqual(self.services.recall_engine(CALL_DATE)
                         .profile_view(CUSTOMER).value_of("room_area_m2"), 25)

    async def test_conflicting_identifier_discards_unresolved_speakers_deferred_facts(self):
        client = SpeakingClient(
            "Dạ em đã ghi nhận ạ.", "Dạ em nghe ạ.",
            entities=[{"name": "room_area_m2", "value": 25,
                       "source_text": "phòng ngủ khoảng 25 mét vuông"}])
        runtime = self.runtime(client, crm=UnknownChannelThenPhoneCRM())
        await runtime.run(ask("Phòng ngủ khoảng 25 mét vuông", turn_id="need",
                              identifiers={"fb_id": "fb.unmatched"}))
        before = await runtime.session_state("sess-mem")
        self.assertTrue(before["deferred_candidates"])

        await runtime.run(ask("Số khác", turn_id="other",
                              identifiers={"fb_id": "fb.other"}))
        after = await runtime.session_state("sess-mem")
        self.assertEqual(after["deferred_candidates"], [])
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM profile_fact").fetchone()[0], 0)

    async def test_closing_a_session_without_memory_is_a_no_op(self):
        runtime = self.runtime(SpeakingClient("ok"), memory=None)
        await runtime.run(ask("chào em", identifiers={}))
        runtime.close_session(await runtime.session_state("sess-mem"))
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM episode").fetchone()[0], 0)

    # ------------------------------------------------------------------ wiring

    async def test_a_fact_said_in_a_turn_is_in_the_store_after_it(self):
        client = SpeakingClient("Dạ phòng 22m2 thì em gợi ý bản 1HP ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        response = await runtime.run(ask("phòng em 22 mét vuông"))
        self.assertEqual(response.status, "completed")
        facts = self.services.recall_engine(CALL_DATE).profile_view(CUSTOMER).facts
        self.assertEqual([(f.btc_export_key, f.value) for f in facts],
                         [("room_area_m2", 22)])

    async def test_the_episode_is_opened_for_the_session_that_is_running(self):
        client = SpeakingClient("ok", entities=[{"name": "room_area_m2", "value": 22,
                                                 "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông"))
        episode = self.store.load_episode_by_session("sess-mem")
        self.assertIsNotNone(episode)
        self.assertEqual(episode.customer_ref, CUSTOMER)
        self.assertEqual(episode.channel, "web_chat")

    async def test_a_second_turn_reads_what_the_first_one_wrote(self):
        """Both directions through the graph, in one session."""
        client = SpeakingClient(
            "Dạ em ghi nhận ạ.", "Dạ vẫn phòng 22m2 đúng không ạ?",
            entities=[{"name": "room_area_m2", "value": 22,
                       "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        await runtime.run(ask("em muốn xem thêm", turn_id="turn-2"))
        state = await runtime.session_state("sess-mem")
        profile = state["retrieval_context"]["profile"]
        self.assertEqual(profile["customer_ref"], CUSTOMER)
        self.assertEqual(profile["data"]["room_area_m2"]["value"], 22)
        self.assertIn("room_area_m2", profile["must_not_ask"])

    async def test_policy_no_result_and_memory_branches_are_reported_independently(self):
        """An empty policy result is successful and does not hide memory reads."""
        client = SpeakingClient("ok", entities=[{"name": "room_area_m2", "value": 22,
                                                 "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        await runtime.run(ask("em muốn xem thêm", turn_id="turn-2"))
        state = await runtime.session_state("sess-mem")
        status = state["retrieval_context"]["status"]
        self.assertEqual(status["policy_status"], "no_result")
        self.assertEqual(status["episodic_status"], "snapshot_reused")
        self.assertEqual(status["profile_status"], "refreshed")
        self.assertEqual(status["errors"], [])

    async def test_an_unidentified_caller_leaves_the_store_empty(self):
        client = SpeakingClient("Dạ em chưa rõ mình đang nói với ai ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, memory="default")
        response = await runtime.run(ask("phòng em 22 mét vuông", identifiers={}))
        self.assertEqual(response.status, "completed")
        for table in ("profile_fact", "episode"):
            with self.subTest(table=table):
                self.assertEqual(self.store._conn.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        state = await runtime.session_state("sess-mem")
        self.assertEqual(state["pending_items"], [])
        self.assertEqual(self.services.recall_engine(CALL_DATE)
                         .profile_view(CUSTOMER).value_of("room_area_m2"), None)

    async def test_a_broken_store_costs_the_memory_and_not_the_reply(self):
        """The reply is validated before remembering, so it survives a storage fault."""
        client = SpeakingClient("Dạ em gợi ý bản 1HP ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        self.store.close()
        response = await runtime.run(ask("phòng em 22 mét vuông"))
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.reply, "Dạ em gợi ý bản 1HP ạ.")
        state = await runtime.session_state("sess-mem")
        self.assertEqual(state["profile_update"]["status"], "failed")

    async def test_a_failed_turn_remembers_nothing_and_does_not_crash(self):
        """The failure path reaches the same checkpoint update as the success path."""
        class Failing(SpeakingClient):
            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    return await super().acompletion(messages=messages, **kwargs)
                raise RuntimeError("provider down")

        runtime = self.runtime(Failing(entities=[{"name": "room_area_m2", "value": 22,
                                                  "source_text": "phòng em 22m2"}]),
                               crm=ResolvingCRM())
        response = await runtime.run(ask("phòng em 22 mét vuông"))
        self.assertEqual(response.status, "failed")
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)

    async def test_a_replayed_turn_does_not_remember_twice(self):
        client = SpeakingClient("Dạ em ghi nhận ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        first = await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        again = await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        self.assertEqual(again.reply, first.reply)
        self.assertEqual(
            len(self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")), 1)

    # ------------------------------------------------------------------ boundary

    async def test_a_speaker_change_drops_the_previous_callers_memory(self):
        """The existing private-context invalidation must cover the recalled brief."""
        client = SpeakingClient(
            "Dạ em ghi nhận ạ.", "Dạ em xin nghe ạ.", "Dạ em xin nghe ạ.",
            entities=[{"name": "room_area_m2", "value": 22,
                       "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        await runtime.run(ask("em muốn xem thêm", turn_id="turn-2"))
        loaded = await runtime.session_state("sess-mem")
        self.assertEqual(loaded["retrieval_context"]["profile"]["customer_ref"], CUSTOMER)

        await runtime.run(ask("tôi là người khác, không phải người vừa nói",
                              turn_id="turn-3", identifiers={}))
        after = await runtime.session_state("sess-mem")
        self.assertIsNone(after["retrieval_context"]["profile"]["customer_ref"])
        self.assertEqual(after["retrieval_context"]["profile"]["data"], {})
        self.assertEqual(after["retrieval_context"]["profile"]["must_not_ask"], [])

    async def test_the_fact_itself_survives_the_boundary_in_storage(self):
        """Working context is dropped; the durable record is not, and must not be."""
        client = SpeakingClient(
            "Dạ em ghi nhận ạ.", "Dạ em xin nghe ạ.",
            entities=[{"name": "room_area_m2", "value": 22,
                       "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông", turn_id="turn-1"))
        await runtime.run(ask("tôi là người khác, không phải người vừa nói",
                              turn_id="turn-2", identifiers={}))
        facts = self.services.recall_engine(CALL_DATE).profile_view(CUSTOMER).facts
        self.assertEqual([f.value for f in facts], [22])

    # ------------------------------------------------------------------ close

    async def test_the_host_closes_the_session_and_the_next_one_sees_it(self):
        client = SpeakingClient("Dạ em ghi nhận ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông"))
        runtime.close_session(
            await runtime.session_state("sess-mem"),
            summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, hẹn gọi lại sau.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        brief = self.services.recall_engine(CALL_DATE).call_brief(
            customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertTrue(brief["is_returning"])
        self.assertEqual(brief["last_session"]["outcome"], "hen_goi_lai")
        self.assertIn("room_area_m2", brief["must_not_ask"])

    # ------------------------------------------------------------------ erasure

    async def test_erasure_clears_the_store_the_vault_and_the_checkpoint(self):
        """Three layers with three owners; the first two are provable here."""
        client = SpeakingClient("Dạ em ghi nhận ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông"))
        runtime.close_session(
            await runtime.session_state("sess-mem"),
            summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, hẹn gọi lại sau.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)

        # The vault holds the raw number the mask token resolves to.
        self.assertIn("sess-mem", runtime._trust)
        self.assertEqual(runtime._trust["sess-mem"].vault.resolve("[[PHONE_1]]", "PHONE"),
                         PHONE)

        result = await runtime.erase_customer(CUSTOMER, "customer request")
        self.assertTrue(result.store_is_clear)
        self.assertEqual(result.sessions, ("sess-mem",))
        self.assertNotIn("sess-mem", runtime._trust)

        state = await runtime.session_state("sess-mem")
        self.assertIsNone(state["retrieval_context"]["profile"]["customer_ref"])
        self.assertEqual(state["retrieval_context"]["profile"]["data"], {})
        self.assertEqual(state["turn_results"], {})

    async def test_the_erased_customer_is_a_new_customer_on_the_next_call(self):
        """§6.2: after an erasure the next contact is treated as a new customer."""
        client = SpeakingClient("Dạ em ghi nhận ạ.", "Dạ em xin nghe ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông"))
        await runtime.erase_customer(CUSTOMER, "customer request")

        brief = self.services.recall_engine(CALL_DATE).call_brief(
            customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertFalse(brief["is_returning"])
        self.assertEqual(brief["n_previous_sessions"], 0)
        self.assertIsNone(brief["last_session"])
        self.assertEqual(brief["must_not_ask"], [])

    async def test_erasure_reports_what_no_process_here_can_reach(self):
        runtime = self.runtime(SpeakingClient("ok"), crm=ResolvingCRM())
        await runtime.run(ask("chào em"))
        result = await runtime.erase_customer(CUSTOMER, "customer request")
        self.assertGreaterEqual(len(result.unreachable), 4)

    async def test_erasure_without_memory_configured_does_nothing_and_says_so(self):
        runtime = self.runtime(SpeakingClient("ok"), memory=None)
        self.assertIsNone(await runtime.erase_customer(CUSTOMER, "customer request"))

    async def test_erasure_leaves_another_sessions_vault_alone(self):
        client = SpeakingClient("Dạ em ghi nhận ạ.", "Dạ em xin nghe ạ.",
                                entities=[{"name": "room_area_m2", "value": 22,
                                           "source_text": "phòng em 22 mét vuông"}])
        runtime = self.runtime(client, crm=ResolvingCRM())
        await runtime.run(ask("phòng em 22 mét vuông", session_id="sess-a"))
        await runtime.run(ask("chào em", session_id="sess-other", turn_id="turn-9"))
        await runtime.erase_customer(CUSTOMER, "customer request")
        self.assertIn("sess-other", runtime._trust)

    async def test_an_unidentified_session_closes_as_an_orphan(self):
        runtime = self.runtime(SpeakingClient("Dạ em chưa rõ ạ."))
        await runtime.run(ask("cho em hỏi", session_id="sess-amb", identifiers={}))
        runtime.close_session(await runtime.session_state("sess-amb"), candidate_count=0)
        row = self.store.load_orphan("sess-amb")
        self.assertIsNotNone(row)
        self.assertNotIn("customer_ref", row)


if __name__ == "__main__":
    unittest.main()
