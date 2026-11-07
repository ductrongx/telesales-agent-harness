"""Synchronous, privacy-safe transport for the contact-center UI."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from ecommerce_callcenter_agent.agent.contracts import AgentResponse


_SAFE_MESSAGES = {
    "backend_unavailable": "Dịch vụ chưa sẵn sàng.",
    "audio_pipeline_unavailable": "Xử lý âm thanh chưa khả dụng.",
    "validation_error": "Yêu cầu không hợp lệ.",
    "http_error": "Yêu cầu không thể được xử lý.",
    "internal_error": "Đã xảy ra lỗi nội bộ.",
    "turn_conflict": "Mã lượt đã được dùng với nội dung khác. Tạo lượt mới hoặc kiểm tra phiên.",
    "turn_timeout": "Agent hết thời gian xử lý. Lượt thất bại đã được ghi nhận; có thể gửi lượt mới.",
    "execution_error": "Agent không hoàn thành được lượt xử lý. Không có phản hồi thành công.",
    "backend_error": "Backend không xử lý được yêu cầu.",
    "backend_timeout": "Backend không phản hồi kịp thời.",
    "request_too_large": "Dữ liệu gửi vượt giới hạn dung lượng của API.",
    "upload_too_large": "Tệp vượt giới hạn dung lượng của API.",
}


@dataclass(frozen=True)
class ApiResult:
    status_code: int | None
    data: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    retryable: bool

    @property
    def ok(self) -> bool:
        return self.status_code is not None and 200 <= self.status_code < 300 and self.error_code is None


class ApiClient:
    def __init__(self, base_url: str, timeout: float) -> None:
        try:
            parsed = urlsplit(base_url)
            valid_url = (parsed.scheme in ("http", "https") and bool(parsed.hostname)
                         and parsed.username is None and parsed.password is None
                         and not parsed.query and not parsed.fragment)
            if parsed.port is not None and not 1 <= parsed.port <= 65535:
                valid_url = False
            numeric_timeout = float(timeout)
        except (TypeError, ValueError):
            valid_url, numeric_timeout = False, 0.0
        if not valid_url or not math.isfinite(numeric_timeout) or numeric_timeout <= 0:
            raise ValueError("Invalid API client configuration.")
        self._base_url = base_url.rstrip("/")
        self._timeout = min(numeric_timeout, 300.0)

    @staticmethod
    def _safe_message(code: str, fallback: str) -> str:
        return _SAFE_MESSAGES.get(code, fallback)

    def message(self, payload: dict) -> ApiResult:
        try:
            response = httpx.post(f"{self._base_url}/agent/message", json=payload,
                                  timeout=self._timeout, follow_redirects=False)
        except httpx.TimeoutException:
            return ApiResult(None, None, "request_timeout", "Hết thời gian chờ API. Có thể thử lại cùng lượt.", True)
        except (httpx.RequestError, httpx.InvalidURL):
            return ApiResult(None, None, "network_error", "Không kết nối được backend. Kiểm tra server và cấu hình API.", True)
        body = self._json_object(response)
        if body is not None:
            try:
                result = AgentResponse.model_validate(body)
            except (ValidationError, TypeError, ValueError):
                result = None
            if result is not None:
                data = result.model_dump(mode="json")
                if result.status == "failed":
                    code = result.error.code if result.error else "request_failed"
                    return ApiResult(response.status_code, data, code,
                                     self._safe_message(code, "Yêu cầu không thể hoàn thành."), False)
                if 200 <= response.status_code < 300:
                    return ApiResult(response.status_code, data, None, None, False)
                code = result.error.code if result.error else "http_error"
                fallback = "Yêu cầu không thể được xử lý." if response.status_code < 500 else "Đã xảy ra lỗi nội bộ."
                return ApiResult(response.status_code, None, code, self._safe_message(code, fallback),
                                 response.status_code >= 500 or response.status_code in (408, 429))
        if response.status_code < 200 or response.status_code >= 300:
            error = body.get("error") if body else None
            code = error.get("code") if isinstance(error, dict) else None
            if not isinstance(code, str):
                code = "http_error" if response.status_code < 500 else "internal_error"
            fallback = "Yêu cầu không thể được xử lý." if response.status_code < 500 else "Đã xảy ra lỗi nội bộ."
            return ApiResult(response.status_code, None, code, self._safe_message(code, fallback),
                             response.status_code >= 500 or response.status_code in (408, 429))
        return ApiResult(response.status_code, None, "malformed_response", "Phản hồi API không đúng contract.", False)

    def audio(self, data: bytes, filename: str, metadata: dict) -> ApiResult:
        try:
            response = httpx.post(
                f"{self._base_url}/perception/audio",
                files={"file": (filename, data, "application/octet-stream")},
                data={"metadata": json.dumps(metadata)},
                timeout=self._timeout, follow_redirects=False,
            )
        except httpx.TimeoutException:
            return ApiResult(None, None, "request_timeout", "Hết thời gian chờ xử lý tệp.", True)
        except (httpx.RequestError, httpx.InvalidURL):
            return ApiResult(None, None, "network_error", "Không kết nối được backend. Kiểm tra server và cấu hình API.", True)
        body = self._json_object(response)
        if response.status_code < 200 or response.status_code >= 300:
            error = body.get("error") if body else None
            code = error.get("code") if isinstance(error, dict) else None
            if not isinstance(code, str):
                code = "http_error" if response.status_code < 500 else "internal_error"
            fallback = "Yêu cầu không thể được xử lý." if response.status_code < 500 else "Dịch vụ chưa sẵn sàng."
            return ApiResult(response.status_code, None, code, self._safe_message(code, fallback),
                             response.status_code >= 500 or response.status_code in (408, 429))
        return ApiResult(response.status_code, None, "unsupported_response", "Chưa có contract kết quả audio được hỗ trợ.", False)

    @staticmethod
    def _json_object(response: httpx.Response) -> dict[str, Any] | None:
        try:
            body = response.json()
        except (ValueError, UnicodeDecodeError):
            return None
        return body if isinstance(body, dict) else None
