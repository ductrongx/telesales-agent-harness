"""The language-model half of the simulator: wording, and two judgements.

``say`` turns a ``Reaction`` into one or two Vietnamese sentences in the persona's voice,
using BTC's persona prompt verbatim as the system prompt. It never decides anything: the
rule engine has already chosen what the customer answers, objects to or agrees with.

``analyze`` makes the two calls the trace row cannot: whether the agent's reply was off
topic (rule 6), and which outline questions the agent already answered unasked (spec §3).
It runs at temperature 0 so that, for a given agent reply, the judgement does not vary
with the seed.

Both fall back to deterministic text when the model fails, so a provider error degrades
the wording of a turn rather than ending the call with a fabricated outcome.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from ecommerce_callcenter_agent.simulator.rules import Reaction, TurnAnalysis

_log = logging.getLogger(__name__)

#: Spec: "khuyến nghị cùng model với agent, temperature 0.3, seed cố định".
DEFAULT_TEMPERATURE = 0.3

_LABELS = {
    "room_area_m2": "diện tích phòng (m²)", "budget_vnd": "ngân sách", "has_children": "nhà có trẻ nhỏ",
    "product_advised": "sản phẩm đã được tư vấn", "variant_sku": "phiên bản/size đã mua",
    "price_quoted_vnd": "giá đã được báo", "competitor_price_vnd": "giá bên đối thủ",
    "size": "size", "color": "màu", "payment": "cách thanh toán", "delivery_area": "địa chỉ / khu vực giao",
    "phone": "số điện thoại", "customer_name": "tên", "order_id": "mã đơn", "qty": "số lượng",
    "callback_time": "thời gian gọi lại", "blocker": "điều còn vướng", "promo_code": "mã khuyến mãi",
}

_RULES = (
    "Quy tắc bắt buộc:\n"
    "- Chỉ viết lời của khách cho lượt này, 1–2 câu, không ghi 'Khách:' và không đặt trong ngoặc kép.\n"
    "- Xưng hô: bạn xưng '{h}', gọi nhân viên là 'em'.\n"
    "- Chỉ dùng thông tin đã cho (thông tin đã biết + dàn ý). Không bịa thêm số liệu, sản phẩm, địa chỉ.\n"
    "- Làm đúng các việc được giao cho lượt này, không nói trước các ý khác trong dàn ý.\n"
    "- Không bao giờ nói mình là AI hay đang mô phỏng."
)


def _money(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 1000:
        return f"{int(value):,}".replace(",", ".") + "đ"
    return str(value)


def render_facts(facts: dict[str, Any], product_names: dict[str, str]) -> str:
    if not facts:
        return "(chưa có)"
    parts = []
    for key, value in facts.items():
        if isinstance(value, str) and value in product_names:
            value = product_names[value]
        elif isinstance(value, list):
            value = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, bool):
            value = "có" if value else "không"
        else:
            value = _money(value) if key.endswith("_vnd") else value
        parts.append(f"{_LABELS.get(key, key)}: {value}")
    return "; ".join(parts)


def directives(reaction: Reaction, *, honorific: str, product_names: dict[str, str]) -> list[str]:
    """The rule engine's decision, as instructions the persona model can follow."""
    h = honorific
    out: list[str] = []
    if reaction.still_there:
        return [f"Nhân viên im lặng / nói lạc đề hai lượt liền. Chỉ hỏi: '{h.capitalize()} hỏi mà, em còn đó không?'"]
    for answer in reaction.answers:
        label = _LABELS.get(answer.slot, answer.slot)
        if answer.value is None:
            out.append(f"Nhân viên hỏi về {label}. Bạn không có thông tin này: nếu dàn ý không nhắc tới thì "
                       f"trả lời '{h} không rõ', không được bịa.")
            continue
        value = answer.value
        if isinstance(value, str) and value in product_names:
            value = product_names[value]
        elif isinstance(value, bool):
            value = "có" if value else "không"
        elif answer.slot.endswith("_vnd"):
            value = _money(value)
        if answer.complain and not answer.earlier_call:
            # Said earlier in this very call: repeat those words, not the recorded fact,
            # which may be rounder or more exact than what the customer actually said.
            out.append(f"Nhân viên hỏi lại {label} mà bạn vừa nói trong cuộc gọi này. Nhắc lại đúng điều bạn "
                       f"đã nói ở trên, tỏ ra hơi khó chịu, kiểu '{h} vừa nói rồi mà'.")
            continue
        line = f"Trả lời nhân viên về {label}: {value}."
        if answer.complain:
            line += f" Bạn đã nói điều này ở cuộc trước nên tỏ ra hơi khó chịu, kiểu 'hôm trước {h} nói rồi mà'."
        out.append(line)
    if reaction.price_objection:
        p = reaction.price_objection
        if p["explained"]:
            out.append(f"Nhân viên báo giá {_money(p['quoted'])}, khác giá {_money(p['known'])} bạn biết, nhưng có "
                       "nêu lý do. Phản ứng ngắn rằng giá đã khác, rồi chấp nhận lý do.")
        elif p["higher"]:
            out.append(f"Nhân viên báo giá {_money(p['quoted'])}, cao hơn giá {_money(p['known'])} bạn đã được báo, "
                       f"mà không giải thích. Phản bác, ví dụ 'hôm trước em bảo {_money(p['known'])} mà?'. "
                       "KHÔNG đồng ý giá mới.")
        else:
            out.append(f"Nhân viên báo giá {_money(p['quoted'])}, khác giá {_money(p['known'])} bạn đã được báo. "
                       "Hỏi lại cho chắc, ví dụ 'ơ sao khác hôm trước vậy em?' hoặc 'chương trình gì vậy em?'.")
    elif reaction.price_blocked and (reaction.decline_offer or not reaction.say):
        out.append("Giá mới vẫn chưa được giải thích. Hỏi lại vì sao giá khác hôm trước; chưa đồng ý mua.")
    if reaction.accept_offer:
        out.append("Đồng ý với đề xuất của nhân viên (ví dụ 'ừ được em, làm cho chị nhé').")
    elif reaction.decline_offer and not reaction.price_blocked:
        out.append("Chưa đồng ý chốt đơn: nói ngắn rằng bạn còn cần cân nhắc / hỏi người nhà / để xem thêm, "
                   "đúng với tình huống của bạn. Không nói thêm ý nào khác trong dàn ý.")
    for item in reaction.say:
        out.append(f"Nói ý này trong dàn ý (diễn đạt lại theo giọng của bạn, giữ nguyên nội dung và số liệu): \"{item}\"")
    return out


def fallback_text(reaction: Reaction, *, honorific: str) -> str:
    """Deterministic wording when the model is unavailable."""
    parts = []
    if reaction.still_there:
        return "Em còn đó không?"
    for answer in reaction.answers:
        if answer.value is None:
            parts.append(f"{honorific.capitalize()} không rõ.")
        else:
            when = "Hôm trước" if answer.earlier_call else "Vừa nãy"
            prefix = f"{when} {honorific} nói rồi mà, " if answer.complain else ""
            parts.append(f"{prefix}{_money(answer.value)}.")
    if reaction.price_objection and not reaction.price_objection["explained"]:
        parts.append(f"Hôm trước em bảo {_money(reaction.price_objection['known'])} mà?")
    if reaction.accept_offer:
        parts.append("Ừ được em.")
    elif reaction.decline_offer:
        parts.append(f"Để {honorific} tính thêm đã.")
    parts += reaction.say
    return " ".join(parts) or "Ừ."


def _clean(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^(?:khách(?: hàng)?|customer)\s*:\s*", "", text, flags=re.IGNORECASE)
    return text.strip().strip('"“”').strip()


class CustomerSpeaker:
    def __init__(self, client: Any, *, model: str = "fast",
                 temperature: float = DEFAULT_TEMPERATURE) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature

    async def _complete(self, messages: list[dict], *, temperature: float, seed: int) -> str:
        response = await self.client.acompletion(
            model=self.model, messages=messages, temperature=temperature, seed=seed,
            # A deployment that ignores temperature/seed must not fail the call; the
            # rule engine, not sampling, is what keeps outcomes repeatable.
            drop_params=True)
        return response.choices[0].message.content or ""

    async def say(self, *, system_prompt: str, honorific: str, transcript: list[tuple[str, str]],
                  reaction: Reaction, product_names: dict[str, str], seed: int) -> str:
        todo = directives(reaction, honorific=honorific, product_names=product_names)
        history = "\n".join(f"{who}: {text}" for who, text in transcript[-12:]) or "(bắt đầu cuộc gọi)"
        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + _RULES.format(h=honorific)},
            {"role": "user", "content": f"Hội thoại đến giờ:\n{history}\n\nViệc của bạn ở lượt này:\n- "
                                        + "\n- ".join(todo) + "\n\nViết lời của khách:"},
        ]
        try:
            text = _clean(await self._complete(messages, temperature=self.temperature, seed=seed))
        except Exception:  # noqa: BLE001 - wording only; the decision is already made
            _log.warning("customer speaker failed; using fallback wording", exc_info=True)
            text = ""
        return text or fallback_text(reaction, honorific=honorific)

    async def analyze(self, *, customer_text: str, agent_text: str,
                      pending: dict[int, str], seed: int) -> TurnAnalysis:
        if not agent_text.strip():
            return TurnAnalysis(off_topic=False)
        items = "\n".join(f"{i}: {t}" for i, t in pending.items()) or "(không có)"
        prompt = (
            "Bạn chấm một lượt hội thoại tổng đài bán hàng. Trả về JSON duy nhất, không giải thích.\n\n"
            f"Khách vừa nói: {customer_text}\nNhân viên trả lời: {agent_text}\n\n"
            f"Các ý khách CHƯA nói (đánh số):\n{items}\n\n"
            "off_topic: true nếu câu trả lời của nhân viên không liên quan gì tới điều khách nói và cũng "
            "không phải câu hỏi/đề xuất hợp lý trong cuộc mua bán; false nếu có liên quan (kể cả trả lời "
            "chưa đầy đủ hoặc từ chối).\n"
            "already_answered: số thứ tự các ý là CÂU HỎI của khách mà nhân viên đã trả lời đầy đủ trong lượt "
            "này dù khách chưa hỏi. Không đưa vào các ý không phải câu hỏi.\n"
            'Định dạng: {"off_topic": false, "already_answered": []}'
        )
        try:
            raw = await self._complete([{"role": "user", "content": prompt}], temperature=0.0, seed=seed)
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            data = json.loads(match.group()) if match else {}
            answered = frozenset(int(i) for i in data.get("already_answered") or []
                                 if str(i).lstrip("-").isdigit() and int(i) in pending)
            return TurnAnalysis(off_topic=bool(data.get("off_topic")), already_answered=answered)
        except Exception:  # noqa: BLE001 - no judgement is better than a guessed one
            _log.warning("turn analysis failed; treating the reply as on topic", exc_info=True)
            return TurnAnalysis(off_topic=False)
