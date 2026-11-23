"""Offline recording upload; recognition and perception never execute sales tools."""
import asyncio
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile

from ecommerce_callcenter_agent.api.dependencies import get_services
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata, AudioResponse
from ecommerce_callcenter_agent.audio.recognition import RecognitionError
from ecommerce_callcenter_agent.audio.service import AudioBusyError

router = APIRouter()

_DESCRIPTION = ("Accepts one multipart audio file and JSON metadata (recording_id, channel, "
                "call_date). Returns PII-safe transcript, diarized turns, observed entities "
                "from batched extraction, and measured timing. Does not run the sales graph, "
                "commerce tools or memory. Speaker IDs do not establish customer/staff roles. "
                "Raw local evaluation predictions are not exposed over HTTP.")
_ERRORS = {status: {"model": ErrorResponse} for status in (413, 422, 502, 503, 504)}


@router.post(
    "/audio/recordings",
    response_model=AudioResponse,
    summary="Offline recording: local ASR and audio extraction",
    description=_DESCRIPTION,
    responses=_ERRORS,
)
async def post_recording(request: Request,
                         file: Annotated[UploadFile, File()],
                         metadata: Annotated[str, Form()]) -> AudioResponse:
    return await _process_upload(request, file, metadata)


@router.post(
    "/perception/audio",
    response_model=AudioResponse,
    deprecated=True,
    summary="Deprecated alias of POST /audio/recordings",
    description=_DESCRIPTION,
    responses=_ERRORS,
)
async def post_audio(request: Request,
                     file: Annotated[UploadFile, File()],
                     metadata: Annotated[str, Form()]) -> AudioResponse:
    return await _process_upload(request, file, metadata)


async def _process_upload(request: Request, file: UploadFile, metadata: str) -> AudioResponse:
    try:
        try:
            source = AudioMetadata.model_validate_json(metadata)
        except ValueError:
            raise ApiError(422, "validation_error", "Metadata audio không hợp lệ.") from None
        form = await request.form()
        if set(form) != {"file", "metadata"} or len(form.getlist("file")) != 1 or len(form.getlist("metadata")) != 1:
            raise ApiError(422, "validation_error", "Trường upload không hợp lệ.")
        if file.size is not None and file.size > request.app.state.settings.upload_max_bytes:
            raise ApiError(413, "upload_too_large", "File vượt giới hạn dung lượng.")
        pipeline = get_services(request).audio
        if pipeline is None:
            raise ApiError(503, "audio_pipeline_unavailable", "Dịch vụ xử lý audio chưa sẵn sàng.")
        try:
            async with asyncio.timeout(request.app.state.settings.audio_timeout):
                result = await pipeline.process(file.file, source)
            return result.response
        except AudioBusyError:
            raise ApiError(503, "audio_busy", "Hàng đợi xử lý audio đã đầy; hãy thử lại sau.") from None
        except RecognitionError as error:
            failures = {
                "invalid_audio": (422, "File hỏng hoặc không chứa audio hợp lệ."),
                "audio_too_long": (413, "Audio vượt giới hạn thời lượng."),
                "no_speech": (422, "Không nhận dạng được lời nói trong audio."),
                "asr_unavailable": (503, "Model ASR local chưa sẵn sàng hoặc nhận dạng thất bại."),
                "diarization_unavailable": (
                    503, "Diarization chưa sẵn sàng. Cài extra và chạy scripts/download_diarization_models.py."),
                "diarization_failed": (503, "Không thể phân tách người nói trong audio."),
                "alignment_failed": (503, "Không thể căn chỉnh transcript với người nói."),
            }
            status, message = failures.get(error.code, (503, "Không thể nhận dạng audio."))
            raise ApiError(status, error.code, message) from None
        except TimeoutError:
            raise ApiError(504, "audio_timeout", "Xử lý audio vượt thời gian cho phép.") from None
        except Exception:
            raise ApiError(502, "audio_processing_failed", "Không thể hoàn tất xử lý transcript hoặc trích xuất.") from None
    finally:
        await file.close()
