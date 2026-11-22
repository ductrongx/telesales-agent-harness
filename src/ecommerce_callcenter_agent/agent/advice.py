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
from typing import Any

logger = logging.getLogger(__name__)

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
    if len(named) == 1 and candidates(customer_text, "") == named:
        # The customer asked about one product and the reply is about that same one: it is
        # the product under discussion, not one the agent advised ("RunLite 2 Pro có rẻ hơn
        # không?" is a comparison). A reply naming one product on its own may be turning it
        # down ("X has no child lock"), so that case is read like the rest.
        (only,) = named
        return {"recommended": None, "discussed": only, "alternatives": [],
                "customer_chose": None, "turn_id": turn_id}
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
    if recommended is None and chose is None:
        return None
    return {"recommended": recommended, "alternatives": alternatives,
            "customer_chose": chose, "turn_id": turn_id}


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
