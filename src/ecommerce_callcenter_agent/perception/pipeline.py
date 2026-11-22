"""Select turn context and run perception without a LangGraph runtime."""
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import BaseMessage, HumanMessage

from ecommerce_callcenter_agent.agent.contracts import Channel, PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.extract import extract, perceive_rules
from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
from ecommerce_callcenter_agent.perception.normalize import normalize


def _recent_turn_context(messages: list[BaseMessage], current_turn_id: str) -> list[BaseMessage]:
    """Return messages from only the latest three prior distinct conversation turns."""
    grouped: dict[str, list[BaseMessage]] = {}
    order: list[str] = []
    for message in messages:
        if message.type not in ("human", "ai") or not isinstance(message.content, str):
            continue
        if message.additional_kwargs.get("visibility") == "private" or message.additional_kwargs.get("tool"):
            continue
        origin = message.additional_kwargs.get("turn_id")
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError("Context messages must retain their source turn_id")
        if origin == current_turn_id:
            continue
        if origin not in grouped:
            grouped[origin] = []
            order.append(origin)
        grouped[origin].append(message)
    allowed = set(order[-3:])
    return [m for origin in order if origin in allowed for m in grouped[origin]]


async def run_pipeline(messages: list[BaseMessage], turn_id: str, call_date: str,
                       *, channel: Channel, vault: PIIVault,
                       client, model: str = "fast",
                       spoken: bool | None = None,
                       mode: Literal["llm", "rules"] = "llm") -> PerceptionResult:
    """``spoken`` says whether the text is ASR output; unset, a hotline turn is taken as one."""
    if spoken is None:
        spoken = channel == "hotline"
    current = [m for m in messages if isinstance(m, HumanMessage)
               and m.additional_kwargs.get("turn_id") == turn_id]
    if len(current) != 1 or not isinstance(current[0].content, str):
        raise ValueError("Expected exactly one customer message for the current turn")
    recent = _recent_turn_context(messages, turn_id)
    return (await prepare_and_perceive(current[0].content, turn_id, call_date,
                source="audio" if spoken else "chat",
                recent_context=recent, client=client, model=model,
                vault=vault, mode=mode)).perception


def prepare_text(text: str, *, source: Literal["chat", "audio"], vault: PIIVault,
                 call_date: str) -> tuple[str, str]:
    """The customer's words as written or heard, and their canonical form.

    Chat: teencode and abbreviations expanded. Audio: product names corrected and numbers,
    dates and phone numbers written out (ITN). The canonical form is what every rule reads
    (intent, product mentions, prefetch); the source text stays the evidence.
    """
    if source == "chat":
        return text, normalize(text)
    if source == "audio":
        return prepare_audio_text(text, vault, call_date)
    raise ValueError("Unsupported perception source")


@dataclass
class PreparedPerception:
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    vault: PIIVault


async def prepare_and_perceive(text: str, source_id: str, call_date: str, *,
                               source: Literal["chat", "audio"],
                               recent_context: list[BaseMessage], client,
                               model: str = "fast", vault: PIIVault,
                               recording_context: bool = False,
                               mode: Literal["llm", "rules"] = "llm") -> PreparedPerception:
    source_text, canonical = prepare_text(text, source=source, vault=vault, call_date=call_date)
    if mode == "rules":
        perception = perceive_rules(source_text, canonical, source_id, call_date)
    else:
        perception = await extract(source_text, canonical, recent_context, source_id,
                                   call_date, client=client, model=model,
                                   recording_context=recording_context)
    return PreparedPerception(source_text, canonical, perception, vault)
