"""A vaguer later mention must not destroy a specific value already held.

Found by auditing a real run rather than by reading the code: one scenario stored
``product_advised = "Giày sneaker Urban Classic"`` in its first call and held the bare word
``"giày"`` by the end of the second. Reconciliation goes by recency and the only protection
was for *confirmed* values; both of these were merely stated, so the specific name lost.

The rule is word containment, not length, and it applies to the one key whose value is a
product name. A size, a colour, a payment method or a number has no general/specific
relation, and pretending otherwise would refuse real changes.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, SourceKind, WriteOp,
)
from ecommerce_callcenter_agent.memory.profile import (
    NAMED_OBJECT_KEYS, ProfileService, is_generic_restatement,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

PRODUCT = "need.product_interest"
CUSTOMER = "C012"
CALL_1 = date(2026, 10, 20)
CALL_2 = date(2026, 10, 24)
SPECIFIC = "Giày sneaker Urban Classic"
GENERIC = "giày"


class RelationTests(unittest.TestCase):
    """The classifier alone, where every case is cheap to state."""

    def test_the_same_object_named_less_precisely_is_a_restatement(self):
        self.assertTrue(is_generic_restatement(PRODUCT, SPECIFIC, GENERIC))
        self.assertTrue(is_generic_restatement(PRODUCT, SPECIFIC, "sneaker Urban"))

    def test_accents_and_case_do_not_hide_the_relation(self):
        """NFD leaves "đ" alone, so "Giày" and "giay" would otherwise be different words."""
        self.assertTrue(is_generic_restatement(PRODUCT, "Giày sneaker Urban Classic",
                                               "GIAY"))

    def test_a_more_specific_mention_is_not_a_restatement(self):
        """Learning the exact model is an improvement; it goes through to supersede."""
        self.assertFalse(is_generic_restatement(PRODUCT, GENERIC, SPECIFIC))

    def test_a_different_product_is_not_a_restatement_however_much_it_shares(self):
        self.assertFalse(is_generic_restatement(
            PRODUCT, SPECIFIC, "Giày sneaker Road Runner"))

    def test_the_identical_value_is_not_a_restatement(self):
        """``decide`` handles an unchanged value before this is consulted; answering true
        here would relabel a no-op's reason code.
        """
        self.assertFalse(is_generic_restatement(PRODUCT, SPECIFIC, SPECIFIC))

    def test_no_other_key_gets_this_rule(self):
        """``L`` is not a less precise ``XL``, and 5 is not a less precise 5000000."""
        self.assertFalse(is_generic_restatement("trait.size", "XL", "L"))
        self.assertFalse(is_generic_restatement("need.budget_vnd", 5000000, 5))
        self.assertFalse(is_generic_restatement("need.color", "xanh dương", "xanh"))
        self.assertEqual(NAMED_OBJECT_KEYS, {PRODUCT, "need.product_advised"})

    def test_a_non_string_value_is_never_a_restatement(self):
        self.assertFalse(is_generic_restatement(PRODUCT, SPECIFIC, None))
        self.assertFalse(is_generic_restatement(PRODUCT, SPECIFIC, {"name": "giày"}))


class ReconciliationTests(unittest.TestCase):
    """Through the real service and store, which is where the defect lived."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()

    def service(self, call_date=CALL_1):
        return ProfileService(self.store, FixedClock(call_date))

    def source(self, session, turn, call_date=CALL_1):
        return TurnSource(business_session_ref=session, source_turn_ref=turn,
                          call_date=call_date)

    def write(self, value, *, session="SAMPLE-03:call_1", turn="t1", call_date=CALL_1,
              confirmation=ConfirmationStatus.STATED, text=None):
        service = self.service(call_date)
        source = self.source(session, turn, call_date)
        decision = service.decide(
            customer_ref=CUSTOMER, canonical_key=PRODUCT, value=value,
            confirmation_status=confirmation,
            provenance=source.speech(text or str(value)),
            times=source.times(), operation_id=f"{session}|{turn}|0",
            evidence=(source.evidence(text=text or str(value)),))
        if decision.writes:
            service.apply(decision)
        return decision

    def current(self, call_date=CALL_2):
        return self.service(call_date).current_fact(CUSTOMER, PRODUCT)

    # R1
    def test_a_generic_restatement_leaves_the_specific_value_in_place(self):
        self.write(SPECIFIC)
        decision = self.write(GENERIC, session="SAMPLE-03:call_2", turn="t5",
                              call_date=CALL_2)
        self.assertEqual(decision.op, WriteOp.NO_OP)
        self.assertEqual(decision.reason_code, "generic_restatement")
        self.assertEqual(self.current().value, SPECIFIC)
        self.assertEqual(self.current().revision, 1)

    # R2
    def test_an_explicit_move_to_another_product_supersedes(self):
        self.write(SPECIFIC)
        decision = self.write("Giày sneaker Road Runner", session="SAMPLE-03:call_2",
                              turn="t5", call_date=CALL_2)
        self.assertEqual(decision.op, WriteOp.SUPERSEDE)
        self.assertEqual(self.current().value, "Giày sneaker Road Runner")

    # R3
    def test_two_products_of_one_category_are_not_treated_as_the_same_object(self):
        self.write("Giày sneaker Urban Classic")
        self.write("Giày sneaker Road Runner", session="SAMPLE-03:call_2", turn="t5",
                   call_date=CALL_2)
        rows = self.store._conn.execute(
            "SELECT value_json, lifecycle_status FROM profile_fact "
            "WHERE btc_export_key = 'product_interest' ORDER BY revision").fetchall()
        self.assertEqual([row[1] for row in rows], ["superseded", "active"])

    # R4
    def test_a_more_specific_mention_enriches_the_stored_value(self):
        self.write(GENERIC)
        decision = self.write(SPECIFIC, session="SAMPLE-03:call_2", turn="t5",
                              call_date=CALL_2)
        self.assertEqual(decision.op, WriteOp.SUPERSEDE)
        self.assertEqual(self.current().value, SPECIFIC)

    # R5
    def test_a_confirmed_value_is_still_protected_from_a_mere_mention(self):
        """The guard that existed. This change must not weaken it."""
        self.write(SPECIFIC, confirmation=ConfirmationStatus.CONFIRMED)
        decision = self.write("Giày sneaker Road Runner", session="SAMPLE-03:call_2",
                              turn="t5", call_date=CALL_2)
        self.assertEqual(decision.op, WriteOp.DEFER)
        self.assertEqual(decision.reason_code, "conflict_with_confirmed")
        self.assertEqual(self.current().value, SPECIFIC)

    # R6
    def test_the_agents_own_words_still_cannot_establish_this_fact(self):
        """Provenance policy is untouched by this change."""
        service = self.service()
        source = self.source("SAMPLE-03:call_1", "t1")
        decision = service.decide(
            customer_ref=CUSTOMER, canonical_key=PRODUCT, value=SPECIFIC,
            confirmation_status=ConfirmationStatus.STATED,
            provenance=source.agent_claim(SPECIFIC), times=source.times(),
            operation_id="agent|t1|0")
        self.assertEqual(decision.op, WriteOp.REJECT)
        self.assertEqual(decision.reason_code, "source_kind_not_allowed")

    # R7
    def test_replaying_the_restating_turn_adds_no_revision(self):
        self.write(SPECIFIC)
        for _ in range(3):
            self.write(GENERIC, session="SAMPLE-03:call_2", turn="t5", call_date=CALL_2)
        rows = self.store._conn.execute(
            "SELECT count(*) FROM profile_fact "
            "WHERE btc_export_key = 'product_interest'").fetchone()[0]
        self.assertEqual(rows, 1)

    # R8
    def test_one_active_row_survives_a_specific_and_a_generic_arriving_together(self):
        """Whatever order they arrive in, the partial unique index allows one current row
        and the specific value is the one that remains.
        """
        for index, order in enumerate(((SPECIFIC, GENERIC), (GENERIC, SPECIFIC))):
            with self.subTest(order=order):
                self.store.erase_customer(CUSTOMER, reason="test")
                # Erasure retains the operation ledger; each case is a new operation.
                self.write(order[0], turn=f"a1-{index}")
                self.write(order[1], session="SAMPLE-03:call_2", turn=f"a2-{index}",
                           call_date=CALL_2)
                active = self.store._conn.execute(
                    "SELECT count(*) FROM profile_fact WHERE btc_export_key = "
                    "'product_interest' AND lifecycle_status IN ('active','stale')"
                ).fetchone()[0]
                self.assertEqual(active, 1)
                self.assertEqual(self.current().value, SPECIFIC)

    # R9
    def test_the_rule_is_scoped_to_one_customer(self):
        self.write(SPECIFIC)
        other = self.service(CALL_2)
        source = self.source("SAMPLE-03:call_2", "t9", CALL_2)
        decision = other.decide(
            customer_ref="C999", canonical_key=PRODUCT, value=GENERIC,
            confirmation_status=ConfirmationStatus.STATED,
            provenance=source.speech(GENERIC), times=source.times(),
            operation_id="other|t9|0")
        # Another customer has no stored value, so this is a plain create -- the preserved
        # value belongs to the first customer and cannot shield or shadow anyone else's.
        self.assertEqual(decision.op, WriteOp.CREATE)
        self.assertEqual(self.current().value, SPECIFIC)

    # R10
    def test_the_audited_scenario_keeps_its_specific_product_name(self):
        """The replay of what the audit found, with the values it found them under."""
        self.write(SPECIFIC, session="SAMPLE-03:call_1", turn="t2")
        before = self.current(CALL_1)
        self.write(GENERIC, session="SAMPLE-03:call_2", turn="t3", call_date=CALL_2)
        after = self.current(CALL_2)
        self.assertEqual((before.value, before.lifecycle_status),
                         (after.value, after.lifecycle_status))
        self.assertEqual(after.value, SPECIFIC)
        # Provenance survives too: the preserved row is still the customer's own words.
        self.assertEqual(after.provenance.source_kind, SourceKind.CUSTOMER_UTTERANCE)


if __name__ == "__main__":
    unittest.main()
