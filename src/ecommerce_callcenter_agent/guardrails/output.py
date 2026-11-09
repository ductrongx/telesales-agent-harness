"""Validation and local customer-facing rendering of agent output."""

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


def _redact_display_data(value, vault, *, money=False):
    if isinstance(value, dict):
        return {key: _redact_display_data(
            item, vault, money=key.endswith("_vnd") or (money and key == "value"))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_display_data(item, vault) for item in value]
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        if money and isinstance(value, int):
            return value
        text = str(value)
        redacted = vault.redact(text)
        return redacted if redacted != text else value
    return value


def render_chat_payload(value):
    """Protect chat display projections, never storage, IDs or rendered agent replies."""
    if isinstance(value, list):
        return [render_chat_payload(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: render_chat_payload(item) for key, item in value.items()}
    vault = PIIVault()
    for key in ("brief_snapshot", "memory", "customer_ref", "assigned_staff_id",
                "external_ticket_id"):
        if key in value:
            result[key] = _redact_display_data(value[key], vault)
    if value.get("sender_type") in {"customer", "staff"} and "content" in value:
        result["content"] = vault.redact(str(value["content"]))
    return result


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
