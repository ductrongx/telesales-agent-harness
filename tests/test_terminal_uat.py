"""The terminal the owner uses to accept this work by hand.

These tests do not replace that. A model answering naturally, using what it was given and not
asking twice, is a judgement a person makes; what can be locked here is that the terminal does
not lie to them — no private memory before identity resolves, no raw phone number on screen,
no inspection command reaching the model as if a customer had typed it, and a new call that
clears working memory without touching the store.

The inspection panels are rendered against hand-built state rather than a live conversation,
because the question is what they are allowed to show, and that has to hold whatever the model
happened to say.
"""
import io
import json
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from rich.console import Console

import scripts.chat_memory as chat
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.memory.models import CloseMode, EpisodeOutcome
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C001"
SKU = "SKU-AP-X"
CALL_A = "2026-10-20"


def render(renderable) -> str:
    """What a reader actually sees, with the markup resolved."""
    buffer = io.StringIO()
    Console(file=buffer, width=200, no_color=True, legacy_windows=False).print(renderable)
    return buffer.getvalue()


def args(**extra):
    base = dict(session="call-a", date=CALL_A, phone="<redacted>", name="Khách",
                customer=None, turns=0, baseline=False)
    return SimpleNamespace(**{**base, **extra})


def state(**extra):
    base = {
        "session_id": "call-a", "turn_id": "t1",
        "identity": {"status": "resolved", "customer_ref": CUSTOMER, "reason": "unique",
                     "identifiers": {}, "matches": []},
        "working_slots": {
            "session:self/product": {"name": "product", "scope": "session:self",
                                     "value": SKU, "status": "confirmed",
                                     "evidence": ["lấy SKU-AP-X"], "source_turn_id": "t1"},
            "session:self/room_area_m2": {"name": "room_area_m2", "scope": "session:self",
                                          "value": 25, "status": "stated",
                                          "evidence": ["phòng 25 mét vuông"],
                                          "source_turn_id": "t1"}},
        "confirmed_slots": {}, "cart": [], "quote_snapshot": None,
        "conversation_summary": "", "summary_meta": None, "call_date": CALL_A,
    }
    return {**base, **extra}


class CommandContractTests(unittest.TestCase):
    """What the REPL treats as a command, and what it sends to the model."""

    def test_every_documented_command_is_listed_for_the_tester(self):
        listed = {name for name, _ in chat.COMMANDS}
        self.assertLessEqual({"/status", "/working", "/memory", "/trace", "/newcall",
                              "/brief", "/close", "/quit"}, listed)
        rendered = render(chat.help_table())
        for name in listed:
            self.assertIn(name, rendered)

    def test_the_command_list_and_the_loop_agree(self):
        """A command in the help that the loop does not handle would be answered by the
        model as though a customer had typed it, which is how "/clone" once reached it.
        """
        source = Path(chat.__file__).read_text(encoding="utf-8")
        handled = source[source.index("async def _loop"):]
        for name, _ in chat.COMMANDS:
            self.assertIn(f'== "{name}"', handled, f"{name} is listed but not handled")

    def test_an_unknown_command_is_refused_after_the_real_ones(self):
        """Order matters and it bit once: placed first, the guard swallowed /close."""
        source = Path(chat.__file__).read_text(encoding="utf-8")
        loop = source[source.index("async def _loop"):]
        self.assertGreater(loop.index('message.startswith("/")'),
                           max(loop.index(f'== "{name}"') for name, _ in chat.COMMANDS))


class AuthorizationTests(unittest.TestCase):
    """``/memory`` is the one command that could leak another person's history."""

    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "uat.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)

    def test_an_unresolved_identity_is_refused_not_shown_empty(self):
        for status in ("unresolved", "not_found", "error"):
            with self.subTest(status=status):
                shown = render(chat.memory_panel(self.services, args(), None, status))
                self.assertIn("không hiển thị bộ nhớ riêng", shown)

    def test_an_ambiguous_identity_is_refused_even_with_a_candidate_in_hand(self):
        """Ambiguous means the resolver found several records and chose none. A candidate's
        reference is not a subject, and printing their history is the leak the identity
        boundary exists to stop.
        """
        shown = render(chat.memory_panel(self.services, args(), CUSTOMER, "ambiguous"))
        self.assertIn("không hiển thị bộ nhớ riêng", shown)
        self.assertNotIn("Profile", shown)

    def test_the_baseline_has_no_memory_view_at_all(self):
        shown = render(chat.memory_panel(None, args(), CUSTOMER, "resolved"))
        self.assertIn("baseline", shown.lower())

    def test_a_resolved_identity_sees_the_four_tiers(self):
        shown = render(chat.memory_panel(self.services, args(), CUSTOMER, "resolved"))
        for heading in ("Profile", "Episodic", "Journey", "QuoteHistory"):
            self.assertIn(heading, shown)

    def test_a_past_quote_is_labelled_as_not_the_current_price(self):
        # Rich wraps a long title, so the rendered text is compared with its whitespace
        # collapsed rather than character for character.
        shown = " ".join(render(
            chat.memory_panel(self.services, args(), CUSTOMER, "resolved")).split())
        self.assertIn("KHÔNG phải giá hiện hành", shown)


class WorkingViewTests(unittest.TestCase):
    def test_the_view_is_the_projection_the_model_gets_not_the_state(self):
        shown = render(chat.working_panel(state()))
        self.assertIn(SKU, shown)
        self.assertIn("room_area_m2", shown)
        # Scope keys and evidence quotes stay out, exactly as they do from the prompt.
        self.assertNotIn("session:self/", shown)
        self.assertNotIn("phòng 25 mét vuông", shown)

    def test_a_session_with_no_turns_says_so_rather_than_rendering_blanks(self):
        self.assertIn("Chưa có lượt nào", render(chat.working_panel({})))

    def test_a_stated_value_is_not_shown_as_confirmed(self):
        shown = render(chat.working_panel(state()))
        confirmed = shown.split("đã xác nhận")[1].split("mới nhắc")[0]
        self.assertNotIn("room_area_m2", confirmed)


class StatusViewTests(unittest.TestCase):
    def test_the_status_line_never_prints_the_phone_number(self):
        """The number is in the CRM seed, the evidence guard scans the tree for it, and a
        terminal is the easiest place for it to reach a screenshot.
        """
        shown = render(chat.status_panel(args(phone="0901234567"), Path("uat.sqlite3"),
                                         state(), True, True))
        self.assertNotIn("0901234567", shown)

    def test_the_mode_is_named_rather_than_implied(self):
        self.assertIn("baseline", render(chat.status_panel(
            args(baseline=True), Path("uat.sqlite3"), state(), False, True)))
        self.assertIn("full", render(chat.status_panel(
            args(), Path("uat.sqlite3"), state(), True, True)))

    def test_an_identity_that_has_not_resolved_is_reported_as_such(self):
        unresolved = state(identity={"status": "ambiguous", "customer_ref": None,
                                     "reason": "multiple_matches", "identifiers": {},
                                     "matches": []})
        shown = render(chat.status_panel(args(), Path("uat.sqlite3"), unresolved, True, True))
        self.assertIn("ambiguous", shown)
        self.assertIn("chưa chốt", shown)


class TraceViewTests(unittest.TestCase):
    def test_no_turn_yet_is_said_plainly(self):
        self.assertIn("Chưa có lượt nào", render(chat.trace_panel(None, None)))

    def test_the_trace_reports_what_ran_and_what_was_written(self):
        shown = render(chat.trace_panel({
            "turn": 3, "status": "completed", "identity_status": "resolved",
            "customer_ref": CUSTOMER, "tools": ["pricing.get_quote"],
            "total_ms": 2613.0, "read_ms": 0.4, "write_ms": 9.3,
            "writes": [{"verdict": "committed", "candidate": "c1", "op": "create",
                        "revision": 1, "reason": None}],
            "facts_used": ["room_area_m2"]}, None))
        self.assertIn("pricing.get_quote", shown)
        self.assertIn("committed", shown)
        self.assertIn("room_area_m2", shown)

    def test_a_turn_that_wrote_nothing_says_nothing_rather_than_implying_a_write(self):
        shown = render(chat.trace_panel({
            "turn": 1, "status": "completed", "identity_status": "unresolved",
            "customer_ref": None, "tools": [], "total_ms": 1200.0, "read_ms": 0.0,
            "write_ms": 0.0, "writes": [], "facts_used": None}, None))
        self.assertIn("không ghi gì", shown)
        self.assertIn("không gọi tool nào", shown)

    def test_facts_used_counts_only_what_the_reply_actually_carried(self):
        """The same question the grader asks, borrowed from the evaluation layer so the two
        answers cannot drift apart: was memory *used*, not was it available.
        """
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SqliteMemoryStore(Path(tmp.name) / "uat.sqlite3")
        self.addCleanup(store.close)
        store.migrate()
        services = MemoryServices(store=store)
        self.assertEqual(
            chat.facts_surfaced(services, args(), CUSTOMER, "Dạ em nghe ạ.", []), [])
        # No subject means the question cannot be asked, which is not the same as "none".
        self.assertIsNone(chat.facts_surfaced(services, args(), None, "bất kỳ", []))
        self.assertIsNone(chat.facts_surfaced(None, args(), CUSTOMER, "bất kỳ", []))


class WriteRowTests(unittest.TestCase):
    """What the terminal says a turn wrote.

    An event candidate is receipted by the events list, not by its own outcome, so rendering
    that outcome as a verdict produced a "refused" line with no reason for every tool the
    turn ran -- beside the "committed" line for the very same append. A tester reading
    ``ghi=2/3`` was told a write had failed when none had, which is exactly the kind of
    thing that makes a hand test conclude memory is broken.
    """

    @staticmethod
    def _result(outcomes, events=()):
        return SimpleNamespace(outcomes=list(outcomes), events=list(events))

    @staticmethod
    # Not ``_outcome``: ``unittest.TestCase`` already owns that attribute, and
    # shadowing it makes every call here raise "not callable".
    def _candidate(candidate, *, committed, receipt=None, decision=None,
                 admitted="accept", reason=None):
        from ecommerce_callcenter_agent.memory.models import AdmissionDecision

        return SimpleNamespace(
            candidate_id=candidate, committed=committed, receipt=receipt,
            decision=decision, reason_code=reason,
            admission=SimpleNamespace(decision=AdmissionDecision(admitted)))

    def test_an_accepted_event_candidate_is_reported_once_by_its_append(self):
        rows = chat._write_rows(self._result(
            [self._candidate("cand-fact", committed=True,
                           receipt=SimpleNamespace(op="create", revision=1)),
             self._candidate("cand-event#0", committed=False)],
            [SimpleNamespace(appended=True, reason_code=None)]))
        self.assertEqual([row["verdict"] for row in rows], ["committed", "committed"])
        self.assertNotIn("cand-event#0", [row["candidate"] for row in rows])

    def test_a_real_refusal_is_still_reported_with_its_reason(self):
        from ecommerce_callcenter_agent.memory.models import AdmissionDecision

        rows = chat._write_rows(self._result([
            self._candidate("cand-size", committed=False,
                          admitted=AdmissionDecision.REJECT.value,
                          reason="value_type_mismatch")]))
        self.assertEqual(rows, [{"verdict": "refused", "candidate": "cand-size",
                                 "op": None, "revision": None,
                                 "reason": "value_type_mismatch"}])

    def test_an_append_that_failed_is_not_hidden(self):
        rows = chat._write_rows(self._result(
            [], [SimpleNamespace(appended=False, reason_code="no_open_episode")]))
        self.assertEqual(rows, [{"verdict": "refused", "candidate": "event",
                                 "op": "append", "revision": None,
                                 "reason": "no_open_episode"}])


class RestartTests(unittest.TestCase):
    """A second process, the same SQLite file, a different session."""

    def test_a_new_store_over_the_same_file_reads_what_the_first_one_wrote(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "uat.sqlite3"

        first = SqliteMemoryStore(path)
        first.migrate()
        services = MemoryServices(store=first)
        engine = services.write_engine(date.fromisoformat(CALL_A))
        episode, _ = engine.episodes.open(
            episode_id="ep-call-a", customer_ref=CUSTOMER,
            business_session_ref="call-a", channel="hotline",
            operation_id="open|call-a")
        engine.episodes.close(
            episode=episode, close_mode=CloseMode.EXPLICIT, operation_id="close|call-a",
            summary_text="Tư vấn máy lọc, khách hẹn gọi lại sau.",
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        first.close()

        # A new process would do exactly this: open the same file, nothing else carried over.
        second = SqliteMemoryStore(path)
        self.addCleanup(second.close)
        reopened = MemoryServices(store=second)
        brief = reopened.recall_engine("2026-10-24").call_brief(
            customer_ref=CUSTOMER, customer_phone=None, customer_name="Khách")
        self.assertTrue(brief["is_returning"])
        self.assertEqual(brief["last_session"]["session_id"], "call-a")
        self.assertIn("hẹn gọi lại", brief["last_session"]["summary"])

    def test_a_fresh_session_id_is_a_fresh_working_memory(self):
        """``/newcall`` changes the session id, which is the checkpoint thread id. Working
        memory is keyed by it, so a new call starts empty without the store being touched.
        """
        from ecommerce_callcenter_agent.agent.working import working_projection

        first = working_projection(state())
        self.assertEqual(first["current_product"], SKU)
        self.assertEqual(working_projection({})["current_product"], None)


class ReportedTurnTests(unittest.TestCase):
    def test_a_recorded_turn_carries_no_message_text_into_the_trace_file(self):
        """``/report`` and the sidecar file are the two places a transcript could escape.
        The sidecar keeps the text on purpose for the operator's own terminal; this test
        pins that the write path is the only one, so a future change has to notice.
        """
        source = Path(chat.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count("_record_turn(trace_path"), 2)
        self.assertIn('"message": message', source)


if __name__ == "__main__":
    unittest.main()
