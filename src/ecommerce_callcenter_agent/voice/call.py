"""Lifecycle of one voice call (design §6.2) and the event bus its listeners read (§10.3).

Listeners are the customer's data channel, staff SSE screens and the trace writer. A slow
listener loses its oldest events; it never holds up the call.
"""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from .events import CALL_STATES, make_event
from .filler import FillerComposer
from .metrics import TurnClock

#: state → states it may move to. ``ended`` is reachable from every state and leads nowhere.
TRANSITIONS: dict[str, frozenset[str]] = {
    "connecting": frozenset({"identifying", "greeting"}),
    "identifying": frozenset({"greeting"}),
    "greeting": frozenset({"listening", "thinking", "handoff_pending"}),
    "listening": frozenset({"thinking", "handoff_pending"}),
    "thinking": frozenset({"speaking", "listening", "handoff_pending"}),
    "speaking": frozenset({"listening", "thinking", "handoff_pending"}),
    "handoff_pending": frozenset({"staff_active", "listening"}),
    "staff_active": frozenset({"listening"}),
    "ended": frozenset(),
}
assert set(TRANSITIONS) == CALL_STATES


class CallStateError(RuntimeError):
    """A transition the state machine does not allow: a bug in the caller, raised where it happens."""


class CallLimitError(RuntimeError):
    """No room for another concurrent call."""

    code = "voice_busy"


class CallNotFound(KeyError):
    code = "call_not_found"


class EventBus:
    """Fan-out of call events with a bounded replay for listeners that join late."""

    def __init__(self, *, replay: int = 200, queue_size: int | None = None) -> None:
        self._history: deque[dict[str, Any]] = deque(maxlen=replay)
        self._queue_size = queue_size or replay
        self._listeners: list[asyncio.Queue] = []
        self._next_id = 1
        self.closed = False

    def subscribe(self, *, replay: bool = True, after: int = 0) -> asyncio.Queue:
        """A queue of events; ``None`` in it means the call has ended.

        ``after``: replay only events with a larger ``id`` (an SSE ``Last-Event-ID``).
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        if replay:
            for event in [e for e in self._history if e["id"] > after][-self._queue_size:]:
                queue.put_nowait(event)
        if self.closed:
            _put_dropping_oldest(queue, None)
        else:
            self._listeners.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        if queue in self._listeners:
            self._listeners.remove(queue)

    def publish(self, type: str, **fields: Any) -> dict[str, Any]:  # noqa: A002 - the wire name
        if self.closed:
            raise CallStateError(f"event {type!r} after the call ended")
        event = {"id": self._next_id, **make_event(type, **fields)}
        self._next_id += 1
        self._history.append(event)
        for queue in self._listeners:
            _put_dropping_oldest(queue, event)
        return event

    def history(self) -> list[dict[str, Any]]:
        return list(self._history)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for queue in self._listeners:
            _put_dropping_oldest(queue, None)
        self._listeners.clear()


def _put_dropping_oldest(queue: asyncio.Queue, item: Any) -> None:
    while True:
        try:
            queue.put_nowait(item)
            return
        except asyncio.QueueFull:
            queue.get_nowait()


@dataclass
class VoiceCall:
    conversation_id: str
    call_date: str
    phone: str | None = None
    call_id: str = field(default_factory=lambda: f"call-{uuid4().hex[:12]}")
    state: str = "connecting"
    bus: EventBus = field(default_factory=EventBus)
    turns: list[TurnClock] = field(default_factory=list)
    filler: FillerComposer = field(default_factory=FillerComposer)
    created_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    staff_id: str | None = None           # who holds the call once staff took it over

    def transition(self, state: str) -> None:
        if state not in CALL_STATES:
            raise CallStateError(f"unknown state {state!r}")
        if state != "ended" and state not in TRANSITIONS[self.state]:
            raise CallStateError(f"{self.call_id}: {self.state} -> {state} is not allowed")
        if self.state == "ended":
            raise CallStateError(f"{self.call_id}: the call has already ended")
        self.state = state
        self.bus.publish("call.state", state=state, **({"staff_id": self.staff_id} if state == "staff_active" else {}))
        if state == "ended":
            self.ended_at = time.time()
            self.bus.close()

    def wait_for_staff(self, handoff_id: str, *, reason: str | None = None,
                       handoff: dict[str, Any] | None = None) -> None:
        if "handoff_pending" in TRANSITIONS[self.state]:
            payload: dict[str, Any] = {
                "handoff_id": handoff_id,
                "reason": reason or "agent_transfer",
            }
            if handoff is not None:
                payload["handoff"] = handoff
            self.bus.publish("handoff", **payload)
            self.transition("handoff_pending")

    @property
    def active(self) -> bool:
        return self.state != "ended"

    def summary(self) -> dict[str, Any]:
        return {"call_id": self.call_id, "conversation_id": self.conversation_id,
                "phone": self.phone, "call_date": self.call_date, "state": self.state,
                "created_at": self.created_at, "ended_at": self.ended_at,
                "turns": len(self.turns), "staff_id": self.staff_id}


class CallRegistry:
    """Calls of this process. Ended calls stay readable for a while (late staff screens)."""

    def __init__(self, *, max_concurrent: int = 4, replay_events: int = 200, keep_ended: int = 20) -> None:
        self.max_concurrent = max_concurrent
        self.replay_events = replay_events
        self._active: dict[str, VoiceCall] = {}
        self._ended: OrderedDict[str, VoiceCall] = OrderedDict()
        self._keep_ended = keep_ended

    def create(self, *, conversation_id: str, call_date: str, phone: str | None = None) -> VoiceCall:
        if len(self._active) >= self.max_concurrent:
            raise CallLimitError(f"{len(self._active)} calls already in progress")
        call = VoiceCall(conversation_id=conversation_id, call_date=call_date, phone=phone,
                         bus=EventBus(replay=self.replay_events))
        self._active[call.call_id] = call
        return call

    def get(self, call_id: str) -> VoiceCall:
        call = self._active.get(call_id) or self._ended.get(call_id)
        if call is None:
            raise CallNotFound(call_id)
        return call

    def active(self) -> list[VoiceCall]:
        return list(self._active.values())

    def end(self, call_id: str) -> VoiceCall:
        call = self.get(call_id)
        if call.active:
            call.transition("ended")
        self._active.pop(call_id, None)
        self._ended[call_id] = call
        while len(self._ended) > self._keep_ended:
            self._ended.popitem(last=False)
        return call
