"""Whole-recording preparation for the offline audio flow.

Moved here from ``perception/pipeline.py`` (design 18.6): the chat flow no longer knows about recordings.
"""
from dataclasses import dataclass

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.audio.extract import extract_recording_batch
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, safe_source_id


@dataclass(frozen=True)
class RecordingTurn:
    turn_id: str
    text: str
    speaker_id: str = "unknown"
    role: str = "unknown"


@dataclass
class PreparedTurn:
    """One turn of a recording after preparation; same four fields the chat flow's result has."""

    source_text: str
    canonical_text: str
    perception: PerceptionResult
    vault: PIIVault


@dataclass
class PreparedRecording:
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    turns: dict[str, PreparedTurn]
    vault: PIIVault


async def prepare_recording(turns: list[RecordingTurn], recording_id: str, call_date: str, *,
                            client, model: str = "fast", vault: PIIVault,
                            batch_size: int = 12, sku_reading_mode: str = "both") -> PreparedRecording:
    if batch_size < 1 or not recording_id.strip():
        raise ValueError("Invalid recording metadata")
    safe_source_id(recording_id)
    if len({turn.turn_id for turn in turns}) != len(turns):
        raise ValueError("Recording turn IDs must be unique")
    prepared: dict[str, PreparedTurn] = {}
    for start in range(0, len(turns), batch_size):
        batch = turns[start:start + batch_size]
        prepared.update(await extract_recording_batch(
            batch, call_date, client=client, model=model, vault=vault,
            context=turns[max(0, start - 3):start],
            sku_reading_mode=sku_reading_mode))
    combined_source = "\n".join(item.source_text for item in prepared.values())
    combined_canonical = "\n".join(item.canonical_text for item in prepared.values())
    entities = [entity for item in prepared.values() for entity in item.perception.entities]
    # Chronology follows the caller's turn order; intent remains explicitly per-turn.
    aggregate = PerceptionResult(intent="recording", entities=entities,
                                 uncertainties=[u for item in prepared.values() for u in item.perception.uncertainties])
    return PreparedRecording(combined_source, combined_canonical, aggregate, prepared, vault)
