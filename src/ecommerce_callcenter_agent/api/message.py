"""HTTP endpoint for a complete agent message turn."""
from __future__ import annotations


from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import ConfigDict, field_validator

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, AgentResponse
from ecommerce_callcenter_agent.api.dependencies import get_services
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.api.services import Services

router = APIRouter()


class _RequestBody(AgentRequest):
    """HTTP-only checks for fields echoed in the response envelope."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("session_id", "turn_id")
    @classmethod
    def opaque_ids_only(cls, value: str) -> str:
        from ecommerce_callcenter_agent.guardrails.pii import safe_source_id

        safe_source_id(value)
        return value

@router.post(
    "/agent/message",
    response_model=AgentResponse,
    responses={
        409: {"model": AgentResponse},
        502: {"model": AgentResponse | ErrorResponse},
        504: {"model": AgentResponse | ErrorResponse},
        503: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
    },
)
async def post_message(
    request: _RequestBody,
    services: Services = Depends(get_services),
) -> AgentResponse | JSONResponse:
    if services.chat is not None and services.chat.manages(request.session_id):
        raise ApiError(409, "managed_conversation_requires_chat_api",
                       "Dùng API conversation để lưu hội thoại và điều phối người phụ trách.")
    try:
        result = await services.runtime.run(AgentRequest.model_validate(request.model_dump()))
    except ConnectionError:
        raise ApiError(503, "backend_unavailable", "Dịch vụ chưa sẵn sàng.") from None
    except TimeoutError:
        raise ApiError(504, "backend_timeout", "Dịch vụ không phản hồi kịp thời.") from None
    except Exception:
        raise ApiError(502, "backend_error", "Không thể xử lý yêu cầu lúc này.") from None

    if result.status in ("completed", "staff_owned"):
        return result
    if result.status == "failed":
        code = result.error.code if result.error else "execution_error"
        if code == "turn_conflict":
            return JSONResponse(status_code=409, content=result.model_dump(mode="json"))
        if code == "turn_timeout":
            return JSONResponse(status_code=504, content=result.model_dump(mode="json"))
        return JSONResponse(status_code=502, content=result.model_dump(mode="json"))
