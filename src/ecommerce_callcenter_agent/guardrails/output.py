"""Validation and local customer-facing rendering of agent output."""


def validate_output(reply: object) -> str:
    """Require the graph's final response to be textual, as the runtime did."""
    if not isinstance(reply, str):
        raise TypeError("Agent loop phải kết thúc bằng phản hồi text.")
    return reply


def render_output(vault, text: str) -> str:
    """Restore known display data, retaining partial masks on sensitive identifiers."""
    return vault.render_customer(text)


def owner_decision(owner: str, epoch: int, latest_owner: str, latest_epoch: int,
                   latest_version: int, turn_version: int) -> tuple[str, bool]:
    """Return the effective owner and whether this graph branch may commit."""
    effective_owner = owner
    if latest_epoch == epoch and latest_owner != "agent":
        effective_owner = latest_owner
    valid = (effective_owner == "agent" and latest_epoch == epoch
             and latest_version == turn_version)
    return effective_owner, valid
