"""Episodes, their event log, and the journeys that outlive them.

The three distinctions these tests are really defending are the ones a reader of the code
could easily collapse: session vs call, session vs journey, and identified vs not. Each has a
test that fails loudly if the two are merged, because merging any of them still passes the
public samples — where each call happens to fall on its own day and every caller happens to
resolve.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.episode import (
    BRIEF_EVENT_KINDS, EpisodeError, EpisodeService, event_dedup_key,
)
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, CloseMode, CommitStatus, EpisodeOutcome, EpisodeStatus, EventKind,
    JourneyStatus, Provenance, SummaryState,
)
from ecommerce_callcenter_agent.memory.sqlite_store import (
    MIGRATIONS_DIR, SqliteMemoryStore,
)

CALL_DATE = date(2026, 10, 15)
CUSTOMER = "cust-001"
SESSION = "sess-001"
SUMMARY = ("Khách hỏi điều hòa cho phòng ngủ 22m2, đã báo giá 4.890.000đ, "
           "hẹn gọi lại sau khi bàn với vợ.")


def speech(turn: str = "turn3", text: str = "em sẽ bàn với vợ rồi gọi lại") -> Provenance:
    return Provenance.model_validate({
        "source_kind": "customer_utterance", "source_session_ref": SESSION,
        "source_turn_ref": turn, "source_text": text})


def tool(outcome: str = "committed", call_ref: str = "c1",
         turn: str = "turn4") -> Provenance:
    return Provenance.model_validate({
        "source_kind": "tool_result", "source_session_ref": SESSION,
        "source_turn_ref": turn, "tool_call_ref": call_ref, "tool_outcome": outcome})


def times(day: date = CALL_DATE) -> BusinessTime:
    return BusinessTime.model_validate({
        "occurred_at": day.isoformat(), "observed_at": day.isoformat(),
        "effective_at": day.isoformat()})


class EpisodeTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.service = EpisodeService(self.store, FixedClock(CALL_DATE))
        self._operations = 0

    def op(self) -> str:
        self._operations += 1
        return f"op-{self._operations}"

    def open_episode(self, *, episode_id="ep-1", session=SESSION, channel="hotline",
                     btc_call_ref="call_1", journey_id=None):
        return self.service.open(
            episode_id=episode_id, customer_ref=CUSTOMER, business_session_ref=session,
            channel=channel, operation_id=self.op(), btc_call_ref=btc_call_ref,
            journey_id=journey_id)

    def append(self, episode, *, kind=EventKind.COMMITMENT, actor="customer",
               payload=None, provenance=None):
        return self.service.append(
            episode=episode, kind=kind, actor_kind=actor,
            payload=payload if payload is not None else {"note": "sẽ gọi lại"},
            provenance=provenance or speech(), times=times(), operation_id=self.op())


class MigrationTests(EpisodeTestCase):
    def test_the_schema_is_at_the_version_this_build_expects(self):
        self.assertEqual(self.store.schema_version(), 6)

    def test_a_version_one_database_migrates_forward_without_losing_rows(self):
        """A migration that discarded data would be a migration nobody dares run.

        Built by applying only the first migration, so this exercises the upgrade path a
        database written before ``orphan_episode`` existed will actually take.
        """
        legacy_path = Path(self._tmp.name) / "legacy.sqlite3"
        legacy = SqliteMemoryStore(legacy_path)
        self.addCleanup(legacy.close)
        legacy._conn.executescript(
            (MIGRATIONS_DIR / "001_initial.sql").read_text(encoding="utf-8"))
        legacy._conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (1, '2026-10-15')")
        self.assertEqual(legacy.schema_version(), 1)
        # Seed the old schema directly: the current writer requires migration 005.
        legacy.connection.execute(
            "INSERT INTO episode (episode_id, customer_ref, business_session_ref, "
            "channel, call_date, status, summary_state, opened_at) "
            "VALUES ('ep-old', ?, 'sess-old', 'hotline', '2026-10-15', "
            "'open', 'none', '2026-10-15T00:00:00')", (CUSTOMER,))
        legacy.connection.execute(
            "INSERT INTO operation_ledger (operation_id, customer_ref, op, commit_status, "
            "record_id, revision, authorized_actor, recorded_at) "
            "VALUES ('op-legacy', ?, 'create', 'committed', 'ep-old', 1, 'harness', "
            "'2026-10-15T00:00:00')", (CUSTOMER,))
        legacy.close()

        upgraded = SqliteMemoryStore(legacy_path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.migrate(), 6)
        self.assertIsNotNone(upgraded.load_episode_by_session("sess-old"))
        self.assertIsNone(upgraded.load_orphan("sess-old"))
        # Migration 003 rebuilds operation_ledger; losing its rows loses the only record
        # that those operations happened.
        self.assertIsNotNone(upgraded.receipt_for("op-legacy"))
        self.assertIsNone(upgraded.connection.execute(
            "SELECT payload_fingerprint FROM operation_ledger "
            "WHERE operation_id = 'op-legacy'").fetchone()[0])
        # The primary key's implicit index is asserted too: replay depends on it.
        self.assertEqual(
            {row[1] for row in upgraded._conn.execute(
                "PRAGMA index_list(operation_ledger)")},
            {"idx_ledger_write_key", "idx_ledger_customer",
             "sqlite_autoindex_operation_ledger_1"})

    def test_each_migration_is_recorded_separately(self):
        applied = [row[0] for row in self.store._conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        self.assertEqual(applied, [1, 2, 3, 4, 5, 6])


class SessionIdentityTests(EpisodeTestCase):
    def test_one_session_is_one_episode(self):
        episode, receipt = self.open_episode()
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        again, second = self.open_episode(episode_id="ep-2")
        self.assertEqual(again.episode_id, episode.episode_id)
        self.assertEqual(second.reason_code, "session_already_open")

    def test_the_trace_locator_is_not_the_session_identity(self):
        """In the public samples each call is its own day, so conflating them would pass.

        A chat session spanning two days has one ``business_session_ref`` and would get two
        call locators, which is the case that breaks if these are merged.
        """
        episode, _ = self.open_episode()
        self.assertEqual(episode.business_session_ref, SESSION)
        self.assertEqual(episode.btc_call_ref, "call_1")
        self.assertNotEqual(episode.business_session_ref, episode.btc_call_ref)

    def test_two_sessions_for_one_customer_are_two_episodes(self):
        self.open_episode()
        self.open_episode(episode_id="ep-2", session="sess-002", btc_call_ref="call_2")
        self.assertEqual(len(self.service.recent_episodes(CUSTOMER, limit=10)), 2)
        self.assertEqual(self.store.count_prior_sessions(CUSTOMER), 2)


class UnidentifiedCallerTests(EpisodeTestCase):
    def test_an_episode_cannot_be_opened_without_a_verified_customer(self):
        """An episode is where turn content accumulates, so this is the privacy boundary."""
        with self.assertRaises(EpisodeError):
            self.service.open(
                episode_id="ep-x", customer_ref="   ", business_session_ref="sess-amb",
                channel="hotline", operation_id=self.op())

    def test_an_unresolved_session_leaves_counts_and_nothing_else(self):
        self.service.record_orphan(
            business_session_ref="sess-amb", channel="hotline",
            identity_status_final="ambiguous", candidate_count=2, turn_count=4)
        row = self.store.load_orphan("sess-amb")
        self.assertEqual(row["identity_status_final"], "ambiguous")
        self.assertEqual(row["candidate_count"], 2)
        self.assertNotIn("customer_ref", row)
        self.assertIsNone(self.service.current_episode("sess-amb"))

    def test_the_candidate_list_is_a_number_not_a_list_of_other_customers(self):
        """The candidates are other people's identities; only how many of them is recorded."""
        columns = {row[1] for row in self.store._conn.execute(
            "PRAGMA table_info(orphan_episode)").fetchall()}
        self.assertIn("candidate_count", columns)
        self.assertEqual(columns & {"customer_ref", "candidate_ids", "payload",
                                    "summary_text"}, set())

    def test_a_sweeper_closing_the_same_abandoned_session_twice_is_harmless(self):
        for turns in (4, 6):
            self.service.record_orphan(
                business_session_ref="sess-amb", channel="chat_fanpage",
                identity_status_final="unresolved", candidate_count=0, turn_count=turns)
        self.assertEqual(self.store.load_orphan("sess-amb")["turn_count"], 6)


class ClosingTests(EpisodeTestCase):
    def test_an_explicit_close_produces_a_final_summary(self):
        episode, _ = self.open_episode()
        closed, receipt = self.service.close(
            episode=episode, close_mode=CloseMode.EXPLICIT, operation_id=self.op(),
            summary_text=SUMMARY, outcome=EpisodeOutcome.HEN_GOI_LAI,
            unresolved_items=("chốt màu",))
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        self.assertIs(closed.status, EpisodeStatus.CLOSED)
        self.assertIs(closed.summary_state, SummaryState.FINAL)
        self.assertEqual(closed.unresolved_items, ("chốt màu",))

    def test_the_ledger_tells_an_open_apart_from_a_close(self):
        """Otherwise an audit reads one call as opened twice and never ended.

        The ledger is the only record that an operation happened, so two rows describing the
        same episode identically cannot be told apart by the reader it exists for.
        """
        episode, open_receipt = self.open_episode()
        _, close_receipt = self.service.close(
            episode=episode, close_mode=CloseMode.EXPLICIT, operation_id=self.op(),
            summary_text=SUMMARY, outcome=EpisodeOutcome.HEN_GOI_LAI)
        rows = self.store._conn.execute(
            "SELECT op, record_id FROM operation_ledger WHERE record_id = ? "
            "ORDER BY recorded_at, operation_id", (episode.episode_id,)).fetchall()
        self.assertEqual([row["op"] for row in rows], ["create", "close"])
        self.assertEqual(open_receipt.op, "create")
        self.assertEqual(close_receipt.op, "close")

    def test_closing_an_episode_adds_no_entry_to_the_btc_trace(self):
        """``memory_writes`` is about facts; an episode row carries no export key."""
        from ecommerce_callcenter_agent.memory.projections import memory_writes_from

        episode, _ = self.open_episode()
        _, receipt = self.service.close(
            episode=episode, close_mode=CloseMode.EXPLICIT, operation_id=self.op(),
            summary_text=SUMMARY, outcome=EpisodeOutcome.HEN_GOI_LAI)
        self.assertEqual(memory_writes_from(self.store, (receipt,)), [])

    def test_a_sweeper_timeout_produces_a_provisional_summary_not_a_final_one(self):
        """A chat that stopped mid-sentence has no finished account of itself to offer."""
        episode, _ = self.open_episode(channel="chat_fanpage")
        closed, _ = self.service.close(
            episode=episode, close_mode=CloseMode.TIMEOUT, operation_id=self.op(),
            summary_text=SUMMARY)
        self.assertIs(closed.summary_state, SummaryState.PROVISIONAL)

    def test_a_close_with_no_summary_says_so_rather_than_inventing_one(self):
        episode, _ = self.open_episode()
        closed, _ = self.service.close(
            episode=episode, close_mode=CloseMode.HANDOFF, operation_id=self.op())
        self.assertIs(closed.summary_state, SummaryState.NONE)
        self.assertIsNone(closed.summary_text)

    def test_a_summary_the_handoff_brief_could_not_carry_is_refused(self):
        """20..800 is the ``conversation_summary`` bound; outside it the brief fails schema."""
        episode, _ = self.open_episode()
        for text in ("ngắn", "x" * 801):
            with self.subTest(length=len(text)):
                with self.assertRaises(ValidationError):
                    self.service.close(episode=episode, close_mode=CloseMode.EXPLICIT,
                                       operation_id=self.op(), summary_text=text)

    def test_closing_twice_is_refused_rather_than_silently_reclosing(self):
        episode, _ = self.open_episode()
        closed, _ = self.service.close(
            episode=episode, close_mode=CloseMode.EXPLICIT, operation_id=self.op(),
            summary_text=SUMMARY, outcome=EpisodeOutcome.CHOT_DON)
        with self.assertRaises(EpisodeError):
            self.service.close(episode=closed, close_mode=CloseMode.EXPLICIT,
                               operation_id=self.op(), summary_text=SUMMARY)

    def test_a_crashed_session_stays_open_with_its_events_intact(self):
        """Nothing closes it, and the events already committed are still there."""
        episode, _ = self.open_episode()
        self.append(episode)
        still_open = self.service.current_episode(SESSION)
        self.assertIs(still_open.status, EpisodeStatus.OPEN)
        self.assertIs(still_open.summary_state, SummaryState.NONE)
        self.assertEqual(len(self.store.load_events((episode.episode_id,))), 1)

    def test_only_the_graded_outcome_vocabulary_is_accepted(self):
        episode, _ = self.open_episode()
        for outcome in EpisodeOutcome:
            with self.subTest(outcome=outcome):
                fresh, _ = self.service.open(
                    episode_id=f"ep-{outcome}", customer_ref=CUSTOMER,
                    business_session_ref=f"sess-{outcome}", channel="hotline",
                    operation_id=self.op())
                _, receipt = self.service.close(
                    episode=fresh, close_mode=CloseMode.EXPLICIT,
                    operation_id=self.op(), summary_text=SUMMARY, outcome=outcome)
                self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)


class EventLogTests(EpisodeTestCase):
    def test_ordinals_start_at_one_and_run_in_order(self):
        episode, _ = self.open_episode()
        for turn in ("turn3", "turn5", "turn7"):
            self.append(episode, provenance=speech(turn), payload={"note": turn})
        events = self.store.load_events((episode.episode_id,))
        self.assertEqual([event.seq for event in events], [1, 2, 3])

    def test_replaying_a_turn_appends_once(self):
        episode, _ = self.open_episode()
        first = self.append(episode)
        replay = self.append(episode)
        self.assertTrue(first.appended)
        self.assertFalse(replay.appended)
        self.assertEqual(replay.reason_code, "already_recorded")
        self.assertEqual(len(self.store.load_events((episode.episode_id,))), 1)

    def test_one_turn_may_produce_two_events_of_different_kinds(self):
        """An objection and a commitment in one breath are two events, not one.

        Keying dedup on the turn alone would drop the second, which is why the payload is
        part of the key for anything that did not come from a tool.
        """
        episode, _ = self.open_episode()
        self.append(episode, kind=EventKind.OBJECTION, payload={"note": "đắt quá"})
        second = self.append(episode, kind=EventKind.COMMITMENT,
                             payload={"note": "để em bàn đã"})
        self.assertTrue(second.appended)
        self.assertEqual(len(self.store.load_events((episode.episode_id,))), 2)

    def test_the_same_tool_call_observed_twice_is_one_event(self):
        episode, _ = self.open_episode()
        self.append(episode, kind=EventKind.TOOL_CONFIRMED, actor="tool",
                    payload={"topic": "inventory"}, provenance=tool())
        again = self.append(episode, kind=EventKind.TOOL_CONFIRMED, actor="tool",
                            payload={"topic": "inventory, lần hai"}, provenance=tool())
        self.assertFalse(again.appended)

    def test_a_timeout_cannot_be_filed_as_a_confirmation(self):
        """A tool that never answered did not succeed, whatever the agent then said."""
        episode, _ = self.open_episode()
        with self.assertRaises(EpisodeError):
            self.append(episode, kind=EventKind.TOOL_CONFIRMED, actor="tool",
                        payload={}, provenance=tool(outcome="unknown"))

    def test_an_unknown_outcome_is_recorded_as_unknown(self):
        episode, _ = self.open_episode()
        result = self.append(episode, kind=EventKind.TOOL_UNKNOWN, actor="tool",
                             payload={"topic": "order"},
                             provenance=tool(outcome="unknown", call_ref="c9"))
        self.assertTrue(result.appended)
        self.assertEqual(result.event.provenance.tool_outcome, "unknown")

    def test_the_agents_own_words_never_report_a_tool_success(self):
        episode, _ = self.open_episode()
        agent = Provenance.model_validate({
            "source_kind": "agent_claim", "source_session_ref": SESSION,
            "source_turn_ref": "turn6", "source_text": "em đã tạo đơn cho anh rồi"})
        with self.assertRaises(EpisodeError):
            self.append(episode, kind=EventKind.TOOL_CONFIRMED, actor="agent",
                        payload={}, provenance=agent)

    def test_the_turn_ordinal_is_carried_for_the_trace(self):
        episode, _ = self.open_episode()
        result = self.append(episode, provenance=speech("turn7"))
        self.assertEqual(result.event.btc_turn_ordinal, 7)

    def test_the_brief_reads_six_kinds_and_not_the_ones_profile_already_holds(self):
        episode, _ = self.open_episode()
        self.append(episode, kind=EventKind.OBJECTION, payload={"note": "đắt"})
        self.append(episode, kind=EventKind.PREFERENCE_CONFIRMED,
                    payload={"note": "thích màu xanh"})
        self.append(episode, kind=EventKind.QUOTE_ISSUED, actor="agent",
                    payload={"note": "4.890.000đ"},
                    provenance=Provenance.model_validate({
                        "source_kind": "agent_claim", "source_session_ref": SESSION,
                        "source_turn_ref": "turn8"}))
        for_brief = self.service.events_for_brief((episode.episode_id,))
        self.assertEqual([event.kind for event in for_brief], [EventKind.OBJECTION])
        self.assertNotIn(EventKind.PREFERENCE_CONFIRMED, BRIEF_EVENT_KINDS)
        self.assertNotIn(EventKind.QUOTE_ISSUED, BRIEF_EVENT_KINDS)

    def test_an_append_that_lost_the_race_for_an_ordinal_retries(self):
        """Two writers can read the same next ordinal; the index refuses one of them.

        The stale read is forced rather than hoped for: handing the service an ordinal that
        is already taken is exactly what a writer sees when another commits in the window
        between its read and its insert.
        """
        episode, _ = self.open_episode()
        self.append(episode, payload={"note": "first"})

        honest = self.store.next_event_seq
        stale_reads = []

        def stale_once(episode_id: str) -> int:
            stale_reads.append(episode_id)
            return 1 if len(stale_reads) == 1 else honest(episode_id)

        self.store.next_event_seq = stale_once
        self.addCleanup(lambda: setattr(self.store, "next_event_seq", honest))

        result = self.append(episode, provenance=speech("turn9"), payload={"note": "second"})
        self.assertEqual(len(stale_reads), 2, "the first ordinal should have been refused")
        self.assertTrue(result.appended)
        self.assertEqual(result.event.seq, 2)

    def test_an_append_that_keeps_losing_gives_up_and_says_so(self):
        """Three losses in a row is a different bug, so it is reported rather than retried."""
        episode, _ = self.open_episode()
        self.append(episode, payload={"note": "first"})
        honest = self.store.next_event_seq
        self.store.next_event_seq = lambda episode_id: 1
        self.addCleanup(lambda: setattr(self.store, "next_event_seq", honest))
        result = self.append(episode, provenance=speech("turn9"), payload={"note": "second"})
        self.assertFalse(result.appended)
        self.assertEqual(result.reason_code, "seq_contention")


class DedupKeyTests(unittest.TestCase):
    def test_a_tool_event_is_keyed_by_its_call(self):
        first = event_dedup_key(SESSION, EventKind.TOOL_CONFIRMED, tool_call_ref="c1",
                                payload={"topic": "inventory"})
        again = event_dedup_key(SESSION, EventKind.TOOL_CONFIRMED, tool_call_ref="c1",
                                payload={"topic": "something else entirely"})
        self.assertEqual(first, again)

    def test_two_sessions_cannot_collide(self):
        self.assertNotEqual(
            event_dedup_key("sess-001", EventKind.COMMITMENT, source_turn_ref="turn3"),
            event_dedup_key("sess-002", EventKind.COMMITMENT, source_turn_ref="turn3"))

    def test_the_payload_distinguishes_two_events_of_one_kind_in_one_turn(self):
        self.assertNotEqual(
            event_dedup_key(SESSION, EventKind.OBJECTION, source_turn_ref="turn3",
                            payload={"note": "đắt quá"}),
            event_dedup_key(SESSION, EventKind.OBJECTION, source_turn_ref="turn3",
                            payload={"note": "chưa cần gấp"}))


class JourneyTests(EpisodeTestCase):
    def test_closing_a_session_does_not_close_the_journey(self):
        """§6.1 verbatim: ending a session does not end the need."""
        episode, _ = self.open_episode()
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        journey, _ = self.service.attach_episode(
            journey=journey, episode=episode, operation_id=self.op())
        self.service.close(episode=episode, close_mode=CloseMode.EXPLICIT,
                           operation_id=self.op(), summary_text=SUMMARY,
                           outcome=EpisodeOutcome.HEN_GOI_LAI)
        still_open = self.service.open_journeys(CUSTOMER)
        self.assertEqual([j.journey_id for j in still_open], ["j-1"])
        self.assertEqual(still_open[0].episode_ids, (episode.episode_id,))

    def test_one_journey_spans_two_sessions_on_two_channels(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="may-loc-khong-khi",
            operation_id=self.op())
        first, _ = self.open_episode(channel="chat_fanpage")
        second, _ = self.open_episode(episode_id="ep-2", session="sess-002",
                                      channel="hotline", btc_call_ref="call_2")
        for episode in (first, second):
            journey, _ = self.service.attach_episode(
                journey=journey, episode=episode, operation_id=self.op())
        self.assertEqual(journey.episode_ids, ("ep-1", "ep-2"))

    def test_attaching_the_same_episode_twice_writes_nothing(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        episode, _ = self.open_episode()
        journey, _ = self.service.attach_episode(
            journey=journey, episode=episode, operation_id=self.op())
        _, receipt = self.service.attach_episode(
            journey=journey, episode=episode, operation_id=self.op())
        self.assertIsNone(receipt)

    def test_a_transition_must_name_what_caused_it(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        with self.assertRaises(EpisodeError):
            self.service.advance_journey(
                journey=journey, status=JourneyStatus.ORDERED, operation_id=self.op(),
                transition_source="  ")

    def test_all_seven_statuses_are_reachable(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        for status in JourneyStatus:
            with self.subTest(status=status):
                journey, receipt = self.service.advance_journey(
                    journey=journey, status=status, operation_id=self.op(),
                    transition_source=f"event:{status}")
                self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
                self.assertIs(journey.status, status)

    def test_a_blocker_is_recorded_with_the_journey_not_lost_with_the_session(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        journey, _ = self.service.advance_journey(
            journey=journey, status=JourneyStatus.WAITING_DECISION,
            operation_id=self.op(), transition_source="event:e-12",
            blocker={"key": "objection.needs_spouse_approval", "value": True},
            pending_action="chốt SKU khi khách xác nhận")
        reloaded = self.service.open_journeys(CUSTOMER)[0]
        self.assertEqual(reloaded.blocker["key"], "objection.needs_spouse_approval")
        self.assertEqual(reloaded.pending_action, "chốt SKU khi khách xác nhận")

    def test_a_closed_journey_leaves_the_open_window(self):
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        self.service.advance_journey(
            journey=journey, status=JourneyStatus.DECLINED, operation_id=self.op(),
            transition_source="event:e-20", close=True)
        self.assertEqual(self.service.open_journeys(CUSTOMER), ())

    def test_the_brief_window_is_the_two_most_recent_open_journeys(self):
        for index in (1, 2, 3):
            self.service.open_journey(
                journey_id=f"j-{index}", customer_ref=CUSTOMER,
                need_scope=f"need-{index}", operation_id=self.op())
        self.assertEqual(len(self.service.open_journeys(CUSTOMER)), 2)

    def test_going_cold_is_asked_at_read_time_not_written_in_the_background(self):
        """A replayed scenario must answer the same way whatever today's date is."""
        journey, _ = self.service.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id=self.op())
        self.assertFalse(self.service.is_cold(journey))
        later = EpisodeService(self.store, FixedClock(date(2027, 3, 1)))
        self.assertTrue(later.is_cold(later.open_journeys(CUSTOMER)[0]))
        self.assertIs(self.service.open_journeys(CUSTOMER)[0].status,
                      JourneyStatus.CONSULTING)


if __name__ == "__main__":
    unittest.main()
