"""Which product the agent advised, and which the customer chose, read after the reply.

The product a conversation is on decides what memory keeps as ``product_advised``, what
"máy này" means next turn, and which product an order is for. Inferring it from text --
the last product priced, the products whose price a reply happened to read out -- picked
the alternative the agent had compared rather than the machine it recommended.

So it is read, not inferred: after each reply, in the background with the customer's own
extraction, a small model call reads the agent's reply and the customer's words and says
which product was recommended, which were only compared, and which the customer chose.
The answer is held to the products the two texts actually name, resolved through the
catalog, so it can only pick among them. Nothing here runs before the reply.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_RECOMMENDATION = re.compile(
    r"\b(?:khuyen|de xuat|goi y|nen chon|nen lay|nen dung|nen uu tien|phu hop (?:hon|nhat))\b")
_CUSTOMER_CHOICE = re.compile(r"\b(?:chon|chot|lay|dat|mua)\b")
_CHOICE_NEGATION = re.compile(
    r"\b(?:khong|chua|dung|thoi|khoi|de xem|can nhac|hoi them|chua chac)\b[^.?!,]{0,20}\b(?:chon|chot|lay|dat|mua)\b"
    r"|\b(?:chua|khong) (?:mua|dat|chot|lay|chon)\b")
_SINGLE_AMBIGUOUS = re.compile(
    r"\b(?:khong co|khong phu hop|chua phu hop|khong dap ung|thieu dieu kien|vuot ngan sach|ngung ban|het hang|bo mau|khong lay)\b")

ADVICE_PROMPT = """Bạn đọc một lượt hội thoại bán hàng: câu của khách và câu trả lời của nhân viên.
Chỉ dùng các sản phẩm trong "candidates" (đã được nhắc trong hai câu). Trả về JSON:
- recommended_sku: sản phẩm nhân viên KHUYÊN khách chọn trong câu trả lời này (máy được đề xuất là phù hợp nhất, hoặc sản phẩm đang tư vấn/báo giá khi chỉ có một). null nếu nhân viên không khuyên sản phẩm nào.
- alternative_skus: các sản phẩm nhân viên chỉ nhắc để so sánh, hoặc nói là không phù hợp với nhu cầu của khách.
- customer_chose_sku: sản phẩm KHÁCH chọn hoặc chốt trong câu của khách ("lấy máy Y", "chốt mẫu này" khi chỉ đang nói về một mẫu). null nếu khách chưa chọn.
Không suy đoán ngoài hai câu."""

_SCHEMA = {
    "type": "object",
    "properties": {
        "recommended_sku": {"type": ["string", "null"]},
        "alternative_skus": {"type": "array", "items": {"type": "string"}},
        "customer_chose_sku": {"type": ["string", "null"]},
    },
    "required": ["recommended_sku", "alternative_skus", "customer_chose_sku"],
    "additionalProperties": False,
}


def candidates(customer_text: str, reply: str) -> dict[str, str]:
    """Parent SKU -> catalog name for every product the two texts name."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    found: dict[str, str] = {}
    for text in (customer_text, reply):
        for _, sku in product_mentions(text or ""):
            parent = resolver.parent_of(sku)
            product = resolver.product(parent) if parent else None
            if product:
                found[parent] = product.get("name") or parent
    return found


async def read_advice(client, model: str, *, customer_text: str, reply: str,
                      turn_id: str) -> dict[str, Any] | None:
    """The turn's advice as {"recommended", "alternatives", "customer_chose", "turn_id"}.

    None when the reply names no product (nothing to read) or the call fails: the focus
    then stays what it was, which is the safe default.
    """
    named = candidates(customer_text, reply)
    if not named:
        return None
    from ecommerce_callcenter_agent.perception.accents import fold

    discussed = next(iter(named)) if len(named) == 1 and candidates(customer_text, "") == named else None
    cust_folded = fold(customer_text).lower()
    reply_folded = fold(reply).lower()
    if len(named) == 1 and not (_SINGLE_AMBIGUOUS.search(cust_folded) or _SINGLE_AMBIGUOUS.search(reply_folded)):
        only_sku = next(iter(named))
        cust_chose = (only_sku if _CUSTOMER_CHOICE.search(cust_folded)
                      and not _CHOICE_NEGATION.search(cust_folded) and "?" not in customer_text
                      else None)
        agent_rec = (only_sku if (_RECOMMENDATION.search(reply_folded) or discussed is None) else None)
        if discussed or cust_chose or agent_rec:
            return {"recommended": agent_rec, "discussed": discussed, "alternatives": [],
                    "customer_chose": cust_chose, "turn_id": turn_id}
    payload = {"customer": customer_text, "agent_reply": reply,
               "candidates": [{"sku": sku, "name": name} for sku, name in named.items()]}
    try:
        response = await client.acompletion(
            model=model,
            messages=[{"role": "system", "content": ADVICE_PROMPT + "\nJSON schema:\n"
                       + json.dumps(_SCHEMA, ensure_ascii=False)},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            response_format={"type": "json_schema", "json_schema": {
                "name": "advice", "schema": _SCHEMA, "strict": True}},
            temperature=0)
        data = json.loads(response.choices[0].message.content or "{}")
    except Exception as exc:  # noqa: BLE001 - a failed reading keeps the previous focus
        logger.warning("advice reading failed: %s", type(exc).__name__)
        return None

    def valid(sku) -> str | None:
        return sku if isinstance(sku, str) and sku in named else None

    recommended = valid(data.get("recommended_sku"))
    chose = valid(data.get("customer_chose_sku"))
    alternatives = [sku for sku in data.get("alternative_skus") or []
                    if valid(sku) and sku not in {recommended, chose}]
    if recommended is None and chose is None and discussed is None:
        return None
    return {"recommended": recommended, "alternatives": alternatives,
            "customer_chose": chose, "discussed": discussed, "turn_id": turn_id}


def focus_from(advice: dict[str, Any] | None, previous: dict | None) -> dict | None:
    """The new product_focus: the customer's choice first, else the recommendation."""
    if advice is None:
        return previous
    sku = advice.get("customer_chose") or advice.get("recommended") or advice.get("discussed")
    return {**advice, "sku": sku} if sku else previous


def focus_sku(state: dict) -> str | None:
    """The product the conversation is on, from explicit state; None when not known."""
    focus = state.get("product_focus")
    sku = focus.get("sku") if isinstance(focus, dict) else None
    return sku if isinstance(sku, str) and sku else None
