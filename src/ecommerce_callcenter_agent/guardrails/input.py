"""Request admission and input masking for agent turns."""
from __future__ import annotations

import hashlib
import json
import math

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.guardrails.pii import protect_for_storage, TOKEN


def validate_turn_timeout(turn_timeout: float) -> None:
    """Preserve the runtime's finite, positive turn-budget requirement."""
    if not math.isfinite(turn_timeout) or turn_timeout <= 0:
        raise ValueError("turn_timeout must be positive and finite")


def prepare_request(request: AgentRequest) -> tuple[AgentRequest, str]:
    """Validate and snapshot a request, returning its stable replay fingerprint."""
    request = AgentRequest.model_validate(request).model_copy(deep=True)
    # A default output mode is left out so every text request hashes exactly as it did before
    # the field existed; only a spoken reply makes a request different from its text twin.
    dumped = request.model_dump(mode="json", exclude=None if request.output_mode != "text"
                                else {"output_mode"})
    payload = json.dumps(dumped, sort_keys=True, separators=(",", ":"))
    return request, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def mask_input(vault, message: str, *, spoken: bool = False) -> str:
    """Only the host may mint resolvable tokens, including spoken phone numbers."""
    if spoken:
        from ecommerce_callcenter_agent.perception.audio_text import protect_audio_text

        return protect_audio_text(TOKEN.sub("[thông tin đã ẩn]", message), vault)
    return protect_for_storage(vault, message)


def turn_conflicts(state: dict, turn_id: str, fingerprint: str) -> bool:
    """Return whether a recorded turn ID belongs to different request content."""
    previous = state.get("turn_results", {}).get(turn_id)
    return previous is not None and previous["fingerprint"] != fingerprint


def admit_turn(state: dict, turn_id: str, fingerprint: str, owner: str) -> str:
    """Owner admission precedes replay; conflicting input is never replayed."""
    if turn_conflicts(state, turn_id, fingerprint):
        return "turn_conflict"
    if owner != "agent":
        return "staff_owned"
    return "replay" if turn_id in state.get("turn_results", {}) else "proceed"
