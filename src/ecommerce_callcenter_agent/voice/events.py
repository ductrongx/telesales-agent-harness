"""Event schema shared by the WebRTC data channel, the voice SSE stream and the trace (design §10.3)."""
from __future__ import annotations

import time
from typing import Any

CALL_STATES = frozenset({
    "connecting", "identifying", "greeting", "listening", "thinking", "speaking",
    "handoff_pending", "staff_active", "ended",
})

#: event type → required fields (besides ``type`` and ``ts``)
EVENT_FIELDS: dict[str, frozenset[str]] = {
    "call.state": frozenset({"state"}),
    "brief.ready": frozenset({"latency_ms", "brief"}),
    "transcript.partial": frozenset({"turn_id", "speaker", "text"}),
    "transcript.final": frozenset({"turn_id", "speaker", "text"}),
    "turn.commit": frozenset({"turn_id", "endpoint_ms"}),
    "agent.sentence": frozenset({"turn_id", "seq", "speaker", "kind", "text"}),
    "agent.audio": frozenset({"turn_id", "seq", "state"}),
    "agent.audio_error": frozenset({"turn_id", "seq", "text", "started"}),
    "turn.queued": frozenset(),
    "backchannel": frozenset({"by", "text"}),
    "tool.call": frozenset({"turn_id", "name", "status"}),
    "barge_in": frozenset({"turn_id", "heard", "unheard", "class"}),
    "guard.alert": frozenset({"turn_id", "speaker", "rule"}),
    "copilot.suggestion": frozenset({"turn_id", "text"}),
    "latency.turn": frozenset({"turn_id", "ttfa_ms"}),
    "handoff": frozenset({"handoff_id", "reason"}),
    "flush": frozenset(),
}

SENTENCE_KINDS = frozenset({"filler", "content"})
SPEAKERS = frozenset({"customer", "bot", "staff"})
BARGE_CLASSES = frozenset({"interrupt", "backchannel", "echo"})


class EventError(ValueError):
    """An event that does not match the schema; raised at the producer, not at the browser."""


def make_event(type: str, **fields: Any) -> dict[str, Any]:  # noqa: A002 - the wire name
    """Build a validated event. ``ts`` is wall-clock milliseconds, set here."""
    required = EVENT_FIELDS.get(type)
    if required is None:
        raise EventError(f"unknown event type {type!r}")
    if "id" in fields or "ts" in fields:
        raise EventError(f"{type}: 'id' and 'ts' are set by the bus, not the producer")
    missing = required - fields.keys()
    if missing:
        raise EventError(f"{type}: missing {sorted(missing)}")
    if type == "call.state" and fields["state"] not in CALL_STATES:
        raise EventError(f"call.state: unknown state {fields['state']!r}")
    if type == "agent.sentence" and fields["kind"] not in SENTENCE_KINDS:
        raise EventError(f"agent.sentence: unknown kind {fields['kind']!r}")
    if "speaker" in fields and fields["speaker"] not in SPEAKERS:
        raise EventError(f"{type}: unknown speaker {fields['speaker']!r}")
    if type == "barge_in" and fields["class"] not in BARGE_CLASSES:
        raise EventError(f"barge_in: unknown class {fields['class']!r}")
    return {"type": type, "ts": int(time.time() * 1000), **fields}
