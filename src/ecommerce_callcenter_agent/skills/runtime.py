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
from ecommerce_callcenter_agent.skills.render import render as render_workflow
from ecommerce_callcenter_agent.skills.selector import (
    SKILL_ID, Selection, select, select_for_stage,
)

_log = logging.getLogger(__name__)
_ENV = "SUDO_SKILL_RUNTIME"
OFF = "off"
SHADOW = "shadow"
ACTIVE = "active"

#: Parsed once. A document is read from disk, and re-reading it per turn would let a
#: mid-run edit change the procedure while the manifest still named the old digest.
_cache: dict[str, registry.Skill] | None = None


def mode() -> str:
    """Which mode this process runs in. Anything unrecognised is off.

    Three, and the middle one is what makes the other two comparable: ``off`` selects
    nothing, ``shadow`` selects and records without the prompt changing, ``active``
    selects and injects. An unrecognised value is refused rather than guessed at -- a
    run that asked for one mode and silently got another would report an effect that
    never happened.
    """
    raw = (os.environ.get(_ENV) or "").strip().lower()
    if raw in ("", "0", OFF):
        return OFF
    if raw in (SHADOW, ACTIVE):
        return raw
    _log.warning("%s=%r is not a mode this build implements; skills stay off", _ENV, raw)
    return OFF


def skills() -> dict[str, registry.Skill]:
    global _cache
    if _cache is None:
        _cache = registry.load()
    return _cache


def _choose(state: dict, current: str) -> Selection:
    """The selection for this turn: by stage when the stage is on, else the order selector.

    One place, so what is observed and what is injected can never be chosen differently.
    """
    from ecommerce_callcenter_agent.agent.stage import stage_mode

    if stage_mode() != "off":
        return select_for_stage(
            state, mode=current,
            versions={name: skill.version for name, skill in skills().items()})
    skill = skills().get(SKILL_ID)
    return select(state, mode=current, skill_version=skill.version if skill else None)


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
        selection = _choose(state, current)
    except Exception as error:  # noqa: BLE001 - observation must not fail a turn
        _log.warning("skill selection failed: %s: %s", type(error).__name__, error)
        return None
    _record(state, selection)
    return selection


def turn_context(state: dict, model: str | None = None) -> str | None:
    """One entry point for every mode, so the call site never branches.

    ``off`` does nothing at all -- not even a selection, so a control arm pays no cost
    and leaves no trace. ``shadow`` selects and records, returning None. ``active``
    selects, records and returns the text.
    """
    current = mode()
    if current == OFF:
        return None
    if current == SHADOW:
        observe(state)
        return None
    return active_context(state, model)


def active_context(state: dict, model: str | None = None) -> str | None:
    """The procedure text for this turn, or ``None`` to leave the prompt as it was.

    One call does selection, rendering and recording, so what the trace says was chosen
    is what the prompt received. Splitting them would allow a record of a decision the
    request did not actually carry.

    ``None`` in every mode but ``active``, and also when the chosen workflow will not
    fit its budget -- in which case the turn runs exactly as it would with skills off,
    which is the safe direction.
    """
    current = mode()
    if current != ACTIVE:
        return None
    try:
        selection = _choose(state, current)
        skill = skills().get(selection.skill_id) if selection.skill_id else None
        text = None
        if skill is not None and selection.workflow is not None:
            from ecommerce_callcenter_agent.agent.brief import model_token_counter

            text = render_workflow(skill, selection.workflow,
                                   model_token_counter(model))
    except Exception as error:  # noqa: BLE001 - guidance must not fail a turn
        _log.warning("skill injection failed: %s: %s", type(error).__name__, error)
        return None
    # Recorded as what actually happened: a selection whose text did not fit is logged
    # with should_inject false, so a report cannot count it as a guided turn.
    injected = text is not None
    _record(state, Selection(
        skill_id=selection.skill_id, workflow=selection.workflow,
        selection_reason=selection.selection_reason, selection_mode=current,
        should_inject=injected, matched_signals=selection.matched_signals,
        identity_status=selection.identity_status,
        skill_version=selection.skill_version))
    return text


def _record(state: dict, selection: Selection) -> None:
    from ecommerce_callcenter_agent.memory import capture_trace

    capture_trace.record("skill", turn_id=state.get("turn_id"),
                         **selection.as_dict())
