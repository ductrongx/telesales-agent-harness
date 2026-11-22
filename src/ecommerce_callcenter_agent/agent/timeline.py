"""Where one turn's time went: every model call and tool call, in order.

A turn's latency is the sum of a few sequential steps -- model rounds, tool calls, the
host's prefetched reads -- and a percentile cannot say which one was slow. Each step is
recorded here with its own duration and, for a model call, the tokens the provider reported
(how much of the prompt it served from its cache), so a slow turn can be read rather than
guessed at.

One list per turn, held in a ``ContextVar``: graph nodes and the background extractor run in
tasks created inside the turn, which copy the context, so they all append to the same list.
Recording never raises and costs a dict per step.
"""
from __future__ import annotations

import contextvars
import time
from typing import Any

_CURRENT: contextvars.ContextVar[dict | None] = contextvars.ContextVar("turn_timeline", default=None)


def start() -> dict:
    """Begin the timeline of a new turn and return it."""
    timeline = {"started": time.perf_counter(), "events": []}
    _CURRENT.set(timeline)
    return timeline


def now_ms() -> int | None:
    """Milliseconds since the current turn started, or None outside a turn."""
    timeline = _CURRENT.get()
    return None if timeline is None else int((time.perf_counter() - timeline["started"]) * 1000)


def record(kind: str, *, began: float, **fields: Any) -> None:
    """Append one step that began at ``began`` (a ``perf_counter`` value) and ended now."""
    timeline = _CURRENT.get()
    if timeline is None:
        return
    try:
        end = time.perf_counter()
        timeline["events"].append({
            "kind": kind, "at_ms": int((began - timeline["started"]) * 1000),
            "ms": int((end - began) * 1000), **fields})
    except Exception:  # noqa: BLE001 - measurement is never worth a failed turn
        return


def usage_fields(response: Any) -> dict[str, int]:
    """Prompt, cached and completion tokens as the provider reported them."""
    try:
        usage = getattr(response, "usage", None)
        if usage is None:
            return {}
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", None) if details is not None else None
        if cached is None and isinstance(details, dict):
            cached = details.get("cached_tokens")
        return {"prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                "cached_tokens": int(cached or 0),
                "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0)}
    except Exception:  # noqa: BLE001
        return {}


def events(timeline: dict | None) -> list[dict]:
    return list((timeline or {}).get("events") or [])


#: A gap this long between two ticks of the event loop is recorded: nothing else in the
#: process -- no stream, no timeout -- could run during it.
LOOP_STALL_S = 0.25


async def watch_loop(interval: float = 0.05) -> None:
    """Record every time the event loop was blocked past ``LOOP_STALL_S`` during the turn.

    Tells a slow provider (the loop keeps ticking while a request waits) from synchronous
    work blocking the process (every request "stalls" at once). Run as a task inside the
    turn and cancelled at its end.
    """
    import asyncio

    while True:
        before = time.perf_counter()
        await asyncio.sleep(interval)
        lag = time.perf_counter() - before - interval
        if lag > LOOP_STALL_S:
            record("loop_stall", began=before)
