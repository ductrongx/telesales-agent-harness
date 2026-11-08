"""Select turn context and run perception without a LangGraph runtime."""
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import BaseMessage, HumanMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.extract import extract
from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
from ecommerce_callcenter_agent.perception.normalize import normalize

async def run_pipeline(messages: list[BaseMessage], turn_id: str, call_date: str,
                       *, client, model: str = "fast") -> PerceptionResult:
    current = [m for m in messages if isinstance(m, HumanMessage)
               and m.additional_kwargs.get("turn_id") == turn_id]
    if len(current) != 1 or not isinstance(current[0].content, str):
        raise ValueError("Expected exactly one customer message for the current turn")
    recent = [m for m in messages if m.id != current[0].id
              and m.additional_kwargs.get("visibility") != "private"]
    return (await prepare_and_perceive(current[0].content, turn_id, call_date,
                source="chat", recent_context=recent, client=client, model=model,
                vault=PIIVault())).perception


@dataclass
class PreparedPerception:
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    vault: PIIVault


async def prepare_and_perceive(text: str, source_id: str, call_date: str, *,
                               source: Literal["chat", "audio"],
                               recent_context: list[BaseMessage], client,
                               model: str = "fast", vault: PIIVault) -> PreparedPerception:
    if source == "chat":
        source_text = text
        canonical = normalize(text)
    elif source == "audio":
        source_text, canonical = prepare_audio_text(text, vault, call_date)
    else:
        raise ValueError("Unsupported perception source")
    perception = await extract(source_text, canonical, recent_context, source_id,
                               call_date, client=client, model=model,
                               recording_context=source == "audio")
    return PreparedPerception(source_text, canonical, perception, vault)
