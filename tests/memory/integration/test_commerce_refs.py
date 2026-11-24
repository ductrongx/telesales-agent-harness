"""An order the agent placed, or a callback it booked, is remembered for the customer's next call."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.agent.memory import commerce_ref_candidates
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = date(2026, 10, 15)


def source() -> TurnSource:
    return TurnSource(business_session_ref="sess-1", source_turn_ref="t5",
                      call_date=CALL_DATE, btc_call_ref="call_1")


def state(*outcomes, tool_calls=()):
    return {"turn_id": "t5", "orchestration": {"tool_outcomes": list(outcomes)},
            "tool_calls": list(tool_calls)}


ORDER = {"id": "call_a", "name": "order_create",
         "trace": {"name": "order_create", "args": {"lines": [{"sku": "SKU-AP-X", "qty": 2}]}},
         "payload": {"ok": True, "data": {"order_id": "OD600001", "status": "created"}}}
CALLBACK = {"id": "call_b", "name": "schedule_callback",
            "trace": {"name": "schedule_callback", "args": {"callback_at": "2026-10-16T09:00"}},
            "payload": {"ok": True, "data": {"callback_at": "2026-10-16T09:00"}}}


class CandidateTests(unittest.TestCase):
    def test_a_placed_order_and_a_booked_callback_become_pointers(self):
        found = {c.payload["ref_kind"]: c.payload for c in commerce_ref_candidates(state(ORDER, CALLBACK), source())}
        self.assertEqual(found["order"], {"ref_kind": "order", "external_id": "OD600001",
                                          "status": "created", "variant_sku": "SKU-AP-X"})
        self.assertEqual(found["callback"]["external_id"], "callback-2026-10-16T09:00")

    def test_a_failed_write_or_a_read_is_not_remembered(self):
        failed = {**ORDER, "payload": {"ok": True, "data": {"error": "out_of_stock"}}}
        read = {"id": "c", "name": "order_status", "trace": {"name": "order_status", "args": {}},
                "payload": {"ok": True, "data": {"orders": []}}}
        self.assertEqual(commerce_ref_candidates(state(failed, read), source()), [])

    def test_the_same_order_from_the_outcome_and_the_trace_is_one_pointer(self):
        trace = {"name": "order.create", "args": {"sku": "SKU-AP-X"}, "result": {"order_id": "OD600001"}}
        self.assertEqual(len(commerce_ref_candidates(state(ORDER, tool_calls=[trace]), source())), 1)


class StoredTests(unittest.TestCase):
    def test_the_pointer_is_written_and_read_back_for_the_next_call(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SqliteMemoryStore(Path(tmp.name) / "memory.sqlite3")
        self.addCleanup(store.close)
        store.migrate()
        engine = WriteEngine(store, FixedClock(CALL_DATE))
        episode, _ = engine.episodes.open(episode_id="ep-1", customer_ref="C1", business_session_ref="sess-1",
                                          channel="hotline", operation_id="op-ep", btc_call_ref="call_1")
        result = engine.write_turn(candidates=commerce_ref_candidates(state(ORDER), source()),
                                   subject=SessionSubject(status="resolved", customer_ref="C1"),
                                   source=source(), episode=episode)
        self.assertEqual(len(result.receipts), 1)
        refs = store.load_commerce_refs("C1")
        self.assertEqual([(r.ref_kind, r.external_id, r.variant_sku) for r in refs],
                         [("order", "OD600001", "SKU-AP-X")])


if __name__ == "__main__":
    unittest.main()
