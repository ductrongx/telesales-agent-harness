"""Turning a chosen procedure into the few hundred tokens the prompt will carry.

Only the workflow that was selected is rendered. The document describes both creating
and changing an order because a reader needs both; a request does not, and sending the
pair would spend the budget telling the model about a procedure this turn is not
following.

The section that says which workflow to choose is dropped as well. That decision has
already been made, deterministically, by the selector -- leaving it in would invite the
model to disagree with the routing the trace recorded.

Budget is enforced by refusing, never by truncating. The parts most likely to fall off
the end are the stopping conditions, and those are exactly the clauses that say not to
claim an order exists before a tool confirms it. A procedure cut short is more dangerous
than no procedure, so an oversized one is declined and logged instead.
"""
from __future__ import annotations

import logging
import re
from typing import Callable

from ecommerce_callcenter_agent.skills.registry import Skill
from ecommerce_callcenter_agent.skills.selector import CREATE, DOMAIN, MODIFY

_log = logging.getLogger(__name__)

#: What a workflow is allowed to cost. Narrower than the brief's 800 and the policy's
#: 600 on purpose: this is instruction, and the evidence is what deserves the room.
SKILL_BUDGET_TOKENS = 320

#: Which headings each workflow needs. The preamble is unheaded and always kept: it is
#: the sentence saying this is guidance and not authorisation.
_SECTIONS = {
    CREATE: ("Creating an order", "Stopping conditions"),
    MODIFY: ("Changing an order", "Stopping conditions"),
    # A domain skill is short enough to send whole: its steps, what not to do, when to stop.
    DOMAIN: ("Steps", "Do not", "Stop when"),
}


def _split(body: str) -> tuple[str, dict[str, str]]:
    """The unheaded preamble, and each ``##`` section by its heading."""
    parts = re.split(r"(?m)^##\s+(.+?)\s*$", body)
    preamble = parts[0]
    sections = {parts[index].strip(): parts[index + 1]
                for index in range(1, len(parts) - 1, 2)}
    return preamble, sections


def render(skill: Skill, workflow: str,
           token_counter: Callable[[str], int] | None = None) -> str | None:
    """The prompt text for one workflow, or ``None`` when it will not fit.

    ``None`` means the turn runs exactly as it would with skills off. That is the safe
    direction: the agent keeps its existing behaviour rather than following half a
    procedure.
    """
    wanted = _SECTIONS.get(workflow)
    if wanted is None:
        return None
    preamble, sections = _split(skill.body)
    missing = [heading for heading in wanted if heading not in sections]
    if missing:
        # The document and this renderer have drifted. Better to run without guidance
        # than to send a procedure with its stopping conditions missing.
        _log.warning("skill %s is missing section(s) %s; not injecting",
                     skill.name, missing)
        return None
    chunks = [line for line in [preamble.strip()] if line]
    chunks.extend(f"## {heading}\n{sections[heading].strip()}" for heading in wanted)
    text = "\n\n".join(chunks)
    cost = int(token_counter(text)) if token_counter else max(1, len(text) // 4)
    if cost > SKILL_BUDGET_TOKENS:
        _log.warning("skill %s/%s is %d tokens, over %d; not injecting",
                     skill.name, workflow, cost, SKILL_BUDGET_TOKENS)
        return None
    return text


def measure(skill: Skill, workflow: str,
            token_counter: Callable[[str], int] | None = None) -> int:
    """What a workflow would cost, for a report that has to show the overhead."""
    text = render(skill, workflow, token_counter)
    if text is None:
        return 0
    return int(token_counter(text)) if token_counter else max(1, len(text) // 4)
