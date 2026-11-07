"""Audio upload admission; recognition is unavailable until issue #14 is delivered."""
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import field_validator

from ecommerce_callcenter_agent.agent.contracts import BusinessDate, Channel, ContractModel, NonBlankString
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id

router = APIRouter()


class AudioMetadata(ContractModel):
    session_id: NonBlankString
    turn_id: NonBlankString
    channel: Channel
    call_date: BusinessDate

    @field_validator("session_id", "turn_id")
    @classmethod
    def opaque_source_ids(cls, value: str) -> str:
        return safe_source_id(value)


@router.post(
    "/perception/audio",
    response_model=ErrorResponse,
    status_code=503,
    summary="Audio perception — unavailable pending pipeline #14",
    description=("Accepts multipart file and JSON metadata. No audio format is currently "
                 "enabled: local ASR/ITN and its output contract have not been delivered. "
                 "Does not run the agent, commerce tools or memory."),
    responses={413: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def post_audio(request: Request,
                     file: Annotated[UploadFile, File()],
                     metadata: Annotated[str, Form()]) -> ErrorResponse:
    try:
        # Closed envelope: metadata cannot grant owner/identity/state privileges.
        try:
            AudioMetadata.model_validate_json(metadata)
        except ValueError:
            raise ApiError(422, "validation_error", "Metadata audio không hợp lệ.") from None
        form = await request.form()
        if set(form) != {"file", "metadata"} or len(form.getlist("file")) != 1 or len(form.getlist("metadata")) != 1:
            raise ApiError(422, "validation_error", "Trường upload không hợp lệ.")
        if file.size is not None and file.size > request.app.state.settings.upload_max_bytes:
            raise ApiError(413, "upload_too_large", "File vượt giới hạn dung lượng.")
        # No path is constructed from file.filename, and no second temporary copy is made.
        # Refuse recognition rather than invent a backend contract or fake a transcript.
        raise ApiError(503, "audio_pipeline_unavailable",
                       "Pipeline ASR/ITN #14 chưa được bàn giao; chưa hỗ trợ nhận dạng audio.")
    finally:
        await file.close()
