"""Memory wired into the agent, including the case it must not break.

The default is no memory at all. That is the evaluation's baseline condition, and it is also
the configuration the other two hundred tests in this repository run under, so the first
thing these tests check is that wiring memory in is opt-in and that leaving it out changes
nothing.

Beyond that, the properties here are the ones only an end-to-end test can show: that a fact
learned in one session is offered in the next, that a speaker change drops the previous
caller's memory from working context, and that a broken store costs the turn its memory and
not its reply.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.agent.memory import (
    MemoryServices, candidates_for_turn, close_session, recall_patch, remember_turn,
    subject_from_state, turn_source,
)
from ecommerce_callcenter_agent.agent.state import (
    initial_identity, initial_orchestration, initial_retrieval_context,
)
from ecommerce_callcenter_agent.memory.models import CloseMode, EpisodeOutcome
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = "2026-10-15"
CUSTOMER = "C001"


def state(*, session_id="sess-001", turn_id="turn3", resolved=True,
          identity_status="resolved", entities=(), tool_outcomes=(),
          confirmed_slots=None, call_date=CALL_DATE, pending_items=()) -> dict:
    """A graph state shaped like the one the runtime actually checkpoints."""
    identity = initial_identity()
    if resolved:
        identity = {**identity, "status": "resolved", "customer_ref": CUSTOMER,
                    "reason": "resolved"}
    else:
        identity = {**identity, "status": identity_status,
                    "reason": "multiple_candidates"}
    return {
        "session_id": session_id, "turn_id": turn_id, "channel": "hotline",
        "call_date": call_date, "owner": "agent", "version": 1, "stage": "S1",
        "messages": [], "conversation_summary": "", "final_response": "ok",
        "perception": {"intent": "tu_van", "uncertainties": [],
                       "entities": [dict(item) for item in entities]},
        "identity": identity,
        "retrieval_context": initial_retrieval_context(),
        "orchestration": {**initial_orchestration(),
                          "tool_outcomes": [dict(item) for item in tool_outcomes]},
        "confirmed_slots": confirmed_slots or {},
        "pending_items": [dict(item) for item in pending_items],
        "profile_update": None, "cart": [], "quote_snapshot": None,
        "tool_calls": [], "turn_results": {},
    }


def entity(name, value, *, turn="turn3", text="nhà em 22 mét vuông") -> dict:
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": text}


class MemoryServicesTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "memory.sqlite3"
        self.store = SqliteMemoryStore(self.path)
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)

    def recall(self) -> RecallEngine:
        return self.services.recall_engine(CALL_DATE)


class SubjectTests(MemoryServicesTestCase):
    def test_the_subject_is_built_from_resolved_identity(self):
        subject = subject_from_state(state())
        self.assertTrue(subject.is_resolved)
        self.assertEqual(subject.customer_ref, CUSTOMER)

    def test_an_unresolved_identity_yields_no_customer(self):
        for status in ("unresolved", "not_found", "ambiguous", "error"):
            with self.subTest(status=status):
                subject = subject_from_state(
                    state(resolved=False, identity_status=status))
                self.assertFalse(subject.is_resolved)
                self.assertIsNone(subject.customer_ref)

    def test_an_unknown_identity_status_is_treated_as_unresolved(self):
        """Failing closed: an unrecognised status must not become a resolved one."""
        broken = state()
        broken["identity"] = {**broken["identity"], "status": "something_new"}
        self.assertFalse(subject_from_state(broken).is_resolved)

    def test_confirmed_slots_are_translated_to_registry_keys(self):
        subject = subject_from_state(state(confirmed_slots={
            "room_area_m2": {"value": 22, "source_turn_id": "turn3"},
            "has_children": {"value": True, "source_turn_id": "turn3"},
        }))
        self.assertEqual(subject.confirmed_slots,
                         frozenset({"trait.room_area_m2", "trait.has_small_children"}))

    def test_a_slot_the_registry_does_not_know_is_dropped_not_guessed(self):
        """Confirmation is permission to act, so inventing one is the expensive wrong."""
        subject = subject_from_state(state(confirmed_slots={
            "favourite_team": {"value": "x", "source_turn_id": "turn3"}}))
        self.assertEqual(subject.confirmed_slots, frozenset())

    def test_a_public_slot_prefix_is_stripped(self):
        subject = subject_from_state(state(confirmed_slots={
            "public:room_area_m2": {"value": 22, "source_turn_id": "turn3"}}))
        self.assertIn("trait.room_area_m2", subject.confirmed_slots)


class CandidateCollectionTests(MemoryServicesTestCase):
    def source(self, turn="turn3"):
        return turn_source(state(turn_id=turn), self.services)

    def test_this_turns_entities_become_candidates(self):
        candidates = candidates_for_turn(
            state(entities=[entity("room_area_m2", 22)]), self.source())
        self.assertEqual([c.canonical_key for c in candidates], ["trait.room_area_m2"])

    def test_entities_from_an_earlier_turn_are_not_re_proposed(self):
        candidates = candidates_for_turn(
            state(turn_id="turn9", entities=[entity("room_area_m2", 22, turn="turn3")]),
            self.source("turn9"))
        self.assertEqual(candidates, ())

    def test_a_successful_tool_becomes_a_confirmation_event(self):
        candidates = candidates_for_turn(state(tool_outcomes=[{
            "id": "call-1", "name": "inventory_check",
            "payload": {"ok": True, "data": {"available": True}},
            "trace": {"name": "inventory.check", "args": {"sku": "AC-1"}}}]),
            self.source())
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].event_kind, "tool_confirmed")

    def test_a_timeout_becomes_an_undecided_event(self):
        """The tool contract is explicit: a timeout means not known, not failed."""
        candidates = candidates_for_turn(state(tool_outcomes=[{
            "id": "call-9", "name": "order_create",
            "payload": {"ok": False, "error": {"kind": "timeout", "code": "tool_timeout",
                                               "message": "x"}},
            "trace": {"name": "order.create", "args": {"sku": "AC-1"}}}]),
            self.source())
        self.assertEqual(candidates[0].event_kind, "tool_unknown")
        self.assertEqual(candidates[0].provenance.tool_outcome, "unknown")

    def test_a_transport_error_is_also_undecided(self):
        candidates = candidates_for_turn(state(tool_outcomes=[{
            "id": "call-9", "name": "order_create",
            "payload": {"ok": False, "error": {"kind": "transport", "code": "closed",
                                               "message": "x"}},
            "trace": {"name": "order.create", "args": {}}}]), self.source())
        self.assertEqual(candidates[0].event_kind, "tool_unknown")

    def test_a_call_refused_before_it_ran_leaves_nothing_to_remember(self):
        candidates = candidates_for_turn(state(tool_outcomes=[{
            "id": "call-2", "name": "nonsense",
            "payload": {"ok": False, "error": {"kind": "validation", "code": "unknown_tool",
                                               "message": "x"}}}]), self.source())
        self.assertEqual(candidates, ())

    def test_a_business_failure_produces_no_event_either(self):
        candidates = candidates_for_turn(state(tool_outcomes=[{
            "id": "call-3", "name": "order_create",
            "payload": {"ok": False, "error": {"kind": "business", "code": "out_of_stock",
                                               "message": "x"}},
            "trace": {"name": "order.create", "args": {}}}]), self.source())
        self.assertEqual(candidates, ())

    def test_received_order_business_refusals_are_not_committed_trace_events(self):
        for code in ("cod_limit", "price_mismatch"):
            with self.subTest(code=code):
                failed = state()
                failed["tool_calls"] = [{
                    "name": "order.create", "args": {"sku": "AC-1"},
                    "result": {"error": code},
                }]
                self.assertEqual(candidates_for_turn(failed, self.source()), ())

    def test_the_trace_locator_is_not_invented_from_the_session_id(self):
        """It points into an evaluation trace; a fabricated one misleads a grader."""
        self.assertIsNone(turn_source(state(), self.services).btc_call_ref)


class RememberTests(MemoryServicesTestCase):
    def test_a_turn_writes_its_facts_and_opens_its_episode(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        view = self.recall().profile_view(CUSTOMER)
        self.assertEqual([f.value for f in view.facts], [22])
        self.assertIsNotNone(
            self.store.load_episode_by_session("sess-001"))

    def test_a_second_turn_reuses_the_same_episode(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        remember_turn(state(turn_id="turn5", entities=[entity("color", "xanh",
                                                               turn="turn5")]),
                      self.services)
        count = self.store._conn.execute(
            "SELECT count(*) FROM episode").fetchone()[0]
        self.assertEqual(count, 1)

    def test_an_unidentified_caller_writes_nothing_and_opens_no_episode(self):
        remember_turn(state(resolved=False, identity_status="ambiguous",
                            entities=[entity("room_area_m2", 22)]), self.services)
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM episode").fetchone()[0], 0)

    def test_deferred_fact_is_recalled_with_its_original_source_after_resolution(self):
        patch = remember_turn(state(resolved=False, identity_status="ambiguous",
                                     entities=[entity("room_area_m2", 22)]),
                              self.services)
        resolved = state(turn_id="turn4")
        resolved.update(patch)
        remember_turn(resolved, self.services)
        self.assertEqual(self.recall().profile_view(CUSTOMER).value_of("room_area_m2"), 22)
        self.assertEqual(self.store._conn.execute(
            "SELECT source_turn_ref FROM profile_fact").fetchone()[0], "turn3")

    def test_a_turn_with_nothing_to_remember_writes_nothing(self):
        self.assertEqual(remember_turn(state(), self.services), {})

    def test_a_broken_store_costs_the_turn_its_memory_and_not_its_reply(self):
        """The reply is already validated; trading it for a stored fact is the wrong way."""
        self.store.close()
        patch = remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        self.assertEqual(patch["profile_update"]["status"], "failed")
        self.assertIsNotNone(self.services.last_error)

    def test_a_settled_write_clears_the_pending_update(self):
        carried = state(entities=[entity("room_area_m2", 22)])
        carried["profile_update"] = {"patch": {"error": "ProgrammingError"},
                                     "source_turn_id": "turn1", "status": "failed"}
        patch = remember_turn(carried, self.services)
        self.assertIsNone(patch["profile_update"])

    def test_a_disabled_service_is_the_baseline_and_not_a_second_code_path(self):
        off = MemoryServices(store=self.store, enabled=False)
        self.assertEqual(remember_turn(state(entities=[entity("room_area_m2", 22)]), off),
                         {})
        self.assertIsNone(recall_patch(state(), off))
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)


class RecallPatchTests(MemoryServicesTestCase):
    def test_an_unresolved_caller_gets_no_patch_at_all(self):
        """"Not configured" and "customer is new" are different answers."""
        self.assertIsNone(recall_patch(state(resolved=False), self.services))

    def test_a_known_customer_gets_their_facts_with_statuses(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        patch = recall_patch(state(turn_id="turn5"), self.services)
        self.assertEqual(patch["profile"]["data"]["room_area_m2"]["value"], 22)
        self.assertEqual(patch["profile"]["data"]["room_area_m2"]["status"], "usable")
        self.assertEqual(patch["profile"]["customer_ref"], CUSTOMER)

    def test_the_patch_carries_the_slots_the_agent_must_not_ask_about(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        patch = recall_patch(state(turn_id="turn5"), self.services)
        self.assertIn("room_area_m2", patch["profile"]["must_not_ask"])

    def test_the_patch_only_uses_keys_the_typed_state_group_declares(self):
        """An extra key would survive a checkpoint and quietly widen the contract."""
        from ecommerce_callcenter_agent.agent.state import (
            EpisodicContext, ProfileContext, RetrievalContext,
        )
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        patch = recall_patch(state(turn_id="turn5"), self.services)
        self.assertLessEqual(set(patch), set(RetrievalContext.__annotations__))
        self.assertLessEqual(set(patch["profile"]), set(ProfileContext.__annotations__))
        self.assertLessEqual(set(patch["episodic"]), set(EpisodicContext.__annotations__))

    def test_a_closed_episode_reaches_the_episodic_group(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        close_session(state(), self.services,
                      summary_text="Khách hỏi điều hòa phòng 22m2, hẹn gọi lại sau.",
                      outcome=EpisodeOutcome.HEN_GOI_LAI)
        patch = recall_patch(state(session_id="sess-002", turn_id="turn1"), self.services)
        items = patch["episodic"]["items"]
        self.assertEqual(items[0]["session_id"], "sess-001")
        self.assertEqual(items[0]["outcome"], "hen_goi_lai")


class AcrossSessionsTests(MemoryServicesTestCase):
    def test_a_fact_learned_in_one_session_is_offered_in_the_next(self):
        """The whole point of the subsystem, shown end to end."""
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        close_session(state(), self.services,
                      summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, hẹn gọi lại.",
                      outcome=EpisodeOutcome.HEN_GOI_LAI)

        self.store.close()
        reopened = SqliteMemoryStore(self.path)
        self.addCleanup(reopened.close)
        services = MemoryServices(store=reopened)
        later = state(session_id="sess-002", turn_id="turn1", call_date="2026-10-20")
        patch = recall_patch(later, services)
        self.assertEqual(patch["profile"]["data"]["room_area_m2"]["value"], 22)
        self.assertIn("room_area_m2", patch["profile"]["must_not_ask"])
        self.assertEqual(patch["profile"]["open_questions"], [])

        brief = services.recall_engine("2026-10-20").call_brief(
            customer_ref=CUSTOMER, customer_phone="0901234567")
        self.assertTrue(brief["is_returning"])
        self.assertEqual(brief["n_previous_sessions"], 1)
        self.assertEqual(brief["last_session"]["session_id"], "sess-001")

    def test_facts_before_identity_are_replayed_after_the_same_session_resolves(self):
        first = state(resolved=False, identity_status="unresolved",
                      session_id="deferred", turn_id="need",
                      entities=[entity("room_area_m2", 25, turn="need",
                                       text="phòng ngủ khoảng 25 mét vuông")])
        first["deferred_candidates"] = []
        deferred = remember_turn(first, self.services)
        self.assertEqual(len(deferred["deferred_candidates"]), 1)
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM profile_fact").fetchone()[0], 0)
        later = state(session_id="deferred", turn_id="identify", call_date="2026-10-20")
        later["deferred_candidates"] = deferred["deferred_candidates"]
        replayed = remember_turn(later, self.services)
        self.assertEqual(replayed["deferred_candidates"], [])

        next_session = state(session_id="next", turn_id="next-1",
                             call_date="2026-10-20")
        recalled = recall_patch(next_session, self.services)
        fact = recalled["profile"]["data"]["room_area_m2"]
        self.assertEqual(fact["value"], 25)
        self.assertEqual(fact["source"], "need")
        persisted = self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")[0]
        self.assertEqual(persisted.provenance.source_turn_ref, "need")
        self.assertEqual(persisted.times.occurred_at.isoformat(), "2026-10-15")

    def test_profile_recall_exposes_only_customer_scoped_order_references(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from ecommerce_callcenter_agent.agent.memory import recall_profile_patch

        references = (
            SimpleNamespace(ref_kind="order", external_id="ORD-123",
                            variant_sku="SKU-1", lifecycle_state="shipped",
                            result_state="committed"),
            SimpleNamespace(ref_kind="callback", external_id="CALL-456",
                            variant_sku=None, lifecycle_state=None,
                            result_state="committed"),
        )
        with patch.object(self.store, "load_commerce_refs", return_value=references):
            result = recall_profile_patch(state(), self.services)
        self.assertEqual(result["commerce"]["orders"], [{
            "order_id": "ORD-123", "variant_sku": "SKU-1", "status": "shipped"}])

    def test_a_value_the_customer_changes_supersedes_rather_than_duplicates(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        remember_turn(state(session_id="sess-002", turn_id="turn1",
                            entities=[entity("room_area_m2", 30, turn="turn1")]),
                      self.services)
        self.assertEqual(
            [f.value for f in self.recall().profile_view(CUSTOMER).facts], [30])
        self.assertEqual(
            len(self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")), 2)

    def test_an_expired_fact_is_offered_as_needing_re_confirmation(self):
        remember_turn(state(entities=[entity("delivery_area", "x")],
                            call_date="2026-02-17"), self.services)
        remember_turn(state(entities=[entity("room_area_m2", 22)],
                            call_date="2026-02-17"), self.services)
        patch = recall_patch(state(session_id="sess-002", turn_id="turn1",
                                    call_date="2027-06-01"), self.services)
        self.assertEqual(patch["profile"]["data"]["room_area_m2"]["status"], "stale")
        self.assertIn("room_area_m2 cần xác nhận lại",
                      patch["profile"]["stale_warnings"])
        self.assertIn("room_area_m2", patch["profile"]["must_not_ask"])

    def test_one_customers_memory_never_reaches_another(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        other = state(session_id="sess-002", turn_id="turn1")
        other["identity"] = {**other["identity"], "customer_ref": "C999"}
        patch = recall_patch(other, self.services)
        self.assertEqual(patch["profile"]["data"], {})


class SessionCloseTests(MemoryServicesTestCase):
    def test_a_session_with_no_episode_is_recorded_as_orphaned(self):
        close_session(state(session_id="sess-amb", resolved=False,
                            identity_status="ambiguous"), self.services,
                      candidate_count=2)
        row = self.store.load_orphan("sess-amb")
        self.assertEqual(row["identity_status_final"], "ambiguous")
        self.assertEqual(row["candidate_count"], 2)
        self.assertNotIn("customer_ref", row)

    def test_a_resolved_caller_with_nothing_stored_is_not_filed_as_unidentified(self):
        """The orphan table is for sessions whose caller was never identified.

        A known customer who stored nothing opens no episode, and filing that as an orphan
        rewrote their status to ``unresolved`` -- the table's CHECK has no other value.
        """
        close_session(state(session_id="sess-quiet"), self.services)
        self.assertIsNone(self.store.load_orphan("sess-quiet"))

    def test_an_ambiguous_caller_with_nothing_stored_is_still_recorded(self):
        """The fix must not silence the case the orphan table was built for."""
        close_session(state(session_id="sess-amb2", resolved=False,
                            identity_status="ambiguous"), self.services,
                      candidate_count=3)
        row = self.store.load_orphan("sess-amb2")
        self.assertEqual(row["identity_status_final"], "ambiguous")

    def test_pending_items_become_the_episodes_unresolved_list(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        close_session(state(pending_items=[{
            "id": "p1", "kind": "memory_deferred", "subject_ref": CUSTOMER,
            "question": "chốt màu", "proposed_value": None,
            "source_turn_id": "turn3"}]), self.services,
            summary_text="Khách hỏi điều hòa phòng 22m2, còn chờ chốt màu sơn.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        episode = self.store.load_episode_by_session("sess-001")
        self.assertEqual(episode.unresolved_items, ("chốt màu",))

    def test_a_timeout_close_yields_a_provisional_summary(self):
        remember_turn(state(entities=[entity("room_area_m2", 22)]), self.services)
        close_session(state(), self.services, close_mode=CloseMode.TIMEOUT,
                      summary_text="Khách dừng giữa câu, chưa chốt gì cả nhé.")
        episode = self.store.load_episode_by_session("sess-001")
        self.assertEqual(str(episode.summary_state), "provisional")


if __name__ == "__main__":
    unittest.main()
