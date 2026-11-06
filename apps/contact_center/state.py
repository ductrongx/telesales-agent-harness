"""Per-conversation state and stable request snapshots for the UI."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from uuid import uuid4

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, AgentResponse
from ecommerce_callcenter_agent.guardrails.pii import PIIVault

@dataclass
class Conversation:
    id: str
    label: str

    channel: str
    call_date: str
    identifiers: dict = field(repr=False)
    messages: list[dict] = field(default_factory=list)
    pending: dict | None = field(default=None, repr=False)
    status: str = "ready"
    error_code: str | None = None
    error_message: str | None = None
    vault: PIIVault = field(default_factory=PIIVault, repr=False)
    _finished_turns: set[str] = field(default_factory=set, repr=False)


def create_conversation(channel: str, call_date: str, identifiers: dict) -> Conversation:
    conversation_id = str(uuid4())
    conversation = Conversation(conversation_id, "Phiên mới", channel, call_date, deepcopy(identifiers))
    for kind, value in conversation.identifiers.items():
        if isinstance(value, str) and value:
            conversation.vault.token(value, {"phone": "PHONE", "fb_id": "FB", "zalo_id": "ZALO"}.get(kind, "PRIVATE"))
    return conversation


def prepare_turn(conversation: Conversation, text: str) -> dict:
    if conversation.pending is not None:
        raise RuntimeError("A turn is already pending; retry it before submitting another.")
    request = AgentRequest(
        session_id=conversation.id, turn_id=str(uuid4()), message=text,
        channel=conversation.channel, call_date=conversation.call_date,
        identifiers=deepcopy(conversation.identifiers),
    )
    snapshot = request.model_dump(mode="json")
    conversation.pending = deepcopy(snapshot)
    conversation.messages.append({"role": "user", "text": conversation.vault.redact(text), "source": "API"})
    conversation.status, conversation.error_code, conversation.error_message = "pending", None, None
    return deepcopy(snapshot)


def finish_turn(conversation: Conversation, result) -> None:
    """Commit a validated definitive response or retain a transport-failed payload."""
    if conversation.pending is None:
        return
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        conversation.status = "unavailable"
        conversation.error_code = getattr(result, "error_code", None) or "service_unavailable"
        conversation.error_message = getattr(result, "error_message", None) or "Không kết nối được dịch vụ."
        return
    try:
        response = AgentResponse.model_validate(data)
    except (TypeError, ValueError):
        conversation.status = "unavailable"
        conversation.error_code = "malformed_response"
        conversation.error_message = "Phản hồi từ API không đúng contract."
        return
    if response.session_id != conversation.pending["session_id"] or response.turn_id != conversation.pending["turn_id"]:
        conversation.status = "unavailable"
        conversation.error_code = "malformed_response"
        conversation.error_message = "Phản hồi từ API không khớp phiên hoặc lượt gửi."
        return
    turn_id = response.turn_id
    if turn_id not in conversation._finished_turns:
        conversation._finished_turns.add(turn_id)
        if response.status == "completed" and response.reply:
            conversation.messages.append({"role": "assistant", "text": conversation.vault.redact(response.reply), "source": "API"})
    conversation.status = response.status
    conversation.error_code = response.error.code if response.error else None
    conversation.error_message = getattr(result, "error_message", None) if response.error else None
    conversation.identifiers.clear()
    conversation.pending = None
