"""C.6 Copilot routes: thin wrappers over the chat service, no AI logic here."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from typing_extensions import Annotated

from ecommerce_callcenter_agent.api.chat import (
    OpaqueId, StaffId, StrictModel, Text, _service, _vault,
)
from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.chat.copilot import CopilotUnacknowledged
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload

#: Kept out of the published OpenAPI operation list, which is pinned as the M1 contract.
router = APIRouter(tags=["copilot"], include_in_schema=False)

Hint = Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"\S")]
Reason = Annotated[str, StringConstraints(max_length=1000)]

_MESSAGES = {
    "conversation_not_found": (404, "Không tìm thấy cuộc trò chuyện."),
    "conversation_closed": (409, "Phiên chat đã kết thúc."),
    "copilot_pending": (409, "Đang có câu gợi ý chờ gửi; gửi hoặc bỏ trước khi nhận lượt mới."),
    "copilot_nothing_pending": (409, "Không có gợi ý nào đang chờ."),
    "copilot_wrong_pending": (409, "Gợi ý đang chờ không phải loại này."),
    "copilot_stale": (409, "Gợi ý đã thay đổi. Hãy tải lại trước khi thao tác."),
    "copilot_off": (409, "Cuộc trò chuyện chưa bật chế độ copilot."),
    "copilot_voice_layout": (409, "Gợi ý cho hotline nằm trong màn hình cuộc gọi."),
    "copilot_mode": (409, "Cuộc trò chuyện đang ở chế độ copilot."),
    "copilot_unavailable": (503, "Copilot chưa sẵn sàng."),
    "bad_edit": (409, "Tham số sửa không hợp lệ."),
    "invalid_mode": (422, "Chế độ không hợp lệ."),
}


class ModeInput(StrictModel):
    mode: Literal["auto", "copilot"]
    staff_id: StaffId | None = None


class SuggestInput(StrictModel):
    text: Text


class TurnInput(StrictModel):
    staff_id: StaffId | None = None
    turn_id: OpaqueId | None = None
    revision: int | None = None


class RewriteInput(TurnInput):
    hint: Hint


class DecideInput(TurnInput):
    approve: bool
    reason: Reason | None = None
    edits: dict[str, dict[str, str | int]] | None = None


class ReviseInput(StrictModel):
    text: Text
    hint: Hint | None = None


class CheckInput(StrictModel):
    text: Text


class SendInput(StrictModel):
    text: Text
    acknowledged: bool = False
    staff_id: StaffId | None = None


def _raise(exc: ChatError):
    code = getattr(exc, "code", "chat_error")
    if code in _MESSAGES:
        status, message = _MESSAGES[code]
        raise ApiError(status, code, message) from None
    from ecommerce_callcenter_agent.api.chat import _raise_chat

    _raise_chat(exc)


async def _call(request: Request, conversation_id: str, method: str, **kwargs):
    service = _service(request)
    fn = getattr(service, method, None)
    if fn is None:
        raise ApiError(503, "copilot_unavailable", "Copilot chưa sẵn sàng.")
    try:
        current = service.store.get_conversation(conversation_id)
        if current["owner_type"] != "staff" and method not in ("set_mode", "copilot_state"):
            raise ChatError("staff_not_assigned")
        if current["owner_type"] == "staff" and method not in (
            "set_mode", "copilot_state", "staff_copilot_decide", "staff_copilot_rewrite",
            "staff_copilot_discard",
        ):
            raise ChatError("staff_not_assigned")
        result = await fn(conversation_id, **kwargs)
    except CopilotUnacknowledged as exc:
        return JSONResponse(status_code=422, content={
            "error": {"code": "copilot_unacknowledged",
                      "message": "Câu trả lời có cảnh báo; xác nhận \"Vẫn gửi\" để gửi."},
            "findings": render_chat_payload(exc.findings, _vault(service, conversation_id))})
    except ChatError as exc:
        _raise(exc)
    except ValueError:
        raise ApiError(409, "copilot_nothing_pending", "Không có gợi ý nào đang chờ.") from None
    return render_chat_payload(result, _vault(service, conversation_id))


@router.put("/conversations/{conversation_id}/mode")
@router.post("/conversations/{conversation_id}/mode")
async def set_mode(conversation_id: OpaqueId, body: ModeInput, request: Request):
    return await _call(request, conversation_id, "set_mode", mode=body.mode, staff_id=body.staff_id)


@router.get("/conversations/{conversation_id}/copilot")
async def copilot_state(conversation_id: OpaqueId, request: Request, staff_id: StaffId | None = None):
    return await _call(request, conversation_id, "copilot_state", staff_id=staff_id)


@router.post("/conversations/{conversation_id}/copilot/suggest")
async def suggest(conversation_id: OpaqueId, body: SuggestInput, request: Request):
    return await _call(request, conversation_id, "copilot_suggest", text=body.text)


@router.post("/conversations/{conversation_id}/copilot/rewrite")
async def rewrite(conversation_id: OpaqueId, body: RewriteInput, request: Request):
    if body.staff_id:
        return await _call(request, conversation_id, "staff_copilot_rewrite",
                           **body.model_dump())
    return await _call(request, conversation_id, "copilot_rewrite", hint=body.hint)


@router.post("/conversations/{conversation_id}/copilot/decide")
async def decide(conversation_id: OpaqueId, body: DecideInput, request: Request):
    if body.staff_id:
        return await _call(request, conversation_id, "staff_copilot_decide",
                           **body.model_dump())
    return await _call(request, conversation_id, "copilot_decide", approve=body.approve,
                       reason=body.reason, edits=body.edits)


@router.post("/conversations/{conversation_id}/copilot/revise")
async def revise(conversation_id: OpaqueId, body: ReviseInput, request: Request):
    return await _call(request, conversation_id, "copilot_revise", text=body.text, hint=body.hint)


@router.post("/conversations/{conversation_id}/copilot/check")
async def check(conversation_id: OpaqueId, body: CheckInput, request: Request):
    return await _call(request, conversation_id, "copilot_check", text=body.text)


@router.post("/conversations/{conversation_id}/copilot/send")
async def send(conversation_id: OpaqueId, body: SendInput, request: Request):
    return await _call(request, conversation_id, "copilot_send", text=body.text,
                       acknowledged=body.acknowledged, staff_id=body.staff_id)


@router.post("/conversations/{conversation_id}/copilot/discard")
async def discard(conversation_id: OpaqueId, request: Request, body: TurnInput | None = None):
    if body and body.staff_id:
        return await _call(request, conversation_id, "staff_copilot_discard", **body.model_dump())
    result = await _call(request, conversation_id, "copilot_discard_pending")
    return result if isinstance(result, JSONResponse) else {"discarded": True}


@router.get("/staff/copilot/stats")
async def stats(request: Request, limit: int = Query(default=500, ge=1, le=1000)):
    service = _service(request)
    rows = await service.copilot_feedback(None, limit=limit)
    return {"staff": service.copilot_stats(rows), "turns": len(rows)}
