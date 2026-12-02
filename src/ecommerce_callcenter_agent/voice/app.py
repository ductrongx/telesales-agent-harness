"""HTTP surface of voice calls (design §10.2): create, follow (SSE), speak by text, hang up.

Events are pushed from the call's in-memory bus, not polled from SQLite. Customer and staff
words in events are redacted for display exactly like chat messages.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from ecommerce_callcenter_agent.agent.contracts import BusinessDate
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.guardrails.output import display_text, render_chat_payload
from ecommerce_callcenter_agent.guardrails.pii import PIIVault

from .call import CallLimitError, VoiceCall
from .service import VoiceError, VoiceService

router = APIRouter(prefix="/voice", tags=["voice"])
LOGGER = logging.getLogger(__name__)

CallId = Annotated[str, StringConstraints(pattern=r"^call-[0-9a-f]{12}$")]
Utterance = Annotated[str, StringConstraints(min_length=1, max_length=2000, pattern=r"\S")]
_ERRORS = {status: {"model": ErrorResponse} for status in (404, 409, 501, 503)}
HEARTBEAT_S = 15.0

_MESSAGES = {
    "voice_not_configured": "Dịch vụ cuộc gọi chưa được cấu hình.",
    "voice_unavailable": "Model giọng nói (STT/TTS) chưa sẵn sàng; chạy scripts/voice/setup_models.py.",
    "voice_dependencies": "Môi trường Python thiếu hoặc lỗi thư viện thoại. Kiểm tra .venv, Pipecat và ONNX Runtime.",
    "voice_engine_failed": "Máy chủ không khởi tạo được Audio Engine. Kiểm tra log voice để xem thành phần lỗi.",
    "voice_busy": "Đang có quá nhiều cuộc gọi cùng lúc.",
    "call_not_found": "Không tìm thấy cuộc gọi.",
    "call_ended": "Cuộc gọi đã kết thúc.",
    "conversation_closed": "Cuộc gọi đã kết thúc.",
    "audio_connected": "Cuộc gọi này đã có kết nối âm thanh.",
    "already_assigned": "Cuộc gọi này đã có nhân viên khác nhận.",
    "not_waiting": "Cuộc gọi chưa ở trạng thái chờ nhân viên.",
    "no_handoff": "Cuộc gọi chưa có yêu cầu chuyển cho nhân viên.",
    "not_staff_active": "Nhân viên chưa nhận cuộc gọi này.",
    "no_audio": "Khách chưa có kết nối âm thanh để nối micro nhân viên.",
    "offer_failed": "Không thiết lập được kết nối âm thanh.",
    "not_implemented": "Chức năng này chưa có trong bản hiện tại.",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CallInput(StrictModel):
    call_date: BusinessDate
    phone: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class UtteranceInput(StrictModel):
    text: Utterance


StaffId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^\S+$")]


class TakeoverInput(StrictModel):
    staff_id: StaffId


class StaffSayInput(StrictModel):
    staff_id: StaffId
    text: Utterance
    force: bool = False


class StaffOfferInput(StrictModel):
    staff_id: StaffId
    sdp: Annotated[str, Field(min_length=1, max_length=100_000)]
    type: Literal["offer"]


class StaffAudioStopInput(StrictModel):
    staff_id: StaffId
    pc_id: Annotated[str, Field(min_length=1, max_length=256)]


class OfferInput(StrictModel):
    sdp: Annotated[str, Field(min_length=1, max_length=100_000)]
    type: Literal["offer"]


def _fail(status: int, code: str):
    raise ApiError(status, code, _MESSAGES[code]) from None


def _service(request: Request) -> VoiceService:
    services = getattr(request.app.state, "services", None)
    voice = getattr(services, "voice", None) if services is not None else None
    if voice is None:
        _fail(503, "voice_not_configured")
    return voice


def _call(service: VoiceService, call_id: str) -> VoiceCall:
    try:
        return service.get(call_id)
    except VoiceError as error:
        _fail(404, error.code)


def _vault(request: Request, call: VoiceCall):
    """This call's conversation vault, so a token renders as the value it stands for."""
    service = getattr(getattr(request.app.state, "services", None), "chat", None)
    accessor = getattr(service, "display_vault", None)
    return accessor(call.conversation_id) if accessor is not None else None


def _public(call: VoiceCall, vault=None) -> dict:
    summary = call.summary()
    # Last four digits, never the vault's token syntax: a screen that showed
    # "[[PHONE_1]]" told the person nothing and leaked an internal detail.
    summary["phone"] = display_text(call.phone, vault or PIIVault()) if call.phone else None
    return summary


def render_event(event: dict, vault=None) -> dict:
    """An event as a browser may show it: people's words masked, the bot's left as said."""
    rendered = render_chat_payload(event, vault)
    if event.get("speaker") in ("customer", "staff") and "text" in event:
        rendered["text"] = display_text(event["text"], (vault or PIIVault()).copy())
    return rendered


@router.post("/calls", status_code=201, responses=_ERRORS, summary="Start a hotline call")
async def create_call(body: CallInput, request: Request):
    service = _service(request)
    try:
        call = await service.start_call(call_date=body.call_date, phone=body.phone)
    except CallLimitError:
        _fail(503, "voice_busy")
    return {"call": _public(call, _vault(request, call)), "audio_ready": service.audio_ready,
            "audio_error": service.audio_error}


@router.get("/calls", summary="Calls in progress")
async def list_calls(request: Request):
    return {"calls": [_public(call, _vault(request, call))
                      for call in _service(request).active()]}


@router.get("/calls/{call_id}", responses=_ERRORS, summary="Read a hotline call")
async def get_call(call_id: CallId, request: Request):
    service = _service(request)
    call = _call(service, call_id)
    return {"call": _public(call, _vault(request, call)), "audio_ready": service.audio_ready,
            "audio_error": service.audio_error}


@router.get("/calls/{call_id}/events", responses=_ERRORS, summary="Server-sent events of a call")
async def call_events(call_id: CallId, request: Request,
                      last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                      after_id: int | None = Query(default=None, ge=0),
                      staff_id: StaffId | None = None):
    call = _call(_service(request), call_id)
    try:
        cursor = after_id if after_id is not None else int(last_event_id or "0")
        if cursor < 0:
            raise ValueError
    except ValueError:
        raise ApiError(422, "validation_error", "Yêu cầu không hợp lệ.") from None
    queue = call.bus.subscribe(after=cursor)

    async def stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except TimeoutError:
                    if await request.is_disconnected():
                        return
                    yield ": heartbeat\n\n"
                    continue
                if event is None:
                    return
                if event["type"] == "copilot.suggestion" or (
                    event["type"] == "guard.alert" and event.get("source") == "voice"
                ):
                    if not staff_id or staff_id != event.get("staff_id") or staff_id != call.staff_id:
                        continue
                data = json.dumps(render_event(event, _vault(request, call)),
                                  ensure_ascii=False, separators=(",", ":"))
                yield f"id: {event['id']}\nevent: {event['type']}\ndata: {data}\n\n"
        finally:
            call.bus.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/calls/{call_id}/utterance", status_code=202, responses=_ERRORS,
             summary="The customer's words as text, committed as one turn")
async def post_utterance(call_id: CallId, body: UtteranceInput, request: Request):
    service = _service(request)
    try:
        return await service.utterance(call_id, body.text)
    except VoiceError as error:
        _fail(404 if error.code == "call_not_found" else 409, error.code)


@router.post("/calls/{call_id}/hangup", responses=_ERRORS, summary="End the call")
async def hangup(call_id: CallId, request: Request):
    service = _service(request)
    _call(service, call_id)
    ended = await service.hangup(call_id)
    return {"call": _public(ended, _vault(request, ended))}


def _needs_audio(request: Request, call_id: str) -> None:
    service = _service(request)
    _call(service, call_id)
    if not service.audio_ready:
        _fail(503, service.audio_error or "voice_unavailable")
    _fail(501, "not_implemented")


@router.post("/calls/{call_id}/offer", responses=_ERRORS, summary="WebRTC SDP offer (audio)")
async def offer(call_id: CallId, body: OfferInput, request: Request):
    service = _service(request)
    _call(service, call_id)
    try:
        return await service.accept_offer(call_id, body.sdp, body.type)
    except VoiceError as error:
        status = {"call_not_found": 404, "call_ended": 409, "audio_connected": 409}.get(error.code, 503)
        _fail(status, error.code)
    except Exception:  # noqa: BLE001 - a malformed SDP or an ICE failure is the client's connection problem
        LOGGER.exception("WebRTC offer of %s failed", call_id)
        _fail(503, "offer_failed")


_STAFF_STATUS = {"call_not_found": 404, "call_ended": 409, "already_assigned": 409, "not_waiting": 409,
                 "no_handoff": 409, "not_staff_active": 409, "no_audio": 409, "audio_connected": 409,
                 "voice_unavailable": 503, "voice_dependencies": 503, "voice_engine_failed": 503,
                 "offer_failed": 503, "conversation_closed": 409}


@router.post("/calls/{call_id}/staff/offer", responses=_ERRORS, summary="Staff microphone (audio)")
async def staff_offer(call_id: CallId, body: StaffOfferInput, request: Request):
    service = _service(request)
    _call(service, call_id)
    try:
        return await service.staff_offer(call_id, body.staff_id, body.sdp, body.type)
    except VoiceError as error:
        _fail(_STAFF_STATUS.get(error.code, 409), error.code)
    except Exception:  # noqa: BLE001
        LOGGER.exception("staff WebRTC offer of %s failed", call_id)
        _fail(503, "offer_failed")


@router.post("/calls/{call_id}/takeover", responses=_ERRORS, summary="Staff takes the call")
async def takeover(call_id: CallId, body: TakeoverInput, request: Request):
    service = _service(request)
    _call(service, call_id)
    try:
        taken = await service.takeover(call_id, body.staff_id)
        return {"call": _public(taken, _vault(request, taken))}
    except VoiceError as error:
        _fail(_STAFF_STATUS.get(error.code, 409), error.code)


@router.delete("/calls/{call_id}/staff/offer", responses=_ERRORS, status_code=204,
               summary="Disconnect staff audio")
async def stop_staff_audio(call_id: CallId, body: StaffAudioStopInput, request: Request):
    service = _service(request)
    _call(service, call_id)
    try:
        await service.stop_staff_audio(call_id, body.staff_id, body.pc_id)
    except VoiceError as error:
        _fail(_STAFF_STATUS.get(error.code, 409), error.code)


@router.post("/calls/{call_id}/staff/say", responses=_ERRORS, summary="Staff reply read to the customer")
async def staff_say(call_id: CallId, body: StaffSayInput, request: Request):
    service = _service(request)
    _call(service, call_id)
    try:
        return await service.staff_say(call_id, body.staff_id, body.text, force=body.force)
    except VoiceError as error:
        _fail(_STAFF_STATUS.get(error.code, 409), error.code)


@router.post("/calls/{call_id}/release", responses=_ERRORS, summary="Give the call back to the bot")
async def release(call_id: CallId, request: Request):
    _call(_service(request), call_id)
    _fail(501, "not_implemented")
