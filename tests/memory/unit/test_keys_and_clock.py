"""The key registry is checked against the real BTC samples, not against itself.

If the registry and the fixtures disagree, the registry is wrong: the grader reads the
fixtures. So these tests load ``dataset/btc/test_set/public_sample`` and derive the expected
key sets from it, which means a BTC data update that changes the slots fails here instead of
silently scoring zero later.
"""
import json
import unittest
from datetime import date, datetime
from pathlib import Path

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.clock import (
    REFERENCE_DATE, BusinessClock, FixedClock,
)
from ecommerce_callcenter_agent.memory.models import ConfirmationStatus, SourceKind

SAMPLES = Path(__file__).resolve().parents[3] / "dataset" / "btc" / "test_set" / "public_sample"


def slots_from_samples() -> tuple[set[str], set[str]]:
    carry_over: set[str] = set()
    not_ask: set[str] = set()
    for path in sorted(SAMPLES.glob("*.json")):
        if path.name.startswith("_"):
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        for spec in document["calls"].values():
            carry_over.update(spec.get("must_carry_over", []))
            not_ask.update(spec.get("must_not_ask", []))
    return carry_over, not_ask


class RegistryAgainstBtcDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SAMPLES.is_dir():
            raise unittest.SkipTest(f"BTC samples not available at {SAMPLES}")
        cls.carry_over, cls.not_ask = slots_from_samples()

    def test_the_fixtures_were_actually_read(self):
        """Guard against the sample scan silently matching nothing."""
        self.assertGreaterEqual(len(self.carry_over), 10)
        self.assertGreaterEqual(len(self.not_ask), 8)

    def test_carry_over_set_matches_the_registry_exactly(self):
        """CCR is a set intersection: a missing name cannot be credited at all."""
        self.assertEqual(set(keys.BTC_CARRY_OVER_KEYS), self.carry_over)

    def test_every_carry_over_slot_has_a_spec_that_can_export_it(self):
        for slot in sorted(self.carry_over):
            with self.subTest(slot=slot):
                spec = keys.spec_for_export(slot)
                self.assertIsNotNone(spec, f"no registry entry exports {slot}")
                self.assertIn(spec.consumer, ("facts_used", "both"))
                self.assertTrue(keys.is_exportable_as_carry_over(slot))

    def test_every_must_not_ask_slot_is_known(self):
        """A slot we cannot recall is a slot we will ask about again."""
        missing = sorted(self.not_ask - keys.known_export_keys())
        self.assertEqual(missing, [])

    def test_must_not_ask_only_slots_are_not_claimed_as_carried_over(self):
        """budget_vnd, has_children and payment must be known, not shown as used."""
        for slot in sorted(self.not_ask - self.carry_over):
            with self.subTest(slot=slot):
                self.assertFalse(keys.is_exportable_as_carry_over(slot))
                self.assertEqual(keys.spec_for_export(slot).consumer, "must_not_ask")

    def test_no_carry_over_slot_collides_with_a_commerce_tool_argument(self):
        """The grader also credits tool argument names, but none of these match.

        This is why facts_used is the only route for carry-over on this tool set, and why a
        future write tool changing that must be noticed rather than assumed.
        """
        tool_args = {"query", "category", "sku", "max_price_vnd", "min_room_area_m2",
                     "on", "qty", "customer_phone", "address", "basket_skus",
                     "phone", "zalo_id", "fb_id"}
        self.assertEqual(sorted(self.carry_over & tool_args), [])


class RegistryShapeTests(unittest.TestCase):
    def test_canonical_and_export_names_are_both_unique(self):
        self.assertEqual(len(keys.BY_CANONICAL), len(keys.BY_EXPORT))

    def test_export_names_carry_no_scope_prefix(self):
        """A prefixed name fails the grader's set intersection silently."""
        for export_key in keys.known_export_keys():
            with self.subTest(key=export_key):
                self.assertNotIn(".", export_key)

    def test_canonical_names_differ_from_export_names_where_intended(self):
        """The two naming systems are not the same; the code must not assume they are."""
        differing = {spec.canonical_key: spec.btc_export_key
                     for spec in keys.BY_CANONICAL.values()
                     if spec.canonical_key.split(".")[-1] != spec.btc_export_key}
        self.assertIn("trait.has_small_children", differing)
        self.assertEqual(differing["trait.has_small_children"], "has_children")
        self.assertEqual(differing["logistics.payment_preference"], "payment")
        # What was advised and what was only asked about are two keys, each exported
        # under its own name: "cái hôm trước" must never read a mere inquiry.
        self.assertEqual(keys.BY_CANONICAL["need.product_advised"].btc_export_key,
                         "product_advised")
        self.assertEqual(keys.BY_CANONICAL["need.product_interest"].btc_export_key,
                         "product_interest")

    def test_the_three_price_meanings_are_not_merged(self):
        """price_quoted_vnd is what the customer was told, not the list or current price."""
        quoted = keys.spec_for_export("price_quoted_vnd")
        self.assertEqual(quoted.canonical_key, "quote.price_quoted_vnd")
        self.assertIsNone(keys.spec_for_export("list_price_vnd"))
        self.assertIsNone(keys.spec_for_export("price_vnd"))

    def test_objection_and_blocker_are_separate_keys(self):
        self.assertNotEqual(keys.spec_for_export("objection").canonical_key,
                            keys.spec_for_export("blocker").canonical_key)

    def test_a_key_the_customer_must_state_rejects_a_tool_as_its_source(self):
        budget = keys.spec_for_export("budget_vnd")
        self.assertTrue(keys.accepts_source(budget, SourceKind.CUSTOMER_UTTERANCE))
        self.assertFalse(keys.accepts_source(budget, SourceKind.TOOL_RESULT))
        self.assertFalse(keys.accepts_source(budget, SourceKind.AGENT_CLAIM))

    def test_an_order_reference_may_come_from_a_tool_or_crm_but_not_from_speech(self):
        order = keys.spec_for_export("order_id")
        self.assertTrue(keys.accepts_source(order, SourceKind.TOOL_RESULT))
        self.assertTrue(keys.accepts_source(order, SourceKind.CRM_HISTORICAL))
        self.assertFalse(keys.accepts_source(order, SourceKind.CUSTOMER_UTTERANCE))

    def test_keys_needing_confirmation_say_so(self):
        for export_key in ("budget_vnd", "payment", "delivery_area"):
            with self.subTest(key=export_key):
                spec = keys.spec_for_export(export_key)
                self.assertIs(keys.minimum_confirmation(spec), ConfirmationStatus.CONFIRMED)
        self.assertIs(keys.minimum_confirmation(keys.spec_for_export("room_area_m2")),
                      ConfirmationStatus.STATED)

    def test_entity_mapping_is_rule_based_and_total_for_known_names(self):
        self.assertEqual(keys.spec_for_entity("room_area_m2").btc_export_key, "room_area_m2")
        self.assertEqual(keys.spec_for_entity("has_small_children").btc_export_key,
                         "has_children")
        self.assertIsNone(keys.spec_for_entity("callback_at"))

    def test_forbidden_subjects_have_no_registry_entry(self):
        """§6.2 group 7 is never stored, so there must be nothing to store it under."""
        for subject in keys.FORBIDDEN_SUBJECTS:
            with self.subTest(subject=subject):
                self.assertIsNone(keys.spec_for_export(subject))
                self.assertIsNone(keys.spec_for_canonical(subject))


class TtlTests(unittest.TestCase):
    def test_the_four_ttl_groups_match_the_business_spec(self):
        effective = date(2026, 10, 15)
        expected = {
            "room_area_m2": date(2027, 10, 15),   # durable traits, 12 months
            "payment": date(2027, 4, 15),         # logistics, 6 months
            "budget_vnd": date(2027, 1, 14),      # purchase intent, 3 months
            "blocker": date(2026, 11, 14),        # blocker, 30 days
        }
        for export_key, until in expected.items():
            with self.subTest(key=export_key):
                self.assertEqual(keys.spec_for_export(export_key).valid_until(effective),
                                 until)

    def test_quote_history_and_lifecycle_keys_have_no_expiry(self):
        """§6.2 keeps quote history; an order reference follows the order, not a clock."""
        for export_key in ("price_quoted_vnd", "promo_code", "order_id", "variant_sku"):
            with self.subTest(key=export_key):
                self.assertIsNone(keys.spec_for_export(export_key).valid_until(date(2026, 1, 1)))


class ClockTests(unittest.TestCase):
    def test_the_reference_date_is_the_btc_convention(self):
        self.assertEqual(REFERENCE_DATE, date(2026, 10, 15))

    def test_expiry_is_inclusive_of_the_boundary_day(self):
        """A fact valid *until* D is stale on D, not on D+1."""
        clock = BusinessClock(date(2026, 10, 16))
        self.assertTrue(clock.is_expired(date(2026, 10, 16)))
        self.assertTrue(clock.is_expired(date(2026, 10, 15)))
        self.assertFalse(clock.is_expired(date(2026, 10, 17)))

    def test_no_expiry_never_expires(self):
        self.assertFalse(BusinessClock(date(2030, 1, 1)).is_expired(None))

    def test_a_timestamp_is_not_a_business_date(self):
        with self.assertRaises(TypeError):
            BusinessClock(datetime(2026, 10, 15, 9, 0))

    def test_iso_parsing_rejects_a_loose_format(self):
        self.assertEqual(BusinessClock.from_iso("2026-10-15").call_date, REFERENCE_DATE)
        for bad in ("2026-10-5", "15/10/2026", "2026-10-15T09:00"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    BusinessClock.from_iso(bad)

    def test_audit_time_is_separate_from_the_business_day(self):
        """A real clock would make a TTL assertion answer differently next month."""
        clock = FixedClock(date(2026, 10, 15))
        self.assertEqual(clock.call_date, date(2026, 10, 15))
        self.assertEqual(clock.recorded_at(), clock.recorded_at())

    def test_days_since_counts_from_the_business_day(self):
        clock = BusinessClock(date(2026, 10, 15))
        self.assertEqual(clock.days_since(date(2026, 2, 17)), 240)


if __name__ == "__main__":
    unittest.main()
