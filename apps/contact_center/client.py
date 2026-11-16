"""HTTP-only transport for operational chat; provider diagnostics never reach the UI."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from ecommerce_callcenter_agent.guardrails.pii import safe_source_id
from ecommerce_callcenter_agent.audio.contracts import AudioResponse


_SAFE_MESSAGES = {
    "improvement_not_configured": "Backend chưa cấu hình kho proposal C5.",
    "c5_demo_disabled": "Backend chưa bật chạy scene C5 demo.",
    "c5_demo_running": "Một scene C5 demo đang chạy.",
    "c5_demo_failed": "C5 demo chưa hoàn tất; xem artifact run trên backend.",
    "proposal_not_found": "Không tìm thấy proposal.",
    "proposal_review_conflict": "Proposal đã được xử lý ở nơi khác. Tải lại danh sách rồi thử lại.",
    "backend_unavailable": "Dịch vụ chưa sẵn sàng.",
    "chat_not_configured": "Backend chưa bật lưu hội thoại. Cấu hình API_CHAT_DB rồi khởi động lại backend.",
    "audio_pipeline_unavailable": "Xử lý âm thanh chưa khả dụng.",
    "validation_error": "Thông tin chưa hợp lệ. Kiểm tra nội dung và thông tin phiên.",
    "internal_error": "Đã xảy ra lỗi nội bộ. Không có kết quả thành công để hiển thị.",
    "message_conflict": "Mã tin nhắn đã được dùng với nội dung khác.",
    "conversation_closed": "Phiên đã kết thúc. Hãy bắt đầu cuộc tư vấn mới.",
    "conversation_not_found": "Không tìm thấy phiên này. Phiên có thể thuộc một backend khác.",
    "handoff_not_found": "Không tìm thấy yêu cầu bàn giao.",
    "handoff_already_assigned": "Một nhân viên khác đã nhận phiên này. Danh sách sẽ được cập nhật.",
    "staff_not_assigned": "Bạn chưa được phân công phiên này. Hãy nhận phiên trước khi gửi tin.",
    "handoff_conflict": "Trạng thái bàn giao đã thay đổi. Vui lòng tải lại phiên.",
    "invalid_handoff_state": "Dữ liệu bàn giao chưa hợp lệ; chưa thể xác nhận chuyển nhân viên.",
    "turn_timeout": "Trợ lý chưa hoàn thành lượt này trong thời gian cho phép.",
    "execution_error": "Trợ lý chưa hoàn thành lượt này. Tin khách vẫn được lưu.",
    "backend_error": "Chưa xử lý được yêu cầu. Không coi đây là kết quả thành công.",
    "runtime_session_unavailable": "Backend đã khởi động lại và mất ngữ cảnh AI của phiên. Kết thúc phiên này và tạo phiên mới.",
    "turn_interrupted": "Lượt xử lý đã bị gián đoạn. Không tự chạy lại giao dịch.",
    "request_too_large": "Dữ liệu vượt giới hạn dung lượng của API.",
    "upload_too_large": "Tệp vượt giới hạn dung lượng của API.",
    "invalid_audio": "File hỏng hoặc không có luồng âm thanh hợp lệ.",
    "audio_too_long": "Audio vượt giới hạn thời lượng của backend.",
    "no_speech": "Không nhận dạng được lời nói trong audio.",
    "asr_unavailable": "Model ASR local chưa sẵn sàng; kiểm tra cài đặt và model.",
    "audio_processing_failed": "Không hoàn tất được xử lý transcript hoặc trích xuất.",
    "audio_timeout": "Xử lý audio vượt thời gian cho phép.",
}
_RECEIPT_STATUSES = {"processing", "completed", "queued", "staff_owned", "closed", "failed", "interrupted"}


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
            valid = (parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                     and parsed.username is None and parsed.password is None
                     and not parsed.query and not parsed.fragment)
            if parsed.port is not None and not 1 <= parsed.port <= 65535:
                valid = False
            numeric_timeout = float(timeout)
        except (TypeError, ValueError):
            valid, numeric_timeout = False, 0
        if not valid or not math.isfinite(numeric_timeout) or numeric_timeout <= 0:
            raise ValueError("Invalid UI API configuration")
        self._base_url = base_url.rstrip("/")
        self._timeout = numeric_timeout

    @staticmethod
    def _id(value: str) -> str:
        safe_source_id(value)
        return quote(value, safe="")

    @staticmethod
    def _malformed(status_code):
        return ApiResult(status_code, None, "malformed_response",
                         "Phản hồi chưa đúng dữ liệu của phiên. Không tự gửi lại bằng mã tin mới.", True)

    def _request(self, method: str, path: str, **kwargs) -> ApiResult:
        try:
            response = httpx.request(method, self._base_url + path, timeout=self._timeout,
                                     follow_redirects=False, **kwargs)
        except httpx.TimeoutException:
            return ApiResult(None, None, "request_timeout",
                             "Hết thời gian chờ. Kiểm tra lại cùng tin để tránh tạo giao dịch trùng.", True)
        except (httpx.RequestError, httpx.InvalidURL):
            return ApiResult(None, None, "network_error",
                             "Mất kết nối backend. Lịch sử đã tải và tin đang soạn được giữ lại.", True)
        try:
            body = response.json()
        except (ValueError, UnicodeDecodeError):
            return self._malformed(response.status_code)
        if not isinstance(body, dict):
            return self._malformed(response.status_code)
        if not 200 <= response.status_code < 300:
            error = body.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            if not isinstance(code, str):
                code = "http_error"
            message = _SAFE_MESSAGES.get(code, "Không thể hoàn thành yêu cầu lúc này.")
            # Keep valid failed receipts so callers can distinguish a definitive failure
            # from a network timeout. Never use the server's free-form error message.
            receipt = body if body.get("status") in _RECEIPT_STATUSES and isinstance(body.get("message"), dict) else None
            return ApiResult(response.status_code, receipt, code, message,
                             receipt is None and (response.status_code >= 500 or response.status_code in {408, 429}))
        return ApiResult(response.status_code, body, None, None, False)

    def create_conversation(self, *, channel, call_date, identifiers) -> ApiResult:
        result = self._request("POST", "/conversations", json={
            "channel": channel, "call_date": call_date, "identifiers": identifiers})
        if result.ok and not isinstance(result.data.get("conversation"), dict):
            return self._malformed(result.status_code)
        return result

    def get_conversation(self, conversation_id) -> ApiResult:
        result = self._request("GET", f"/conversations/{self._id(conversation_id)}")
        if result.ok and result.data.get("id") != conversation_id:
            return self._malformed(result.status_code)
        return result

    def list_conversations(self, *, owner_type=None, status=None, staff_id=None,
                           before_id=None, limit=50) -> ApiResult:
        params = {key: value for key, value in {
            "owner_type": owner_type, "status": status, "staff_id": staff_id,
            "before_id": before_id, "limit": limit}.items() if value is not None}
        result = self._request("GET", "/conversations", params=params)
        if result.ok and not isinstance(result.data.get("conversations"), list):
            return self._malformed(result.status_code)
        return result

    def messages(self, conversation_id, *, after_sequence=0, limit=100) -> ApiResult:
        result = self._request("GET", f"/conversations/{self._id(conversation_id)}/messages",
                               params={"after_sequence": after_sequence, "limit": limit})
        if result.ok:
            rows = result.data.get("messages")
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or row.get("conversation_id") != conversation_id
                or not isinstance(row.get("sequence"), int) or isinstance(row.get("sequence"), bool)
                or not isinstance(row.get("id"), str) or not isinstance(row.get("content"), str)
                or row.get("sender_type") not in {"customer", "agent", "staff"} for row in rows
            ):
                return self._malformed(result.status_code)
        return result

    def _send(self, path, conversation_id, payload) -> ApiResult:
        result = self._request("POST", path, json=payload)
        if result.data is not None:
            body = result.data
            message = body.get("message")
            reply = body.get("agent_message")
            status = body.get("status")
            consistent_http = (result.status_code == 502 if status == "failed" else
                               result.status_code == 409 if status == "interrupted" else
                               result.status_code == 202 if status == "processing" else result.ok)
            valid = (consistent_http and status in _RECEIPT_STATUSES and isinstance(message, dict)
                     and isinstance(message.get("id"), str) and isinstance(message.get("sequence"), int)
                     and isinstance(message.get("content"), str)
                     and message.get("conversation_id") == conversation_id
                     and message.get("client_message_id") == payload.get("client_message_id"))
            if reply is not None:
                valid = (valid and status == "completed" and isinstance(reply, dict)
                         and isinstance(reply.get("id"), str) and isinstance(reply.get("sequence"), int)
                         and isinstance(reply.get("content"), str)
                         and reply.get("conversation_id") == conversation_id
                         and reply.get("in_reply_to") == message.get("id"))
            if not valid:
                return self._malformed(result.status_code)
        return result

    def send_customer(self, conversation_id, payload) -> ApiResult:
        return self._send(f"/conversations/{self._id(conversation_id)}/messages", conversation_id, payload)

    def send_staff(self, conversation_id, staff_id, payload) -> ApiResult:
        return self._send(f"/staff/conversations/{self._id(conversation_id)}/messages",
                          conversation_id, {**payload, "staff_id": staff_id})

    def staff_context(self, conversation_id) -> ApiResult:
        result = self._request("GET", f"/staff/conversations/{self._id(conversation_id)}/context")
        if result.ok and (not isinstance(result.data.get("conversation"), dict)
                          or result.data["conversation"].get("id") != conversation_id):
            return self._malformed(result.status_code)
        return result

    def list_handoffs(self, *, status="queued", staff_id=None, after=0, limit=50) -> ApiResult:
        params = {"status": status, "after": after, "limit": limit}
        if staff_id is not None:
            params["staff_id"] = staff_id
        result = self._request("GET", "/staff/handoffs", params=params)
        if result.ok and not isinstance(result.data.get("handoffs"), list):
            return self._malformed(result.status_code)
        return result

    def get_handoff(self, handoff_id) -> ApiResult:
        return self._request("GET", f"/staff/handoffs/{self._id(handoff_id)}")

    def accept_handoff(self, handoff_id, staff_id) -> ApiResult:
        return self._request("POST", f"/staff/handoffs/{self._id(handoff_id)}/accept", json={"staff_id": staff_id})

    def close_conversation(self, conversation_id) -> ApiResult:
        return self._request("POST", f"/conversations/{self._id(conversation_id)}/close", json={})

    def c5_demo_status(self) -> ApiResult:
        result = self._request("GET", "/improvement/status")
        if result.ok and (not isinstance(result.data.get("scene_turns"), list)
                          or not isinstance(result.data.get("demo_enabled"), bool)):
            return self._malformed(result.status_code)
        return result

    def run_c5_demo(self) -> ApiResult:
        result = self._request("POST", "/improvement/c5-demo", json={})
        if result.ok and (not isinstance(result.data.get("orders"), list)
                          or not isinstance(result.data.get("proposal_ids"), list)
                          or not isinstance(result.data.get("run_id"), str)):
            return self._malformed(result.status_code)
        return result

    def improvement_proposals(self, *, status=None) -> ApiResult:
        params = {"status": status} if status is not None else None
        result = self._request("GET", "/improvement/proposals", params=params)
        if result.ok and not isinstance(result.data.get("proposals"), list):
            return self._malformed(result.status_code)
        return result

    def improvement_proposal(self, proposal_id) -> ApiResult:
        result = self._request("GET", f"/improvement/proposals/{self._id(proposal_id)}")
        if result.ok and not isinstance(result.data.get("proposal"), dict):
            return self._malformed(result.status_code)
        return result

    def review_proposal(self, proposal_id, *, decision, reviewer_id, reason) -> ApiResult:
        result = self._request("POST", f"/improvement/proposals/{self._id(proposal_id)}/review",
                               json={"decision": decision, "reviewer_id": reviewer_id,
                                     "reason": reason})
        if result.ok and not isinstance(result.data.get("proposal"), dict):
            return self._malformed(result.status_code)
        return result

    def audio(self, data: bytes, filename: str, metadata: dict) -> ApiResult:
        result = self._request("POST", "/perception/audio",
                               files={"file": (filename, data, "application/octet-stream")},
                               data={"metadata": json.dumps(metadata)})
        if result.ok:
            try:
                AudioResponse.model_validate(result.data)
            except ValueError:
                return self._malformed(result.status_code)
        return result
