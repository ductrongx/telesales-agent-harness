"""Structured extraction through the project's single model adapter."""
from __future__ import annotations

import json
from datetime import date

from langchain_core.messages import BaseMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id, safe_text
from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT


#: Slots the agent produces, not the customer. A price the agent quoted, the promo the
#: pricing tool applied and the variant the catalog returned are tool results; extracting
#: them from the agent's own sentence would file them under ``customer_utterance`` and claim
#: the customer said what we said. They reach memory from the tool path instead.
AGENT_SOURCED = frozenset({"price_quoted_vnd", "price_vnd", "promo_code", "variant_sku"})


def _unusable(entity, sources: dict[str, list[str]]) -> str | None:
    """Why this entity cannot be trusted, or ``None`` when it can.

    Evidence first: a quote that is not a verbatim slice of the turn it claims is the one
    failure that makes everything after it meaningless, since the value cannot be checked
    against anything.
    """
    if not entity.source_text.strip() or not any(
        entity.source_text in original
        for original in sources.get(entity.source_turn_id, [])
    ):
        return "bằng chứng không khớp lượt nguồn"
    if entity.name in AGENT_SOURCED:
        return "do agent/công cụ sinh ra, không phải lời khách"
    if entity.name in {"budget_vnd", "qty", "competitor_price_vnd"}:
        if type(entity.value) is not int or entity.value < 0:
            return "tiền và số lượng phải là số nguyên không âm"
    if entity.name in {"phone_ref", "zalo_id_ref", "fb_id_ref"}:
        from ecommerce_callcenter_agent.guardrails.pii import TOKEN

        if not isinstance(entity.value, str) or not TOKEN.fullmatch(entity.value):
            return "định danh phải là token đã che"
    if entity.name == "has_children" and not isinstance(entity.value, bool):
        return "has_children phải là true/false"
    return None


async def extract(text: str, cleaned: str, recent_context: list[BaseMessage],
                  turn_id: str, call_date: str, *, client, model: str) -> PerceptionResult:
    if date.fromisoformat(call_date).isoformat() != call_date or not turn_id.strip():
        raise ValueError("Invalid turn metadata")
    safe_source_id(turn_id)
    safe_text(text)
    sources: dict[str, list[str]] = {turn_id: [text]}
    context = []
    for message in recent_context:
        if message.type not in ("human", "ai") or not isinstance(message.content, str):
            continue
        origin = message.additional_kwargs.get("turn_id")
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError("Context messages must retain their source turn_id")
        safe_source_id(origin)
        safe_text(message.content)
        sources.setdefault(origin, []).append(message.content)
        context.append({"role": message.type, "turn_id": origin, "text": message.content})
    response = await client.acompletion(
        model=model,
        messages=[{"role": "system", "content": PERCEPTION_PROMPT + "\nJSON schema:\n"
                   + json.dumps(PerceptionResult.model_json_schema(), ensure_ascii=False)},
                  {"role": "user", "content": json.dumps({
                      "call_date": call_date, "turn_id": turn_id, "text": text,
                      "cleaned_text": cleaned, "recent_context": context,
                  }, ensure_ascii=False)}],
        # Entity.value is JSONValue (including arbitrary objects); do not narrow the
        # shared contract to satisfy a provider's restricted strict-schema dialect.
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content
    if not isinstance(content, str):
        raise ValueError("Perception requires a non-streaming JSON response")
    result = PerceptionResult.model_validate_json(content)
    kept, dropped = [], []
    for entity in result.entities:
        reason = _unusable(entity, sources)
        if reason is None:
            kept.append(entity)
        else:
            dropped.append(f"{entity.name}: {reason}")
    if dropped:
        # One bad entity used to raise, which failed the whole turn: the customer got an
        # error message and nothing from that turn reached memory, over a single field the
        # model got wrong. The turn now proceeds without it and says so in uncertainties,
        # where the orchestrator already reads what is unclear. An unusable entity is still
        # never kept -- the choice is between dropping the field and dropping the turn.
        result = result.model_copy(update={
            "entities": kept,
            "uncertainties": [*result.uncertainties,
                              *(f"bỏ entity không dùng được — {item}" for item in dropped)],
        })
    # Source IDs have already been matched to allowed source messages above.
    # Do not misclassify a UUID's numeric suffix as PII in the result envelope.
    visible = result.model_dump(mode="json")
    visible["entities"] = [{k: v for k, v in e.items() if k != "source_turn_id"}
                           for e in visible["entities"]]
    safe_text(json.dumps(visible, ensure_ascii=False))
    return result
