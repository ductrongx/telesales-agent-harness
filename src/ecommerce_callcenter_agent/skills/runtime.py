"""Running the selector without letting it change anything.

Shadow mode exists so the routing can be measured before it can do harm. If the
selector is wrong about which procedure a turn calls for, that is worth knowing from a
trace rather than from a benchmark that moved for reasons nobody can separate.

So this returns nothing into state and writes nothing into the prompt. It records a
decision and that is all, which is what makes "shadow did not change the numbers" a
claim the run itself can support: with injection off, a shadow arm and a skills-off arm
must produce identical behaviour.

Off unless asked. ``SUDO_SKILL_RUNTIME`` is unset or ``0`` for every existing run, so
the first Post-SKILL comparison has a control that is this code with the switch down.
"""
from __future__ import annotations

import logging
import os

from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.selector import SKILL_ID, Selection, select

_log = logging.getLogger(__name__)
_ENV = "SUDO_SKILL_RUNTIME"
OFF = "off"
SHADOW = "shadow"

#: Parsed once. A document is read from disk, and re-reading it per turn would let a
#: mid-run edit change the procedure while the manifest still named the old digest.
_cache: dict[str, registry.Skill] | None = None


def mode() -> str:
    """Which mode this process runs in. Anything unrecognised is off.

    ``1`` means inject, which S3 implements. Until then it is refused rather than
    quietly downgraded to shadow: a run that asked for injection and got observation
    would report a skill effect that never happened.
    """
    raw = (os.environ.get(_ENV) or "").strip().lower()
    if raw in ("", "0", OFF):
        return OFF
    if raw == SHADOW:
        return SHADOW
    _log.warning("%s=%r is not a mode this build implements; skills stay off", _ENV, raw)
    return OFF


def skills() -> dict[str, registry.Skill]:
    global _cache
    if _cache is None:
        _cache = registry.load()
    return _cache


def observe(state: dict) -> Selection | None:
    """Select for this turn and record it. Returns the selection, changes nothing.

    The caller discards the result in shadow mode. It is returned anyway so S3 can use
    the same call site, which keeps the thing being measured and the thing being used
    identical rather than two code paths that drift.
    """
    current = mode()
    if current == OFF:
        return None
    try:
        skill = skills().get(SKILL_ID)
        selection = select(state, mode=current,
                           skill_version=skill.version if skill else None)
    except Exception as error:  # noqa: BLE001 - observation must not fail a turn
        _log.warning("skill selection failed: %s: %s", type(error).__name__, error)
        return None
    _record(state, selection)
    return selection


def _record(state: dict, selection: Selection) -> None:
    from ecommerce_callcenter_agent.memory import capture_trace

    capture_trace.record("skill", turn_id=state.get("turn_id"),
                         **selection.as_dict())
