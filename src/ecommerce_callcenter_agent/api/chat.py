"""Persistent customer and staff chat endpoints."""
from __future__ import annotations

import asyncio
import json

import re
from datetime import date, datetime, timedelta, timezone

from pydantic import field_validator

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

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None

        normalized = re.sub(r"[ .-]", "", value.strip())

        if not re.fullmatch(
            r"(?:0|\+84|84)[35789][0-9]{8}",
            normalized
        ):
            raise ValueError("Số điện thoại không hợp lệ.")

        return value




class ConversationInput(StrictModel):
    channel: Channel
    call_date: BusinessDate
    identifiers: IdentifiersInput = Field(
        default_factory=IdentifiersInput
    )

    @field_validator("call_date")
    @classmethod
    def validate_call_date(cls, value):
        call_day = (
            date.fromisoformat(value)
            if isinstance(value, str)
            else value
        )

        if isinstance(call_day, datetime):
            call_day = call_day.date()

        today = datetime.now(
            timezone(timedelta(hours=7))
        ).date()

        if call_day > today:
            raise ValueError(
                "Ngày gọi không được nằm trong tương lai."
            )

        return value



class MessageInput(StrictModel):
    client_message_id: OpaqueId
    content: Text


class StaffMessageInput(MessageInput):
    staff_id: StaffId
    force: bool = False
    suggestion_id: OpaqueId | None = None
    suggestion_revision: int | None = None
    warning_token: OpaqueId | None = None
    check_only: bool = False


class StaffInput(StrictModel):
    staff_id: StaffId


class CallbackOutcomeInput(StrictModel):
    """Kết quả một cuộc gọi lại. ``callback_at`` chỉ dùng khi dời lịch."""

    staff_id: StaffId
    outcome: Literal["done", "noanswer", "cancelled", "rescheduled"]
    callback_at: Annotated[str, StringConstraints(
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")] | None = None
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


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
        "call_ended": "Cuộc gọi đã kết thúc.",
        "not_waiting": "Cuộc gọi chưa ở trạng thái chờ nhân viên.",
        "no_handoff": "Cuộc gọi chưa có yêu cầu chuyển cho nhân viên.",
        "message_conflict": "ID tin nhắn đã được dùng với nội dung hoặc người gửi khác.",
        "invalid_handoff_state": "Dữ liệu bàn giao từ agent chưa hợp lệ.",
        "handoff_conflict": "Kết quả bàn giao không khớp với case đã được ghi nhận.",
        "callback_not_found": "Không tìm thấy lịch hẹn gọi lại.",
        "invalid_callback_state": "Dữ liệu lịch hẹn từ agent chưa hợp lệ.",
        "invalid_callback_status": "Trạng thái lịch hẹn không hợp lệ.",
        "invalid_callback_outcome": "Kết quả cuộc gọi không hợp lệ.",
        "callback_already_resolved": "Lịch hẹn này đã được xử lý.",
        "callback_already_scheduled": "Đã có lịch hẹn khác vào đúng giờ này.",
        "callback_change_unidentified": "Chưa xác định được lịch cần đổi; vui lòng nhờ nhân viên kiểm tra.",
        "callback_time_required": "Chọn ngày và giờ hẹn mới.",
        "invalid_callback_time": "Giờ hẹn không hợp lệ.",
        "callback_in_past": "Giờ hẹn mới đã ở quá khứ.",
        "address_request_not_found": "Không tìm thấy yêu cầu đổi địa chỉ.",
        "address_request_decided": "Yêu cầu đổi địa chỉ này đã được xử lý.",
        "address_application_pending": "Chưa xác minh được kết quả đổi địa chỉ. Hãy thử xác nhận lại yêu cầu này.",
        "address_application_rejected": "Hệ thống đơn hàng chưa chấp nhận địa chỉ mới. Hãy kiểm tra lại đơn.",
        "copilot_mode": "Cuộc trò chuyện đang ở chế độ copilot; thoại vẫn tự động nên tạm không nhận.",
        "copilot_pending": "Đang có câu gợi ý chờ nhân viên gửi.",
    }
    raise ApiError(status, code, messages.get(code, "Yêu cầu trò chuyện không thể được xử lý.")) from None


def _vault(service, conversation_id):
    """The vault that makes this conversation's own tokens readable, or ``None``."""
    accessor = getattr(service, "display_vault", None)
    return accessor(conversation_id) if accessor is not None and conversation_id else None


async def _invoke(fn, *args, vault=None, scope=None, owner=False, **kwargs):
    """Call the service, then render the result for display.

    ``scope`` is ``(service, conversation_id)`` and is read *after* the call: a turn
    mints this conversation's tokens while it runs, and a vault taken beforehand would
    not hold them.
    """
    try:
        result = await fn(*args, **kwargs)
    except ChatError as exc:
        _raise_chat(exc)
    if scope is not None:
        vault = _vault(*scope)
    return render_chat_payload(result, vault, owner=owner)


async def _invoke_scoped(service, fn, *args, key="id", **kwargs):
    """Render a list where each row belongs to a different conversation.

    One vault per row, never one for the batch: resolving conversation B's token with
    conversation A's vault would show the wrong customer's name.
    """
    try:
        rows = await fn(*args, **kwargs)
    except ChatError as exc:
        _raise_chat(exc)
    return [render_chat_payload(row, _vault(service, row.get(key))) for row in rows]


@router.get("/conversations")
async def list_conversations(request: Request, owner_type: Literal["agent", "queue", "staff"] | None = None,
                             status: Literal["active", "closed"] | None = None, staff_id: StaffId | None = None,
                             before_id: OpaqueId | None = None, limit: int = Query(default=50, ge=1, le=100)):
    service = _service(request)
    return {"conversations": await _invoke_scoped(
        service, service.list_conversations, owner_type=owner_type, status=status,
        staff_id=staff_id, before_id=before_id, limit=limit)}


@router.get("/staff/conversations/{conversation_id}/context")
async def get_staff_context(conversation_id: OpaqueId, request: Request):
    service = _service(request)
    return await _invoke(service.get_staff_context, conversation_id, include_copilot=True,
                         scope=(service, conversation_id))


@router.post("/conversations", status_code=201)
async def create_conversation(body: ConversationInput, request: Request):
    return await _invoke(_service(request).create_conversation, channel=body.channel,
                         call_date=body.call_date, identifiers=body.identifiers.model_dump(exclude_none=True))


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: OpaqueId, request: Request):
    service = _service(request)
    return await _invoke(service.get_conversation, conversation_id,
                         scope=(service, conversation_id))


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(conversation_id: OpaqueId, request: Request,
                        after_sequence: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100),
                        viewer: Literal["customer"] | None = Query(default=None)):
    """History of one conversation.

    ``viewer=customer`` is the customer's own chat page asking for its own thread: the
    messages that page sent are returned as the person typed them, because masking a
    number back to its author hides nothing from anybody and reads as a fault. It is a
    display choice, not a claim of authentication -- holding the conversation ID is what
    reaches this data either way, and every other surface stays masked.
    """
    service = _service(request)
    owner = viewer == "customer"
    try:
        rows = await service.list_messages(conversation_id, after_sequence=after_sequence,
                                           limit=limit, owner=owner)
    except ChatError as exc:
        _raise_chat(exc)
    # The service rendered already; this pass is the same policy over the same vault,
    # so both halves agree instead of one re-masking what the other restored.
    return {"messages": render_chat_payload(rows, _vault(service, conversation_id),
                                            owner=owner)}


@router.post("/conversations/{conversation_id}/messages")
async def send_message(conversation_id: OpaqueId, body: MessageInput, request: Request):
    service = _service(request)
    result = await _invoke(service.send_message, conversation_id,
                           client_message_id=body.client_message_id, content=body.content,
                           scope=(service, conversation_id))
    status = result.get("status")
    if status in {"processing", "failed", "interrupted"}:
        return JSONResponse(status_code={"processing": 202, "failed": 502, "interrupted": 409}[status], content=result)
    return result


@router.post("/staff/conversations/{conversation_id}/messages")
async def send_staff_message(conversation_id: OpaqueId, body: StaffMessageInput, request: Request):
    service = _service(request)
    return await _invoke(service.send_staff_message, conversation_id, staff_id=body.staff_id,
                         client_message_id=body.client_message_id, content=body.content,
                         force=body.force, suggestion_id=body.suggestion_id,
                         suggestion_revision=body.suggestion_revision,
                         warning_token=body.warning_token, check_only=body.check_only, scope=(service, conversation_id))


@router.post("/conversations/{conversation_id}/close")
async def close_conversation(conversation_id: OpaqueId, request: Request):
    service = _service(request)
    return await _invoke(service.close_conversation, conversation_id,
                         scope=(service, conversation_id))


@router.get("/staff/handoffs")
async def list_handoffs(request: Request, staff_id: StaffId | None = None,
                        status: str = Query(default="queued", pattern=r"^(queued|unknown|accepted|all)$"),
                        after: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100)):
    service = _service(request)
    return {"handoffs": await _invoke_scoped(
        service, service.list_handoffs, key="conversation_id", staff_id=staff_id,
        status=status, after=after, limit=limit)}


@router.get("/staff/handoffs/{handoff_id}")
async def get_handoff(handoff_id: OpaqueId, request: Request):
    service = _service(request)
    return await _invoke(service.get_handoff, handoff_id,
                         scope=(service, service.conversation_of_handoff(handoff_id)))


@router.get("/staff/handoff-events")
async def handoff_events(request: Request,
                         last_event_id: str | None = Header(default=None, alias="Last-Event-ID")):
    """Invalidate the staff queue without exposing customer data in the feed."""
    try:
        cursor = event_cursor(None, last_event_id)
    except ValueError:
        raise ApiError(422, "validation_error", "Yêu cầu không hợp lệ.") from None
    store = _service(request).store

    async def stream():
        nonlocal cursor
        yield ": connected\n\n"
        heartbeat = asyncio.get_running_loop().time()
        while not await request.is_disconnected():
            latest = store.latest_handoff_change(after_id=cursor)
            if latest is not None:
                cursor = latest
                yield f"id: {cursor}\nevent: handoff.changed\ndata: {{}}\n\n"
            now = asyncio.get_running_loop().time()
            if now - heartbeat >= 15:
                yield ": heartbeat\n\n"
                heartbeat = now
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/staff/callbacks")
async def list_callbacks(request: Request,
                         status: str = Query(default="open",
                                             pattern=r"^(open|scheduled|noanswer|done|cancelled|all)$"),
                         after: int = Query(default=0, ge=0),
                         limit: int = Query(default=50, ge=1, le=100),
                         conversation_id: OpaqueId | None = None):
    """Việc cần gọi lại, sớm nhất trước. Mỗi dòng render bằng vault của hội thoại của nó."""
    from ecommerce_callcenter_agent.callback_rules import rules_summary

    service = _service(request)
    return {"callbacks": await _invoke_scoped(service, service.list_callbacks,
                                              key="conversation_id", status=status,
                                              after=after, limit=limit, conversation_id=conversation_id),
            "rules": rules_summary(),
            "simulation_now": service.callback_simulation_now}


@router.get("/staff/callback-events")
async def callback_events(request: Request,
                          last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                          after_id: int | None = Query(default=None, ge=0)):
    """Staff callback invalidations from the committed event store."""
    try:
        cursor = event_cursor(after_id, last_event_id)
    except ValueError:
        raise ApiError(422, "validation_error", "Yêu cầu không hợp lệ.") from None
    service = _service(request)

    async def stream():
        nonlocal cursor
        heartbeat = asyncio.get_running_loop().time()
        while not await request.is_disconnected():
            batch = await service.list_callback_events(after_id=cursor)
            for event in batch:
                cursor = event["id"]
                # Opaque IDs let each staff view invalidate only its own conversation.
                callback = (event.get("data") or {}).get("callback") or {}
                data = json.dumps({"id": callback.get("id"), "conversation_id": event["conversation_id"]},
                                  separators=(",", ":"))
                yield f"id: {cursor}\nevent: {event['type']}\ndata: {data}\n\n"
            now = asyncio.get_running_loop().time()
            if now - heartbeat >= 15:
                yield ": heartbeat\n\n"
                heartbeat = now
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/staff/callbacks/{callback_id}")
async def get_callback(callback_id: OpaqueId, request: Request):
    service = _service(request)
    return await _invoke(service.get_callback, callback_id,
                         scope=(service, service.conversation_of_callback(callback_id)))


@router.post("/staff/callbacks/{callback_id}/outcome")
async def resolve_callback(callback_id: OpaqueId, body: CallbackOutcomeInput, request: Request):
    """Nhân viên ghi lại kết quả cuộc gọi, hoặc dời lịch sang giờ khác."""
    service = _service(request)
    return await _invoke(service.resolve_callback, callback_id, outcome=body.outcome,
                         staff_id=body.staff_id, callback_at=body.callback_at, note=body.note,
                         scope=(service, service.conversation_of_callback(callback_id)))


class AddressDecisionInput(StrictModel):
    """Nhân viên xác nhận hoặc từ chối một yêu cầu đổi địa chỉ giao hàng."""

    staff_id: StaffId
    approve: bool
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


@router.get("/staff/address-requests")
async def list_address_requests(request: Request,
                                status: str = Query(default="pending",
                                                    pattern=r"^(pending|confirmed|rejected|all)$")):
    """Yêu cầu đổi địa chỉ do trợ lý AI ghi nhận, chờ nhân viên xác nhận."""
    service = _service(request)
    return {"requests": await _invoke_scoped(service, service.list_address_requests,
                                             key="conversation_id", status=status)}


@router.post("/staff/address-requests/{request_id}/decision")
async def decide_address_request(request_id: OpaqueId, body: AddressDecisionInput, request: Request):
    service = _service(request)
    return await _invoke(service.decide_address_request, request_id, approve=body.approve,
                         staff_id=body.staff_id, note=body.note,
                         scope=(service, service.conversation_of_address_request(request_id)))


@router.post("/staff/handoffs/{handoff_id}/accept")
async def accept_handoff(handoff_id: OpaqueId, body: StaffInput, request: Request):
    service = _service(request)
    voice = getattr(request.app.state.services, "voice", None)
    accept = voice.accept_handoff if voice is not None else service.accept_handoff
    return await _invoke(accept, handoff_id, staff_id=body.staff_id,
                         scope=(service, service.conversation_of_handoff(handoff_id)))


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
                 after_id: int | None = Query(default=None, ge=0),
                 viewer: Literal["customer"] | None = Query(default=None)):
    """Live events for one conversation.

    ``viewer=customer`` means the same thing here as on the history route, so a message
    the customer has just sent reads the same whether it arrived live or after a reload.
    """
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
            # Fresh each batch: the turn that produced these events also minted the
            # tokens they carry, so a vault read once at subscribe time would be stale.
            vault = _vault(service, conversation_id)
            for event in batch:
                cursor = event["id"]
                data = json.dumps(
                    render_chat_payload({**event["data"], "conversation_id": conversation_id},
                                        vault, owner=viewer == "customer"),
                    ensure_ascii=False, separators=(",", ":"))
                yield f"id: {cursor}\nevent: {event['type']}\ndata: {data}\n\n"
            now = asyncio.get_running_loop().time()
            if now - heartbeat >= 15:
                yield ": heartbeat\n\n"
                heartbeat = now
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
