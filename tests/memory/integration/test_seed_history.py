"""seed_history written into memory as sessions that really happened.

The organisers' rules: a session lists facts, each with the date it was as_of; two facts for one
field resolve to the latest as_of (the session's date when none is given); a session with no
facts is read from its summary. Sentences and values are written for these tests.
"""
import asyncio
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.seed_history import (
    SeedFact, seed_memory_from_history, spec_for_field, stated_facts, winning_facts,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C900"
RECALL_DATE = date(2026, 11, 20)


def run(coro):
    return asyncio.run(coro)


class Seeded:
    def __init__(self, test: unittest.TestCase, entries, reader=None):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.store = SqliteMemoryStore(Path(tmp.name) / "memory.sqlite3")
        test.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(self.store)
        self.report = run(seed_memory_from_history(
            self.services, CUSTOMER, entries, summary_reader=reader))

    def profile(self) -> dict:
        view = self.services.recall_engine(RECALL_DATE).profile_view(CUSTOMER)
        return {fact.btc_export_key: fact.value for fact in view.facts}


def session(sid, day, *, facts=None, summary="Khách hỏi một máy lọc.", outcome="hen_goi_lai",
            channel="phone"):
    entry = {"session_id": sid, "date": day, "channel": channel, "summary": summary,
             "outcome": outcome}
    if facts is not None:
        entry["facts"] = facts
    return entry


class FieldTests(unittest.TestCase):
    def test_organisers_field_names_reach_registry_keys(self):
        self.assertEqual(spec_for_field("interest_sku").btc_export_key, "product_interest")
        self.assertEqual(spec_for_field("address").btc_export_key, "address")
        self.assertEqual(spec_for_field("budget_vnd").btc_export_key, "budget_vnd")
        self.assertIsNone(spec_for_field("shoe_colour_of_the_dog"))
        self.assertIsNone(spec_for_field(None))


class ResolutionTests(unittest.TestCase):
    def fact(self, key, value, as_of, order):
        return SeedFact(spec_for_field(key), value, date.fromisoformat(as_of), order, "S", {})

    def test_the_latest_as_of_wins_whatever_the_order_listed(self):
        older, newer = ("2026-09-01", 3_000_000), ("2026-10-01", 5_000_000)
        for listed in ((older, newer), (newer, older)):
            with self.subTest(listed=listed):
                facts = [self.fact("budget_vnd", value, as_of, order)
                         for order, (as_of, value) in enumerate(listed)]
                self.assertEqual([f.value for f in winning_facts(facts)], [5_000_000])

    def test_equal_dates_go_to_the_later_one_in_the_history(self):
        won = winning_facts([self.fact("color", "đen", "2026-09-01", 0),
                             self.fact("color", "trắng", "2026-09-01", 1)])
        self.assertEqual([f.value for f in won], ["trắng"])

    def test_a_fact_without_as_of_takes_its_sessions_date(self):
        listed = stated_facts({"facts": [{"field": "color", "value": "đen"}]},
                              "S1", date(2026, 9, 17), 0)
        self.assertEqual(listed[0].as_of, date(2026, 9, 17))

    def test_unknown_fields_and_empty_values_are_dropped(self):
        listed = stated_facts({"facts": [{"field": "nonsense", "value": 1},
                                         {"field": "color", "value": ""},
                                         "not a dict"]}, "S1", date(2026, 9, 17), 0)
        self.assertEqual(listed, [])


class WrittenToMemoryTests(unittest.TestCase):
    def test_a_session_with_facts_becomes_memory_the_first_call_can_use(self):
        seeded = Seeded(self, [session(
            "S-C900-0917", "2026-09-17",
            facts=[{"field": "interest_sku", "value": "SKU-AP-X", "as_of": "2026-09-17"},
                   {"field": "address", "value": "12 Nguyễn Trãi, Thanh Xuân, Hà Nội",
                    "as_of": "2026-09-17"}])])
        profile = seeded.profile()
        self.assertEqual(profile["product_interest"], "SKU-AP-X")
        self.assertEqual(profile["address"], "12 Nguyễn Trãi, Thanh Xuân, Hà Nội")
        self.assertEqual(seeded.report.sessions, 1)

    def test_conflicting_facts_across_sessions_leave_the_latest_as_of(self):
        entries = [
            session("S-2", "2026-10-20", facts=[
                {"field": "address", "value": "99 Lê Lợi, Quận 1, TP HCM", "as_of": "2026-10-20"}]),
            session("S-1", "2026-09-17", facts=[
                {"field": "address", "value": "12 Nguyễn Trãi, Hà Nội", "as_of": "2026-09-17"}]),
        ]
        self.assertEqual(Seeded(self, entries).profile()["address"],
                         "99 Lê Lợi, Quận 1, TP HCM")

    def test_an_older_session_that_states_a_newer_as_of_wins(self):
        entries = [
            session("S-1", "2026-09-17", facts=[
                {"field": "budget_vnd", "value": 3_000_000, "as_of": "2026-10-30"}]),
            session("S-2", "2026-10-20", facts=[
                {"field": "budget_vnd", "value": 5_000_000, "as_of": "2026-10-20"}]),
        ]
        self.assertEqual(Seeded(self, entries).profile()["budget_vnd"], 3_000_000)

    def test_a_session_without_facts_is_read_from_its_summary(self):
        async def reader(summary, turn_id, session_date):
            return [{"name": "budget_vnd", "value": 4_000_000, "source_text": summary}]

        seeded = Seeded(self, [session("S-1", "2026-09-17", summary="Khách có ngân sách 4 triệu.")],
                        reader=reader)
        self.assertEqual(seeded.profile()["budget_vnd"], 4_000_000)

    def test_facts_listed_are_not_overridden_by_reading_the_summary(self):
        async def reader(*_):
            raise AssertionError("a session with facts is not read from its summary")

        seeded = Seeded(self, [session("S-1", "2026-09-17", facts=[
            {"field": "budget_vnd", "value": 5_000_000, "as_of": "2026-09-17"}])], reader=reader)
        self.assertEqual(seeded.profile()["budget_vnd"], 5_000_000)

    def test_a_summary_fact_is_overridden_by_a_later_session(self):
        async def reader(summary, turn_id, session_date):
            return [{"name": "budget_vnd", "value": 3_000_000, "source_text": summary}]

        entries = [session("S-1", "2026-09-17"),
                   session("S-2", "2026-10-20", facts=[
                       {"field": "budget_vnd", "value": 6_000_000, "as_of": "2026-10-20"}])]
        self.assertEqual(Seeded(self, entries, reader=reader).profile()["budget_vnd"], 6_000_000)

    def test_a_summary_that_cannot_be_read_gives_no_facts_and_no_failure(self):
        async def reader(*_):
            raise RuntimeError("model down")

        seeded = Seeded(self, [session("S-1", "2026-09-17")], reader=reader)
        self.assertEqual(seeded.profile(), {})
        self.assertEqual(seeded.report.sessions, 1)

    def test_malformed_entries_are_skipped_and_the_rest_are_written(self):
        seeded = Seeded(self, [{"summary": "no id or date"}, session("S-1", "2026-09-17", facts=[
            {"field": "color", "value": "đen"}])])
        self.assertEqual(seeded.profile()["color"], "đen")
        self.assertEqual(len(seeded.report.skipped), 1)

    def test_no_memory_takes_nothing(self):
        class Off:
            enabled = False

        report = run(seed_memory_from_history(Off(), CUSTOMER, [session("S-1", "2026-09-17")]))
        self.assertEqual((report.sessions, report.written), (0, []))


if __name__ == "__main__":
    unittest.main()
