"""Call state machine, event fan-out and the registry of concurrent calls."""
import unittest

from ecommerce_callcenter_agent.voice.call import (
    CallLimitError, CallNotFound, CallRegistry, CallStateError, EventBus, VoiceCall,
)
from ecommerce_callcenter_agent.voice.events import EventError


def drain(queue):
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


class StateTests(unittest.TestCase):
    def call(self):
        return VoiceCall(conversation_id="c1", call_date="2026-10-20")

    def test_a_normal_call_walks_through_its_states(self):
        call = self.call()
        listener = call.bus.subscribe()
        for state in ("identifying", "greeting", "listening", "thinking", "speaking",
                      "listening", "thinking", "handoff_pending", "staff_active", "listening"):
            call.transition(state)
        call.transition("ended")
        states = [e["state"] for e in drain(listener) if e is not None]
        self.assertEqual(states[-1], "ended")
        self.assertEqual(len(states), 11)

    def test_a_disallowed_transition_raises(self):
        call = self.call()
        with self.assertRaises(CallStateError):
            call.transition("speaking")
        self.assertEqual(call.state, "connecting")

    def test_unknown_state_raises(self):
        with self.assertRaises(CallStateError):
            self.call().transition("ringing")

    def test_any_state_can_end_and_nothing_follows(self):
        call = self.call()
        call.transition("greeting")
        call.transition("ended")
        with self.assertRaises(CallStateError):
            call.transition("listening")
        with self.assertRaises(CallStateError):
            call.transition("ended")
        self.assertIsNotNone(call.ended_at)

    def test_wait_for_staff_carries_reason_and_handoff_payload(self):
        call = self.call()
        call.transition("greeting")
        call.transition("listening")
        handoff = {"id": "ho-1", "brief_snapshot": {"escalation_reason": "khach_yeu_cau_gap_nguoi"}}
        call.wait_for_staff("ho-1", reason="khach_yeu_cau_gap_nguoi", handoff=handoff)
        events = call.bus.history()
        ho_event = next(e for e in events if e["type"] == "handoff")
        self.assertEqual(ho_event["reason"], "khach_yeu_cau_gap_nguoi")
        self.assertEqual(ho_event["handoff"], handoff)
        self.assertEqual(call.state, "handoff_pending")


class BusTests(unittest.TestCase):
    def test_two_listeners_get_the_same_event(self):
        bus = EventBus()
        a, b = bus.subscribe(), bus.subscribe()
        bus.publish("call.state", state="listening")
        self.assertEqual(drain(a), drain(b))

    def test_a_late_listener_gets_the_replay(self):
        bus = EventBus(replay=3)
        for i in range(5):
            bus.publish("transcript.final", turn_id=f"t{i}", speaker="customer", text=str(i))
        late = bus.subscribe()
        self.assertEqual([e["turn_id"] for e in drain(late)], ["t2", "t3", "t4"])
        self.assertEqual(drain(bus.subscribe(replay=False)), [])

    def test_events_are_numbered_and_a_reconnect_resumes_after_its_last_id(self):
        bus = EventBus()
        for i in range(4):
            bus.publish("transcript.final", turn_id=f"t{i}", speaker="customer", text=str(i))
        self.assertEqual([e["id"] for e in bus.history()], [1, 2, 3, 4])
        self.assertEqual([e["turn_id"] for e in drain(bus.subscribe(after=2))], ["t2", "t3"])

    def test_a_slow_listener_drops_old_events_and_never_blocks(self):
        bus = EventBus(replay=10, queue_size=2)
        slow = bus.subscribe()
        for i in range(50):
            bus.publish("transcript.partial", turn_id="t", speaker="customer", text=str(i))
        self.assertEqual([e["text"] for e in drain(slow)], ["48", "49"])

    def test_closing_wakes_listeners_and_late_ones_see_the_end(self):
        bus = EventBus()
        live = bus.subscribe()
        bus.publish("flush")
        bus.close()
        self.assertEqual(drain(live)[-1], None)
        late = drain(bus.subscribe())
        self.assertEqual(late[0]["type"], "flush")
        self.assertIsNone(late[-1])
        with self.assertRaises(CallStateError):
            bus.publish("flush")

    def test_invalid_events_are_rejected_at_the_producer(self):
        with self.assertRaises(EventError):
            EventBus().publish("agent.sentence", turn_id="t")

    def test_unsubscribe_stops_delivery(self):
        bus = EventBus()
        queue = bus.subscribe()
        bus.unsubscribe(queue)
        bus.publish("flush")
        self.assertEqual(drain(queue), [])


class RegistryTests(unittest.TestCase):
    def test_refuses_beyond_the_limit(self):
        registry = CallRegistry(max_concurrent=2)
        registry.create(conversation_id="a", call_date="2026-10-20")
        registry.create(conversation_id="b", call_date="2026-10-20")
        with self.assertRaises(CallLimitError):
            registry.create(conversation_id="c", call_date="2026-10-20")

    def test_ending_frees_a_slot_and_keeps_the_call_readable(self):
        registry = CallRegistry(max_concurrent=1)
        call = registry.create(conversation_id="a", call_date="2026-10-20", phone="0901")
        registry.end(call.call_id)
        self.assertEqual(registry.active(), [])
        self.assertEqual(registry.get(call.call_id).state, "ended")
        registry.create(conversation_id="b", call_date="2026-10-20")
        registry.end(call.call_id)  # ending twice is harmless

    def test_unknown_call(self):
        with self.assertRaises(CallNotFound):
            CallRegistry().get("nope")

    def test_old_ended_calls_are_forgotten(self):
        registry = CallRegistry(max_concurrent=5, keep_ended=2)
        ids = []
        for name in "abc":
            call = registry.create(conversation_id=name, call_date="2026-10-20")
            ids.append(call.call_id)
            registry.end(call.call_id)
        with self.assertRaises(CallNotFound):
            registry.get(ids[0])
        self.assertEqual(registry.get(ids[2]).conversation_id, "c")

    def test_each_call_has_its_own_filler_memory(self):
        registry = CallRegistry()
        a = registry.create(conversation_id="a", call_date="2026-10-20")
        b = registry.create(conversation_id="b", call_date="2026-10-20")
        self.assertIsNot(a.filler, b.filler)
        self.assertNotEqual(a.call_id, b.call_id)


if __name__ == "__main__":
    unittest.main()
