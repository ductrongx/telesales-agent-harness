"""Every branch of the L4 decision table, against a real store.

The table in ``docs/MEMORY.md`` §4 has six outcomes and the project has already been
bitten by two of them being conflated, so each one gets its own named test rather than a loop
over a parameter list: when one breaks, the failure should say which rule broke.

These are integration tests on purpose. Reconciliation reads the current row before deciding,
so a mocked store would be asserting that the service calls a method, not that it decides
correctly against what SQLite actually holds — including the partial unique index that makes
"one current row per key" true in the first place.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, CommitStatus, ConfirmationStatus, LifecycleStatus, Provenance, WriteOp,
)
from ecommerce_callcenter_agent.memory.profile import (
    ProfileService, canonical_value, make_write_key,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = date(2026, 10, 15)
CUSTOMER = "cust-001"
SESSION = "sess-001"


def speech(turn: str = "turn3", text: str = "nhà em khoảng 22 mét vuông") -> Provenance:
    return Provenance.model_validate({
        "source_kind": "customer_utterance", "source_session_ref": SESSION,
        "source_turn_ref": turn, "source_text": text})


def times(effective: date = CALL_DATE) -> BusinessTime:
    return BusinessTime.model_validate({
        "occurred_at": effective.isoformat(), "observed_at": effective.isoformat(),
        "effective_at": effective.isoformat()})


class ProfileServiceTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.service = ProfileService(self.store, FixedClock(CALL_DATE))
        self._operations = 0

    def propose(self, *, key="trait.room_area_m2", value=22,
                confirmation=ConfirmationStatus.STATED, turn="turn3",
                effective=CALL_DATE, provenance=None):
        self._operations += 1
        return self.service.decide(
            customer_ref=CUSTOMER, canonical_key=key, value=value,
            confirmation_status=confirmation,
            provenance=provenance or speech(turn),
            times=times(effective), operation_id=f"op-{self._operations}",
            btc_call_ref="call_1")

    def write(self, **kwargs):
        decision = self.propose(**kwargs)
        return decision, self.service.apply(decision)

    def dispute(self, *, key="trait.room_area_m2", turn="turn7"):
        self._operations += 1
        decision = self.service.dispute(
            customer_ref=CUSTOMER, canonical_key=key,
            provenance=speech(turn, "không, em nói sai"), times=times(),
            operation_id=f"op-{self._operations}", btc_call_ref="call_1")
        return decision, self.service.apply(decision)


class DecisionTableTests(ProfileServiceTestCase):
    def test_no_row_yet_is_a_create(self):
        decision, receipt = self.write()
        self.assertIs(decision.op, WriteOp.CREATE)
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        self.assertEqual(receipt.revision, 1)

    def test_the_same_value_at_the_same_confirmation_writes_nothing(self):
        self.write()
        decision, receipt = self.write(turn="turn5")
        self.assertIs(decision.op, WriteOp.NO_OP)
        self.assertEqual(decision.reason_code, "already_known")
        self.assertIsNone(receipt)

    def test_the_same_value_confirmed_later_is_a_promotion_not_a_no_op(self):
        """The rule the first design review got wrong, and the reason for the pair key.

        A customer stating 22 and confirming 22 a turn later has changed the record even
        though the value is identical: confirmation is what lets the agent act on it.
        """
        self.write()
        decision, receipt = self.write(turn="turn5",
                                       confirmation=ConfirmationStatus.CONFIRMED)
        self.assertIs(decision.op, WriteOp.PROMOTE)
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        self.assertEqual(receipt.revision, 2)

    def test_a_promotion_projects_to_set_because_no_value_was_replaced(self):
        self.write()
        decision, _ = self.write(turn="turn5", confirmation=ConfirmationStatus.CONFIRMED)
        self.assertEqual(decision.op.btc_trace_op(), "set")

    def test_a_later_mention_does_not_demote_a_confirmed_value(self):
        self.write(confirmation=ConfirmationStatus.CONFIRMED)
        decision, receipt = self.write(turn="turn7", confirmation=ConfirmationStatus.STATED)
        self.assertIs(decision.op, WriteOp.NO_OP)
        self.assertIsNone(receipt)
        current = self.service.current_fact(CUSTOMER, "trait.room_area_m2")
        self.assertIs(current.confirmation_status, ConfirmationStatus.CONFIRMED)

    def test_a_different_value_supersedes(self):
        self.write()
        decision, receipt = self.write(turn="turn7", value=30)
        self.assertIs(decision.op, WriteOp.SUPERSEDE)
        self.assertEqual(decision.op.btc_trace_op(), "supersede")
        self.assertEqual(receipt.superseded_id, decision.current.fact_id)
        self.assertEqual(
            self.service.current_fact(CUSTOMER, "trait.room_area_m2").value, 30)

    def test_a_mention_contradicting_a_confirmed_value_is_deferred_not_applied(self):
        """W-case from the design: the turn asks which is right instead of guessing."""
        self.write(confirmation=ConfirmationStatus.CONFIRMED)
        decision, receipt = self.write(turn="turn7", value=30)
        self.assertIs(decision.op, WriteOp.DEFER)
        self.assertEqual(decision.reason_code, "conflict_with_confirmed")
        self.assertIsNone(receipt)
        self.assertEqual(
            self.service.current_fact(CUSTOMER, "trait.room_area_m2").value, 22)

    def test_the_deferred_candidate_lands_once_it_comes_back_confirmed(self):
        self.write(confirmation=ConfirmationStatus.CONFIRMED)
        self.write(turn="turn7", value=30)
        decision, receipt = self.write(turn="turn9", value=30,
                                       confirmation=ConfirmationStatus.CONFIRMED)
        self.assertIs(decision.op, WriteOp.SUPERSEDE)
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)

    def test_a_stale_confirmed_value_does_not_block_a_new_one(self):
        """Group 2 requires re-confirming when stale, so a stale row cannot veto an update.

        A confirmed delivery area from eight months ago has expired by the call date, and the
        whole point of the TTL is that the customer gets asked again.
        """
        self.write(key="logistics.delivery_area",
                   value={"province": "Hà Nội", "district": "Cầu Giấy"},
                   confirmation=ConfirmationStatus.CONFIRMED,
                   effective=date(2026, 2, 1))
        decision, receipt = self.write(
            key="logistics.delivery_area", turn="turn7",
            value={"province": "Hà Nội", "district": "Đống Đa"})
        self.assertIs(decision.op, WriteOp.SUPERSEDE)
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)

    def test_restating_a_disputed_value_brings_it_back_up(self):
        """Denial is a step down the same scale, not a separate universe.

        The customer said 22, denied it, then said 22 again. Treating ``disputed`` as outside
        the ordering would make the restatement a no-op and leave the fact unusable forever.
        """
        self.write()
        self.dispute()
        decision, receipt = self.write(turn="turn9")
        self.assertIs(decision.op, WriteOp.PROMOTE)
        self.assertIs(
            self.service.current_fact(CUSTOMER, "trait.room_area_m2").confirmation_status,
            ConfirmationStatus.STATED)


class DisputeTests(ProfileServiceTestCase):
    def test_a_denied_fact_keeps_its_value_and_stops_being_usable(self):
        """Dropping the value would invite the same question again as if nothing was said."""
        self.write()
        decision, receipt = self.dispute()
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        current = self.service.current_fact(CUSTOMER, "trait.room_area_m2")
        self.assertEqual(current.value, 22)
        self.assertIs(current.confirmation_status, ConfirmationStatus.DISPUTED)
        self.assertFalse(current.is_usable_as_current)

    def test_a_dispute_cannot_arrive_through_the_candidate_path(self):
        """``decide`` sees the same value at a lower confirmation and answers no-op.

        That is the correct answer for a proposed value, and the reason a denial needs its
        own entry point rather than a branch there.
        """
        self.write()
        decision = self.propose(turn="turn9", confirmation=ConfirmationStatus.DISPUTED)
        self.assertIs(decision.op, WriteOp.NO_OP)

    def test_disputing_twice_writes_once(self):
        self.write()
        self.dispute()
        decision, receipt = self.dispute(turn="turn11")
        self.assertIs(decision.op, WriteOp.NO_OP)
        self.assertEqual(decision.reason_code, "already_disputed")
        self.assertIsNone(receipt)

    def test_disputing_something_never_stored_is_not_an_error(self):
        decision, receipt = self.dispute()
        self.assertIs(decision.op, WriteOp.NO_OP)
        self.assertEqual(decision.reason_code, "nothing_stored_to_dispute")

    def test_a_dispute_appears_in_the_trace_as_a_set_not_a_supersede(self):
        """No value was replaced, so projecting it as a supersede would misreport it."""
        self.write()
        decision, _ = self.dispute()
        self.assertEqual(decision.op.btc_trace_op(), "set")


class RefusalTests(ProfileServiceTestCase):
    def test_a_key_outside_the_registry_is_refused(self):
        decision = self.propose(key="trait.favourite_football_team", value="Hà Nội FC")
        self.assertIs(decision.op, WriteOp.REJECT)
        self.assertEqual(decision.reason_code, "key_not_in_registry")
        self.assertFalse(decision.writes)

    def test_a_forbidden_subject_has_no_key_to_arrive_under(self):
        """Group 7 is refused by there being nothing to store it as, not by a denylist here."""
        for subject in ("national_id", "bank_account", "medical"):
            with self.subTest(subject=subject):
                self.assertIs(self.propose(key=subject, value="x").op, WriteOp.REJECT)

    def test_an_inferred_value_is_never_stored(self):
        decision = self.propose(confirmation=ConfirmationStatus.INFERRED)
        self.assertIs(decision.op, WriteOp.REJECT)
        self.assertEqual(decision.reason_code, "inferred_value")

    def test_a_quoted_number_is_refused_rather_than_coerced(self):
        """A price stored as text scores as a wrong claim, so "22" is not 22."""
        decision = self.propose(value="22")
        self.assertIs(decision.op, WriteOp.REJECT)
        self.assertEqual(decision.reason_code, "value_type_mismatch")

    def test_a_boolean_is_not_mistaken_for_an_integer(self):
        """``bool`` subclasses ``int``, so the order of the type checks is load-bearing."""
        self.assertIs(self.propose(key="trait.has_small_children", value=True).op,
                      WriteOp.CREATE)
        self.assertEqual(self.propose(key="trait.room_area_m2", value=True).reason_code,
                         "value_type_mismatch")

    def test_a_fact_the_customer_must_state_cannot_come_from_a_tool(self):
        tool = Provenance.model_validate({
            "source_kind": "tool_result", "source_session_ref": SESSION,
            "source_turn_ref": "turn4", "tool_call_ref": "c1", "tool_outcome": "committed"})
        decision = self.propose(key="need.budget_vnd", value=7_000_000, provenance=tool)
        self.assertIs(decision.op, WriteOp.REJECT)
        self.assertEqual(decision.reason_code, "source_kind_not_allowed")


class WriteKeyTests(unittest.TestCase):
    def test_the_same_turn_and_value_produce_the_same_key(self):
        first = make_write_key(CUSTOMER, "trait.room_area_m2", 22,
                               ConfirmationStatus.STATED, "turn3")
        again = make_write_key(CUSTOMER, "trait.room_area_m2", 22,
                               ConfirmationStatus.STATED, "turn3")
        self.assertEqual(first, again)

    def test_confirmation_is_part_of_the_key_or_a_promotion_is_lost(self):
        stated = make_write_key(CUSTOMER, "trait.room_area_m2", 22,
                                ConfirmationStatus.STATED, "turn3")
        confirmed = make_write_key(CUSTOMER, "trait.room_area_m2", 22,
                                   ConfirmationStatus.CONFIRMED, "turn3")
        self.assertNotEqual(stated, confirmed)

    def test_one_customer_cannot_collide_with_another(self):
        self.assertNotEqual(
            make_write_key("cust-001", "trait.size", "1.5HP",
                           ConfirmationStatus.STATED, "turn3"),
            make_write_key("cust-002", "trait.size", "1.5HP",
                           ConfirmationStatus.STATED, "turn3"))

    def test_canonicalisation_ignores_case_and_spacing_but_not_meaning(self):
        self.assertEqual(canonical_value(" Xanh "), canonical_value("xanh"))
        self.assertNotEqual(canonical_value("xanh"), canonical_value("đỏ"))

    def test_an_object_hashes_the_same_whatever_order_it_was_built_in(self):
        self.assertEqual(
            canonical_value({"province": "Hà Nội", "district": "Cầu Giấy"}),
            canonical_value({"district": "Cầu Giấy", "province": "Hà Nội"}))

    def test_a_number_and_its_text_form_are_not_the_same_value(self):
        self.assertNotEqual(canonical_value(22), canonical_value("22"))

    def test_true_and_one_stay_distinguishable(self):
        self.assertNotEqual(canonical_value(True), canonical_value(1))


class TtlAndProvenanceTests(ProfileServiceTestCase):
    def test_validity_runs_from_the_business_date_not_from_the_write(self):
        """Replaying a scenario next month must expire the fact on the same day."""
        _, _ = self.write(effective=date(2026, 3, 1))
        current = self.service.current_fact(CUSTOMER, "trait.room_area_m2")
        self.assertEqual(current.valid_until, date(2027, 3, 1))

    def test_repeated_expired_value_gets_fresh_provenance_without_inventing_confirmation(self):
        self.write(key="need.budget_vnd", value=5000000,
                   confirmation=ConfirmationStatus.CONFIRMED)
        later = date(2027, 2, 1)
        self.service = ProfileService(self.store, FixedClock(later))
        decision, receipt = self.write(key="need.budget_vnd", value=5000000,
                                       turn="turn9", effective=later)
        self.assertEqual(decision.op, WriteOp.SUPERSEDE)
        self.assertEqual(receipt.commit_status, CommitStatus.COMMITTED)
        fact = self.service.current_fact(CUSTOMER, "need.budget_vnd")
        self.assertTrue(fact.is_fresh_at(later))
        self.assertEqual(fact.confirmation_status, ConfirmationStatus.STATED)
        self.assertEqual(fact.provenance.source_turn_ref, "turn9")
        self.assertEqual(fact.revision, 2)

    def test_backdated_restatement_cannot_refresh_an_expired_fact(self):
        self.write(key="need.budget_vnd", value=5000000)
        self.service = ProfileService(self.store, FixedClock(date(2027, 2, 1)))
        decision, receipt = self.write(key="need.budget_vnd", value=5000000,
                                       turn="turn9", effective=CALL_DATE)
        self.assertEqual(decision.op, WriteOp.NO_OP)
        self.assertIsNone(receipt)
        self.assertFalse(self.service.current_fact(CUSTOMER, "need.budget_vnd").is_fresh_at(
            date(2027, 2, 1)))

    def test_each_ttl_group_lands_where_the_business_spec_puts_it(self):
        cases = {
            "trait.room_area_m2": (22, date(2027, 10, 15)),
            "logistics.payment_preference": ("COD", date(2027, 4, 15)),
            "need.budget_vnd": (7_000_000, date(2027, 1, 14)),
            "journey.blocker": ({"kind": "out_of_stock"}, date(2026, 11, 14)),
        }
        for key, (value, until) in cases.items():
            with self.subTest(key=key):
                decision = self.propose(key=key, value=value,
                                        confirmation=ConfirmationStatus.CONFIRMED)
                self.assertEqual(decision.command.profile_fact.valid_until, until)

    def test_quote_history_is_kept_rather_than_expired(self):
        decision = self.propose(key="quote.price_quoted_vnd", value=4_890_000)
        self.assertIsNone(decision.command.profile_fact.valid_until)

    def test_the_export_name_is_what_the_grader_sees(self):
        decision = self.propose(key="trait.has_small_children", value=True)
        fact = decision.command.profile_fact
        self.assertEqual(fact.canonical_key, "trait.has_small_children")
        self.assertEqual(fact.btc_export_key, "has_children")
        self.assertNotIn(".", fact.btc_export_key)

    def test_the_turn_ordinal_is_extracted_and_never_invented(self):
        decision = self.propose(turn="turn7")
        self.assertEqual(decision.command.btc_turn_ordinal, 7)
        crm = Provenance.model_validate({
            "source_kind": "crm_historical", "source_session_ref": SESSION,
            "source_system_ref": "crm.get_customer"})
        from_crm = self.propose(key="trait.honorific", value="anh", provenance=crm)
        self.assertIsNone(from_crm.command.btc_turn_ordinal)

    def test_opaque_turn_ids_do_not_break_profile_persistence(self):
        for turn in (
            "909a0faf-868f-4604-83ae-c3d00a29a250",
            "customer12-turn7",
            "turn9223372036854775808",
        ):
            with self.subTest(turn=turn):
                decision = self.propose(turn=turn)
                self.assertIsNone(decision.command.btc_turn_ordinal)
                receipt = self.service.apply(decision)
                self.assertEqual(receipt.commit_status, CommitStatus.COMMITTED)
                current = self.service.current_fact(CUSTOMER, "trait.room_area_m2")
                self.assertEqual(current.provenance.source_turn_ref, turn)
                self.store.erase_customer(CUSTOMER, "reset isolated case")

    def test_the_trace_locator_is_the_callers_not_the_session_id(self):
        """``call_1`` and ``sess-001`` are different things; the session must not stand in."""
        decision = self.propose()
        self.assertEqual(decision.command.btc_call_ref, "call_1")
        self.assertNotEqual(decision.command.btc_call_ref, SESSION)


class HistoryTests(ProfileServiceTestCase):
    def test_revisions_accumulate_rather_than_overwrite(self):
        self.write()
        self.write(turn="turn5", confirmation=ConfirmationStatus.CONFIRMED)
        self.write(turn="turn7", value=30, confirmation=ConfirmationStatus.CONFIRMED)
        history = self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")
        self.assertEqual([f.revision for f in history], [1, 2, 3])
        self.assertEqual([f.value for f in history], [22, 22, 30])
        self.assertEqual(
            [f.confirmation_status for f in history],
            [ConfirmationStatus.STATED, ConfirmationStatus.CONFIRMED,
             ConfirmationStatus.CONFIRMED])
        self.assertEqual([f.lifecycle_status for f in history[:2]],
                         [LifecycleStatus.SUPERSEDED, LifecycleStatus.SUPERSEDED])

    def test_exactly_one_row_is_current_after_every_step(self):
        for turn, value in (("turn3", 22), ("turn5", 30), ("turn7", 35)):
            self.write(turn=turn, value=value)
            current = self.store._conn.execute(
                "SELECT count(*) FROM profile_fact WHERE lifecycle_status IN "
                "('active','stale')").fetchone()[0]
            self.assertEqual(current, 1)

    def test_replaying_the_same_turn_does_not_add_a_revision(self):
        self.write()
        decision = self.propose(turn="turn3")
        self.assertIs(decision.op, WriteOp.NO_OP)
        self.assertEqual(len(self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")), 1)

    def test_keys_do_not_interfere_with_each_other(self):
        self.write()
        self.write(key="need.color", value="xanh")
        self.write(key="trait.has_small_children", value=True)
        self.assertEqual(len(self.service.current_facts(CUSTOMER)), 3)
        self.assertEqual(
            self.service.current_fact(CUSTOMER, "trait.room_area_m2").value, 22)


if __name__ == "__main__":
    unittest.main()
