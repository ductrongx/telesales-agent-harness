"""The procedure (skill) for this turn: chosen from the stage, rendered into the request.

One call does selection, rendering and recording, so what the trace says was chosen is
what the prompt received.
"""
from __future__ import annotations

import logging

from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.render import render as render_workflow
from ecommerce_callcenter_agent.skills.selector import Selection, select_for_stage

_log = logging.getLogger(__name__)

#: Parsed once. A document is read from disk, and re-reading it per turn would let a
#: mid-run edit change the procedure while the manifest still named the old digest.
_cache: dict[str, registry.Skill] | None = None


def skills() -> dict[str, registry.Skill]:
    global _cache
    if _cache is None:
        _cache = registry.load()
    return _cache


def turn_context(state: dict, model: str | None = None) -> str | None:
    """The procedure text for this turn, or ``None`` to leave the prompt as it is.

    ``None`` also when no skill fits or the chosen workflow will not fit its budget, in
    which case the turn runs without one, which is the safe direction. Never raises.
    """
    try:
        selection = select_for_stage(
            state, versions={name: skill.version for name, skill in skills().items()})
        skill = skills().get(selection.skill_id) if selection.skill_id else None
        text = None
        if skill is not None and selection.workflow is not None:
            from ecommerce_callcenter_agent.agent.brief import model_token_counter

            text = render_workflow(skill, selection.workflow, model_token_counter(model))
    except Exception as error:  # noqa: BLE001 - guidance must not fail a turn
        _log.warning("skill injection failed: %s: %s", type(error).__name__, error)
        return None
    # Recorded as what actually happened: a selection whose text did not fit is logged
    # with should_inject false, so a report cannot count it as a guided turn.
    _record(state, Selection(
        skill_id=selection.skill_id, workflow=selection.workflow,
        selection_reason=selection.selection_reason, should_inject=text is not None,
        matched_signals=selection.matched_signals,
        identity_status=selection.identity_status, skill_version=selection.skill_version))
    return text


def _record(state: dict, selection: Selection) -> None:
    from ecommerce_callcenter_agent.memory import capture_trace

    capture_trace.record("skill", turn_id=state.get("turn_id"), **selection.as_dict())
