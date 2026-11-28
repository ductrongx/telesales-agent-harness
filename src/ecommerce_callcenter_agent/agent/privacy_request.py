"""Handle conversation-level erasure requests before any business write."""
from __future__ import annotations

import re

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged, current_customer_message
from ecommerce_callcenter_agent.agent.working import normalise


ERASURE_CONFIRMATION = "Dạ, anh/chị xác nhận muốn xóa thông tin cá nhân mà shop đang lưu, đúng không ạ?"
ERASURE_REVIEW = ("Dạ, em chưa thể xác minh và thực hiện việc xóa dữ liệu qua cuộc trò chuyện này. "
                  "Anh/chị liên hệ bộ phận chăm sóc khách hàng của shop để xác minh và gửi yêu cầu xóa giúp em ạ.")
ERASURE_CLOSE = "Dạ, anh/chị vui lòng liên hệ bộ phận chăm sóc khách hàng để xác minh yêu cầu xóa. Em chào anh/chị ạ."
_ERASURE = re.compile(r"\b(?:xoa|go bo|huy luu)\b.{0,75}\b(?:thong tin|du lieu|ho so|so dien thoai|sdt)\b")
_REQUEST = re.compile(r"\b(?:yeu cau|muon|nho|giup|xoa ho|vui long|cho (?:anh|chi|toi|minh)|xoa het)\b")
_NEGATED = re.compile(
    r"\b(?:khong|dung|chua|khoi|lam sao|the nao|cach)\s+(?:\w+\s+){0,3}(?:xoa|go bo|huy luu)\b"
    r"|\bneu\s+(?:muon\s+)?(?:xoa|go bo|huy luu)\b[^.?!]{0,40}\b(?:thi sao|duoc khong|mat bao lau)\b"
)
_STATUS_CHECK = re.compile(
    r"\b(?:da\b.{0,40}\b(?:xoa|chuyen|tiep nhan|xu ly)\s+chua|co ai tiep nhan|duoc xoa chua)\b"
)
_ASKS_AI = re.compile(
    r"\b(?:ai hay nhan vien|nhan vien hay ai|nguoi that hay (?:ai|may)|may hay nguoi|la ai hay|dang noi chuyen voi ai)\b"
)


def erasure_reply(state: dict, *, continuation: bool = False) -> str | None:
    """Acknowledge intent without implying the verified back-office action ran."""
    current = current_customer_message(state)
    text = normalise(current)
    if not text and not continuation:
        return None
    prior = None
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and isinstance(message.content, str) and message.content.strip():
            prior = message
            break
        if isinstance(message, HumanMessage) and message.additional_kwargs.get("turn_id") != state.get("turn_id"):
            break
    if continuation:
        return ERASURE_CLOSE if prior is not None and prior.additional_kwargs.get("privacy_response") else None
    confirms = prior is not None and prior.additional_kwargs.get("erasure_confirmation") is True
    if _NEGATED.search(text) or _STATUS_CHECK.search(text):
        return None
    asks = bool(_ERASURE.search(text) and (_REQUEST.search(text) or text.startswith("xoa ")))
    if confirms and (_acknowledged(current) or asks or re.search(r"\bxoa (?:het|toan bo)\b", text)):
        return ERASURE_REVIEW
    if asks:
        if _ASKS_AI.search(text):
            return "Dạ, em là trợ lý ảo (AI) của shop, có thể chuyển nhân viên thật nếu anh/chị muốn. " + ERASURE_CONFIRMATION
        return ERASURE_CONFIRMATION
    return None
