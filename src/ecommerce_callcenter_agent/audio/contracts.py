"""Offline recognition contracts; raw evaluation data never crosses the HTTP boundary."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from ecommerce_callcenter_agent.agent.contracts import (
    BusinessDate, Channel, ContractModel, NonBlankString, PerceptionResult,
)
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id
from ecommerce_callcenter_agent.audio.recognition import RecognitionResult


class AudioMetadata(ContractModel):
    recording_id: NonBlankString
    channel: Channel
    call_date: BusinessDate

    @field_validator("recording_id")
    @classmethod
    def opaque_recording_id(cls, value: str) -> str:
        return safe_source_id(value)


class AudioSegment(ContractModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    speaker_id: str = "unknown"
    role: str = "unknown"


class AudioTiming(ContractModel):
    decode_seconds: float = Field(ge=0)
    asr_seconds: float = Field(ge=0)
    diarization_seconds: float = Field(ge=0)
    alignment_seconds: float = Field(ge=0)
    preparation_extraction_seconds: float = Field(ge=0)
    total_seconds: float = Field(ge=0)


class ASRMetadata(ContractModel):
    model: str
    language: str
    duration_seconds: float = Field(gt=0)
    sample_rate: int = Field(gt=0)


class AudioTurn(ContractModel):
    turn_id: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    speaker_id: str = "unknown"
    role: str = "unknown"
    text: str
    normalized_text: str
    perception: PerceptionResult


class AudioResponse(ContractModel):
    """Only PII-safe views are exposed to browsers and normal API consumers."""

    recording_id: NonBlankString
    status: Literal["completed"] = "completed"
    text: str
    normalized_text: str
    perception: PerceptionResult
    segments: list[AudioSegment]
    turns: list[AudioTurn]
    asr: ASRMetadata
    timing: AudioTiming


class ASRHypothesis(ContractModel):
    """Trusted-local prediction, not an HTTP response model.

    Text contains step-1 lexical corrections only, before business ITN.
    Entity values come from system preparation/extraction after ITN.
    No reference, scorer or invented speaker alignment is part of this payload.
    """

    text: str = Field(repr=False)
    entities: dict[str, JsonValue] = Field(repr=False)
    turns: list[dict[str, JsonValue]] = Field(default_factory=list, repr=False)


@dataclass(frozen=True)
class AudioTranscription:
    """Trusted-local raw and lexically corrected speech, before business ITN."""

    recognition: RecognitionResult = field(repr=False)
    text: str = field(repr=False)
    elapsed_seconds: float


@dataclass(frozen=True)
class AudioProcessingResult:
    response: AudioResponse
    hypothesis: ASRHypothesis = field(repr=False)
