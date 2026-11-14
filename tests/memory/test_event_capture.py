import unittest

from ecommerce_callcenter_agent.memory.extraction import speech_event_candidates
from ecommerce_callcenter_agent.memory.models import EventKind
from ecommerce_callcenter_agent.memory.sources import TurnSource


class Entity:
    def __init__(self, name, value, text, turn="t1"):
        self.name, self.value, self.source_text, self.source_turn_id = name, value, text, turn


def source():
    return TurnSource(business_session_ref="s1", source_turn_ref="t1", call_date="2026-11-13")


class SpeechEventCaptureTests(unittest.TestCase):
    def test_captures_sourced_objection_once_with_stable_id(self):
        entity = Entity("objection", "giá cao", "Bên kia rẻ hơn")
        first = speech_event_candidates([entity], source(), turn_id="t1")
        second = speech_event_candidates([entity], source(), turn_id="t1")
        self.assertEqual(first[0].event_kind, EventKind.OBJECTION)
        self.assertEqual(first[0].payload["statement"], "giá cao")
        self.assertEqual(first[0].candidate_id, second[0].candidate_id)

    def test_captures_callback_as_follow_up(self):
        items = speech_event_candidates(
            [Entity("callback_at", "2026-11-13T18:00:00+07:00", "18h gọi lại")],
            source(), turn_id="t1")
        self.assertEqual(items[0].event_kind, EventKind.FOLLOW_UP)

    def test_ignores_other_turns_and_unknown_entities(self):
        self.assertEqual(speech_event_candidates(
            [Entity("objection", "đắt", "đắt", turn="old"), Entity("sku", "X", "X")],
            source(), turn_id="t1"), ())


if __name__ == "__main__":
    unittest.main()
