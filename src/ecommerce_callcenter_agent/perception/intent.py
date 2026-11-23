"""What the customer means this turn, read once by a classifier model (TypeSafe Jev).

Every decision that depends on what the customer *means* -- placing or changing an order
on their word, a transfer the playbook requires, a deferral, an objection, a customer
coming back about an earlier contact -- used to be read from word lists. The same intent
said another way, or typed without accents, slipped past them: on paraphrases of real
customer turns, the lists kept their reading 0-77% of the time. Meaning is read here, by a
model built for one decision per question; structure (money, dates, phones, SKUs) stays
with the rules that read it reliably.

One request per customer turn, all questions answered in parallel against the same small
state: the agent's last words and the customer's words, PII already replaced by tokens.
Each question asks one judgement, phrased from the shop's playbook, not from any test.

The reading is a probability per question. ``YES`` and ``NO`` follow the vendor's starting
thresholds; between them the answer is "not sure", and every consumer treats not sure as
the safe side (no order without a clear go-ahead, no forced transfer).
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.14.0"
#: A request answers in about 0.22 s (p95 0.24 s, max 0.39 s measured from here); past this
#: the turn goes on without a reading, on the safe side.
TIMEOUT_S = 0.6
#: Circuit breaker: after this many failures within the window, skip the classifier for a while
#: so turns do not each wait out a timeout against a service that is down.
BREAK_AFTER, BREAK_WINDOW_S, BREAK_FOR_S = 3, 30.0, 60.0
YES = 0.7
NO = 0.3

_NONE = "khong"
QUESTIONS: dict[str, dict[str, Any]] = {
    "acts_now": {
        "type": "noul",
        "instructions": (
            "Trong `khach_noi`, khách có bảo shop thực hiện NGAY một việc với đơn hàng (đặt, chốt, "
            "lên đơn, đổi hàng, trả hàng, sửa hay huỷ đơn), hoặc đồng ý khi `agent_vua_noi` mời "
            "làm việc đó không?"),
        "criteria": {
            "true": "Khách ra lệnh làm ngay, hoặc trả lời đồng ý lời mời làm ngay của nhân viên.",
            "false": ("Khách chỉ hỏi, hỏi điều kiện, kể một vấn đề, nêu nhu cầu, so sánh, trì hoãn, "
                      "từ chối, hoặc đồng ý một điều khác (xác nhận tên, địa chỉ, thông tin).")},
    },
    "asks_person": {
        "type": "noul",
        "instructions": (
            "Khách có muốn được nói chuyện với nhân viên / người thật / người phụ trách, hoặc đồng ý "
            "khi `agent_vua_noi` đề nghị chuyển cho nhân viên không?"),
        "criteria": {
            "true": "Khách xin gặp, xin chuyển, xin nối máy tới người, hoặc đồng ý được chuyển.",
            "false": "Khách không xin gặp người (kể cả khi chỉ nhắc tới nhân viên giao hàng, hay hỏi shop kiểm tra giúp)."},
    },
    "health": {
        "type": "noul",
        "instructions": (
            "Khách có hỏi về thuốc, bệnh, triệu chứng, tác dụng chữa trị hay hỗ trợ sức khoẻ, hoặc "
            "độ an toàn của sản phẩm cho trẻ nhỏ, trẻ sơ sinh, phụ nữ mang thai không?"),
        "criteria": {
            "true": "Có câu hỏi y tế, sức khoẻ, hoặc an toàn cho trẻ / thai phụ.",
            "false": "Không có (hỏi giá, thông số, tính năng, bảo hành, giao hàng...)."},
    },
    "order_topic": {
        "type": "choice",
        "instructions": "Trong `khach_noi`, khách đang nói gì về đơn hàng?",
        "criteria": {
            "dat_moi": "Muốn mua / đặt một đơn mới (kể cả đang hỏi để đặt).",
            "thay_doi": "Muốn đổi, trả, sửa, huỷ hay cập nhật một đơn đã đặt hoặc đã nhận.",
            "tinh_trang": "Hỏi tình trạng, thời gian giao của một đơn đã đặt.",
            _NONE: "Không nói về đơn hàng.",
        },
    },
    "callback_agreed": {
        "type": "noul",
        "instructions": (
            "Trong `khach_noi`, khách có đề nghị hoặc đồng ý để shop gọi lại (liên hệ lại) vào một "
            "thời điểm khách đã nêu hoặc `agent_vua_noi` đã đề xuất không?"),
        "criteria": {
            "true": "Khách chốt một lần gọi lại: tự nêu lúc nào, hoặc đồng ý giờ nhân viên đề xuất.",
            "false": ("Khách chỉ hỏi có gọi lại được không, nói sẽ tự gọi, hẹn chung chung không có "
                      "giờ, hoặc không nói về việc gọi lại.")},
    },
    "repeat_unresolved": {
        "type": "noul",
        "instructions": (
            "Khách có phàn nàn rằng mình đã liên hệ shop nhiều lần (hoặc đã được hứa) mà việc vẫn "
            "chưa được giải quyết không?"),
    },
    "revokes": {
        "type": "noul",
        "instructions": (
            "Khách có rút lại ý định mua / đặt, không lấy nữa, hoặc từ chối sản phẩm đang được tư vấn "
            "không?"),
    },
    "deferral": {
        "type": "choice",
        "instructions": "Khách có hoãn quyết định mua không, và vì sao?",
        "criteria": {
            "hoi_nguoi_nha": "Hoãn để hỏi ý kiến người nhà (vợ, chồng, bố mẹ, gia đình).",
            "can_nhac": "Hoãn để tự cân nhắc, tính toán, xem thêm, để sau, sẽ gọi lại.",
            _NONE: "Không hoãn quyết định.",
        },
    },
    "objection": {
        "type": "choice",
        "instructions": "Khách có phản đối về giá không?",
        "criteria": {
            "doi_thu": "So với giá nơi khác / đối thủ rẻ hơn.",
            "phan_doi_gia": "Chê đắt, xin giảm giá, hỏi bớt, đòi bù thêm.",
            _NONE: "Không phản đối về giá (chỉ hỏi giá hay nói ngân sách thì không phải phản đối).",
        },
    },
    "returning": {
        "type": "noul",
        "instructions": (
            "Khách có nhắc tới một lần liên hệ, cuộc gọi, tin nhắn hay đơn hàng trước đó với shop "
            "không?"),
    },
    "closing": {
        "type": "noul",
        "instructions": "Khách có đang chào, cảm ơn để kết thúc cuộc trò chuyện không?",
    },
    "asks": {
        "type": "noul",
        "instructions": "Khách có đang hỏi một câu và chờ shop trả lời không?",
    },
}

_client = None


def _http():
    global _client
    if _client is None:
        import httpx

        _client = httpx.AsyncClient(timeout=TIMEOUT_S)
    return _client


_failures: list[float] = []
_open_until = 0.0


def _broken(now: float) -> bool:
    return now < _open_until


def _record_failure(now: float) -> None:
    global _open_until
    _failures[:] = [t for t in _failures if now - t < BREAK_WINDOW_S] + [now]
    if len(_failures) >= BREAK_AFTER:
        _open_until = now + BREAK_FOR_S
        _failures.clear()
        logger.warning("intent classifier unavailable: skipped for %.0f s", BREAK_FOR_S)


_warmed = False


async def warm_up() -> None:
    """Open the connection (TLS) before the first customer turn pays for it, once per process.

    Never raises: warming is best effort.
    """
    global _warmed
    key = os.environ.get("TYPESAFE_API_KEY")
    if not key or _warmed:
        return
    _warmed = True
    try:
        await _http().get(URL.replace("/systemone", "/models"),
                          headers={"Authorization": f"Bearer {key}"}, timeout=3.0)
    except Exception as error:  # noqa: BLE001 - warming is best effort
        logger.info("intent warm-up failed: %s", type(error).__name__)


def _parse(answers: dict) -> dict[str, Any]:
    reading: dict[str, Any] = {}
    for name, spec in QUESTIONS.items():
        answer = answers.get(name) or {}
        if spec["type"] == "noul":
            reading[name] = float(answer.get("noul", 0.0))
        else:
            choice = answer.get("choice", _NONE)
            # A choice the model is not sure of is not acted on.
            if float(answer.get("confidence", 0.0)) < 0.5:
                choice = _NONE
            reading[name] = None if choice == _NONE else choice
    return reading


def configured() -> bool:
    """Whether a classifier is set up for this process (a key is present)."""
    return bool(os.environ.get("TYPESAFE_API_KEY"))


async def read_intent(previous_agent: str, customer: str) -> dict[str, Any] | None:
    """The reading of one customer turn, or None when it could not be read."""
    key = os.environ.get("TYPESAFE_API_KEY")
    if not key or not (customer or "").strip():
        return None
    from ecommerce_callcenter_agent.agent import timeline

    began = time.perf_counter()
    if _broken(began):
        timeline.record("intent", began=began, ok=False, skipped="circuit_open")
        return None
    try:
        response = await _http().post(URL, headers={"Authorization": f"Bearer {key}"}, json={
            "model": MODEL,
            "state": {"agent_vua_noi": previous_agent or "", "khach_noi": customer},
            "questions": QUESTIONS})
        response.raise_for_status()
        reading = _parse(response.json().get("answers") or {})
    except Exception as error:  # noqa: BLE001 - the turn goes on without a reading
        logger.warning("intent reading failed: %s", type(error).__name__)
        timeline.record("intent", began=began, ok=False)
        _record_failure(time.perf_counter())
        return None
    timeline.record("intent", began=began, ok=True)
    return reading


#: A reader that needs no network, for environments without the classifier: the unit tests
#: register one (tests/intent_fixture.py). Production never does, so a turn that was not
#: read stays unread and every consumer takes the safe side.
_offline_reader = None


def set_offline_reader(reader) -> None:
    """Register ``reader(previous_agent, customer) -> reading`` (or None to remove it)."""
    global _offline_reader
    _offline_reader = reader


def _previous_agent_text(messages: list, before: int) -> str:
    from langchain_core.messages import AIMessage

    for message in reversed(messages[:before]):
        if isinstance(message, AIMessage) and not message.tool_calls \
                and isinstance(message.content, str) and message.content.strip():
            return message.content
    return ""


def reading_at(state: dict, index: int) -> dict[str, Any] | None:
    """The reading of the customer message at ``index`` in ``state["messages"]``, if any."""
    messages = list(state.get("messages") or [])
    message = messages[index]
    turn_id = (getattr(message, "additional_kwargs", None) or {}).get("turn_id")
    intents = state.get("intents") or {}
    if turn_id is not None and turn_id in intents:
        return intents[turn_id]
    if _offline_reader is None:
        return None
    text = (message.additional_kwargs or {}).get("canonical") or message.content
    if not isinstance(text, str) or not text.strip():
        return None
    return _offline_reader(_previous_agent_text(messages, index), text)


def reading_for_turn(state: dict, turn_id: str | None = None) -> dict[str, Any] | None:
    """This turn's reading (or another turn's of this call), if one was made."""
    from langchain_core.messages import HumanMessage

    turn_id = turn_id or state.get("turn_id")
    intents = state.get("intents") or {}
    if turn_id in intents:
        return intents[turn_id]
    messages = list(state.get("messages") or [])
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, HumanMessage) \
                and message.additional_kwargs.get("turn_id") == turn_id:
            return reading_at(state, index)
    if turn_id == state.get("turn_id"):
        # Messages without turn ids (built by hand): the current turn is the last customer one.
        for index in range(len(messages) - 1, -1, -1):
            if isinstance(messages[index], HumanMessage):
                return reading_at(state, index)
    return None
