"""Select turn context and run perception without a LangGraph runtime."""
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import BaseMessage, HumanMessage

from ecommerce_callcenter_agent.agent.contracts import Channel, PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, safe_source_id, safe_text
from ecommerce_callcenter_agent.perception.extract import extract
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
                       spoken: bool | None = None) -> PerceptionResult:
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
                vault=vault)).perception


@dataclass
class PreparedPerception:
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    vault: PIIVault


@dataclass(frozen=True)
class RecordingTurn:
    turn_id: str
    text: str
    speaker_id: str = "unknown"
    role: str = "unknown"


@dataclass
class PreparedRecording:
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    turns: dict[str, PreparedPerception]
    vault: PIIVault


async def prepare_and_perceive(text: str, source_id: str, call_date: str, *,
                               source: Literal["chat", "audio"],
                               recent_context: list[BaseMessage], client,
                               model: str = "fast", vault: PIIVault,
                               recording_context: bool = False) -> PreparedPerception:
    if source == "chat":
        source_text = text
        canonical = normalize(text)
    elif source == "audio":
        source_text, canonical = prepare_audio_text(text, vault, call_date)
    else:
        raise ValueError("Unsupported perception source")
    perception = await extract(source_text, canonical, recent_context, source_id,
                               call_date, client=client, model=model,
                               recording_context=recording_context)
    return PreparedPerception(source_text, canonical, perception, vault)


async def prepare_recording(turns: list[RecordingTurn], recording_id: str, call_date: str, *,
                            client, model: str = "fast", vault: PIIVault,
                            batch_size: int = 12) -> PreparedRecording:
    if batch_size < 1 or not recording_id.strip():
        raise ValueError("Invalid recording metadata")
    safe_source_id(recording_id)
    if len({turn.turn_id for turn in turns}) != len(turns):
        raise ValueError("Recording turn IDs must be unique")
    prepared: dict[str, PreparedPerception] = {}
    for start in range(0, len(turns), batch_size):
        batch = turns[start:start + batch_size]
        from ecommerce_callcenter_agent.perception.extract import extract_recording_batch
        prepared.update(await extract_recording_batch(
            batch, call_date, client=client, model=model, vault=vault,
            context=turns[max(0, start - 3):start]))
    combined_source = "\n".join(item.source_text for item in prepared.values())
    combined_canonical = "\n".join(item.canonical_text for item in prepared.values())
    entities = [entity for item in prepared.values() for entity in item.perception.entities]
    # Chronology follows the caller's turn order; intent remains explicitly per-turn.
    aggregate = PerceptionResult(intent="recording", entities=entities,
                                 uncertainties=[u for item in prepared.values() for u in item.perception.uncertainties])
    return PreparedRecording(combined_source, combined_canonical, aggregate, prepared, vault)
