"""Persistent customer and staff chat endpoints."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from typing import Literal
from typing_extensions import Annotated

from ecommerce_callcenter_agent.agent.contracts import BusinessDate, Channel
from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload

router = APIRouter(tags=["chat"])


def _safe_id(value: str) -> str:
    try:
        safe_source_id(value)
    except ValueError:
        raise ValueError("Invalid opaque ID") from None
    return value


OpaqueId = Annotated[str, StringConstraints(min_length=1, max_length=128), AfterValidator(_safe_id)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=16000, pattern=r"\S")]
StaffId = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^\S+$"), AfterValidator(_safe_id)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class IdentifiersInput(StrictModel):
    phone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    zalo_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    fb_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class ConversationInput(StrictModel):
    channel: Channel
    call_date: BusinessDate
    identifiers: IdentifiersInput = Field(default_factory=IdentifiersInput)


class MessageInput(StrictModel):
    client_message_id: OpaqueId
    content: Text


class StaffMessageInput(MessageInput):
    staff_id: StaffId


class StaffInput(StrictModel):
    staff_id: StaffId


def _service(request: Request):
    services = getattr(request.app.state, "services", None)
    chat = getattr(services, "chat", None) if services is not None else None
    if chat is None:
        raise ApiError(503, "chat_not_configured", "Dịch vụ trò chuyện chưa được cấu hình.")
    return chat


def _raise_chat(exc: ChatError) -> None:
    code = getattr(exc, "code", "chat_error")
    status = (404 if code.endswith("_not_found") else
              503 if code in {"chat_not_configured", "backend_unavailable"} else
              504 if code == "backend_timeout" else
              502 if code == "backend_error" else 409)
    messages = {
        "conversation_not_found": "Không tìm thấy cuộc trò chuyện.",
        "handoff_not_found": "Không tìm thấy yêu cầu hỗ trợ.",
        "chat_not_configured": "Dịch vụ trò chuyện chưa được cấu hình.",
        "backend_unavailable": "Dịch vụ trò chuyện hiện không khả dụng.",
        "backend_timeout": "Dịch vụ trò chuyện đã hết thời gian phản hồi.",
        "backend_error": "Không thể xử lý tin nhắn lúc này.",
        "staff_not_assigned": "Sale chưa nhận cuộc trò chuyện này.",
        "conversation_closed": "Phiên chat đã kết thúc.",
        "handoff_already_assigned": "Yêu cầu đã được một sale khác tiếp nhận.",
        "message_conflict": "ID tin nhắn đã được dùng với nội dung hoặc người gửi khác.",
        "invalid_handoff_state": "Dữ liệu bàn giao từ agent chưa hợp lệ.",
        "handoff_conflict": "Kết quả bàn giao không khớp với case đã được ghi nhận.",
    }
    raise ApiError(status, code, messages.get(code, "Yêu cầu trò chuyện không thể được xử lý.")) from None


async def _invoke(fn, *args, **kwargs):
    try:
        return render_chat_payload(await fn(*args, **kwargs))
    except ChatError as exc:
        _raise_chat(exc)


@router.get("/conversations")
async def list_conversations(request: Request, owner_type: Literal["agent", "queue", "staff"] | None = None,
                             status: Literal["active", "closed"] | None = None, staff_id: StaffId | None = None,
                             before_id: OpaqueId | None = None, limit: int = Query(default=50, ge=1, le=100)):
    return {"conversations": await _invoke(_service(request).list_conversations, owner_type=owner_type,
                                           status=status, staff_id=staff_id, before_id=before_id, limit=limit)}


@router.get("/staff/conversations/{conversation_id}/context")
async def get_staff_context(conversation_id: OpaqueId, request: Request):
    return await _invoke(_service(request).get_staff_context, conversation_id)


@router.post("/conversations", status_code=201)
async def create_conversation(body: ConversationInput, request: Request):
    return await _invoke(_service(request).create_conversation, channel=body.channel,
                         call_date=body.call_date, identifiers=body.identifiers.model_dump(exclude_none=True))


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: OpaqueId, request: Request):
    return await _invoke(_service(request).get_conversation, conversation_id)


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(conversation_id: OpaqueId, request: Request,
                        after_sequence: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100)):
    return {"messages": await _invoke(_service(request).list_messages, conversation_id,
                                       after_sequence=after_sequence, limit=limit)}


@router.post("/conversations/{conversation_id}/messages")
async def send_message(conversation_id: OpaqueId, body: MessageInput, request: Request):
    result = await _invoke(_service(request).send_message, conversation_id,
                           client_message_id=body.client_message_id, content=body.content)
    status = result.get("status")
    if status in {"processing", "failed", "interrupted"}:
        return JSONResponse(status_code={"processing": 202, "failed": 502, "interrupted": 409}[status], content=result)
    return result


@router.post("/staff/conversations/{conversation_id}/messages")
async def send_staff_message(conversation_id: OpaqueId, body: StaffMessageInput, request: Request):
    return await _invoke(_service(request).send_staff_message, conversation_id, staff_id=body.staff_id,
                         client_message_id=body.client_message_id, content=body.content)


@router.post("/conversations/{conversation_id}/close")
async def close_conversation(conversation_id: OpaqueId, request: Request):
    return await _invoke(_service(request).close_conversation, conversation_id)


@router.get("/staff/handoffs")
async def list_handoffs(request: Request, staff_id: StaffId | None = None,
                        status: str = Query(default="queued", pattern=r"^(queued|unknown|accepted|all)$"),
                        after: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100)):
    return {"handoffs": await _invoke(_service(request).list_handoffs, staff_id=staff_id,
                                       status=status, after=after, limit=limit)}


@router.get("/staff/handoffs/{handoff_id}")
async def get_handoff(handoff_id: OpaqueId, request: Request):
    return await _invoke(_service(request).get_handoff, handoff_id)


@router.post("/staff/handoffs/{handoff_id}/accept")
async def accept_handoff(handoff_id: OpaqueId, body: StaffInput, request: Request):
    return await _invoke(_service(request).accept_handoff, handoff_id, staff_id=body.staff_id)


def event_cursor(after_id: int | None, last_event_id: str | None) -> int:
    """Where an event feed resumes: after the later of ``after_id`` and ``Last-Event-ID``.

    A browser that reconnects by itself repeats the URL it first opened (with its old
    ``after_id``) and adds the id of the last event it received, so the later one is right.
    """
    seen = int(last_event_id or "0")
    if seen < 0:
        raise ValueError("negative event id")
    return max(after_id or 0, seen)


@router.get("/conversations/{conversation_id}/events")
async def events(conversation_id: OpaqueId, request: Request,
                 last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                 after_id: int | None = Query(default=None, ge=0)):
    service = _service(request)
    try:
        cursor = event_cursor(after_id, last_event_id)
        await service.list_events(conversation_id, after_id=cursor, limit=100)
    except ValueError:
        raise ApiError(422, "validation_error", "Yêu cầu không hợp lệ.") from None
    except ChatError as exc:
        _raise_chat(exc)

    async def stream():
        nonlocal cursor
        heartbeat = asyncio.get_running_loop().time()
        while not await request.is_disconnected():
            try:
                batch = await service.list_events(conversation_id, after_id=cursor, limit=100)
            except ChatError:
                return
            for event in batch:
                cursor = event["id"]
                data = json.dumps(render_chat_payload(event["data"]), ensure_ascii=False, separators=(",", ":"))
                yield f"id: {cursor}\nevent: {event['type']}\ndata: {data}\n\n"
            now = asyncio.get_running_loop().time()
            if now - heartbeat >= 15:
                yield ": heartbeat\n\n"
                heartbeat = now
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
