"""Validation and PII masking for agent output."""


def validate_output(reply: object) -> str:
    """Require the graph's final response to be textual, as the runtime did."""
    if not isinstance(reply, str):
        raise TypeError("Agent loop phải kết thúc bằng phản hồi text.")
    return reply


def mask_output(vault, text: str) -> str:
    """Apply the session's existing PII masking to text leaving the graph."""
    return vault.redact(text)


def owner_decision(owner: str, epoch: int, latest_owner: str, latest_epoch: int,
                   latest_version: int, turn_version: int) -> tuple[str, bool]:
    """Return the effective owner and whether this graph branch may commit."""
    effective_owner = owner
    if latest_epoch == epoch and latest_owner != "agent":
        effective_owner = latest_owner
    valid = (effective_owner == "agent" and latest_epoch == epoch
             and latest_version == turn_version)
    return effective_owner, valid
