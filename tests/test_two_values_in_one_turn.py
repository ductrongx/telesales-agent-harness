"""Two values for one key in one turn: two writes, and the order must not decide.

This is the collision that corrupted EXT-SUPERSEDE-01 at the write layer. Both colours
from "khong lay mau den nua, cho anh mau trang" became ``need.color`` candidates with
the id ``cand-call_2-t2-need.color``, and the engine wrote both -- so the current value
was whichever perception happened to return second, which was the rejected one.

These tests are at the engine, not at the identity function, because the identity being
distinct is only half of it: the writes must also both land, with their own ledger rows
and their own operation ids, so a reader can see that the turn proposed two things.

Deciding *which* of the two is the customer's choice is not this layer's job and is not
asserted here -- that is polarity, and it belongs to perception and capture. What is
asserted is that the write layer no longer silently loses one of them and no longer
lets list order pick the winner.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.identity import candidate_identity
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C012"
SESSION = "EXT:call_2"
TURN = "call_2-t2"
DAY = date(2026, 10, 4)

WHITE = "trắng"
BLACK = "đen"


def colour_candidate(value):
    return MemoryCandidate(
        candidate_id=candidate_identity(
            session_ref=SESSION, turn_ref=TURN, target="profile_fact",
            canonical_key="need.color", value=value),
        target="profile_fact", canonical_key="need.color", value=value,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=Provenance(
            source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref=SESSION,
            source_turn_ref=TURN, source_text=f"mau {value}"),
        times=BusinessTime(occurred_at=DAY, observed_at=DAY, effective_at=DAY,
                           recorded_at=DAY),
        actor_kind="customer")


class _Entity:
    """The shape ``candidates_from_entities`` reads off a perception entity."""

    def __init__(self, name, value):
        self.name = name
        self.value = value
        self.source_turn_id = TURN
        self.source_text = f"mau {value}"


class ExtractionTests(unittest.TestCase):
    """Where the collision was actually minted."""

    def _candidates(self, *values):
        from ecommerce_callcenter_agent.memory.extraction import candidates_from_entities

        source = TurnSource(business_session_ref=SESSION, source_turn_ref=TURN,
                            call_date=DAY, btc_call_ref="call_2")
        return candidates_from_entities(
            [_Entity("color", value) for value in values], source, turn_id=TURN)

    def test_two_colour_entities_yield_two_distinct_candidate_ids(self):
        """The regression: both came back as ``cand-call_2-t2-need.color``."""
        candidates = self._candidates(WHITE, BLACK)

        self.assertEqual(len(candidates), 2)
        self.assertEqual(len({c.candidate_id for c in candidates}), 2)

    def test_the_values_both_survive_extraction(self):
        candidates = self._candidates(WHITE, BLACK)

        self.assertEqual({c.value for c in candidates}, {WHITE, BLACK})

    def test_one_entity_is_unchanged(self):
        candidates = self._candidates(WHITE)

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].value, WHITE)

    def test_the_same_entity_twice_is_one_proposal(self):
        """A duplicate mention is the same write, not two."""
        candidates = self._candidates(WHITE, WHITE)

        self.assertEqual(len({c.candidate_id for c in candidates}), 1)


class OneTurnTwoValuesTests(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()

    def _write(self, values):
        engine = WriteEngine(self.store, BusinessClock(DAY))
        episode, _ = engine.episodes.open(
            episode_id="ep-1", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="open-1")
        return engine.write_turn(
            candidates=[colour_candidate(v) for v in values],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER),
            source=TurnSource(business_session_ref=SESSION, source_turn_ref=TURN,
                              call_date=DAY, btc_call_ref="call_2"),
            episode=episode)

    def _operations(self):
        return [row[0] for row in self.store.connection.execute(
            "SELECT operation_id FROM operation_ledger ORDER BY rowid")]

    def test_the_two_candidates_do_not_share_an_id(self):
        """The regression: both were ``cand-call_2-t2-need.color``."""
        self.assertNotEqual(colour_candidate(WHITE).candidate_id,
                            colour_candidate(BLACK).candidate_id)

    def test_both_writes_get_their_own_ledger_row(self):
        """One id meant one operation, so the turn's history recorded a single write."""
        self._write([WHITE, BLACK])

        colour_ops = [op for op in self._operations() if "need.color" in op]
        self.assertEqual(len(colour_ops), 2)
        self.assertEqual(len(set(colour_ops)), 2)

    def test_no_operation_id_is_reused_for_a_different_payload(self):
        self._write([WHITE, BLACK])

        operations = self._operations()
        self.assertEqual(len(operations), len(set(operations)))

    def test_an_operation_id_no_longer_depends_on_position(self):
        """With ordinals, swapping the entities moved an id onto another payload."""
        first = self._write([WHITE, BLACK])
        forward = {o.candidate_id for o in first.outcomes}

        other = SqliteMemoryStore(":memory:")
        self.addCleanup(other.close)
        other.migrate()
        self.store, keep = other, self.store
        reversed_result = self._write([BLACK, WHITE])
        self.store = keep

        self.assertEqual(forward, {o.candidate_id for o in reversed_result.outcomes})

    def test_replaying_the_same_turn_replays_rather_than_rewrites(self):
        """Content-addressed ids are what make a retry idempotent."""
        self._write([WHITE, BLACK])
        before = self._operations()

        again = self._write([WHITE, BLACK])

        self.assertEqual(self._operations(), before)
        self.assertTrue(all(outcome.replayed for outcome in again.outcomes))


if __name__ == "__main__":
    unittest.main()
