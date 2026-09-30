"""Only response shapes and the existing conversation/ASR output format."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextReply(StrictModel):
    text: str = Field(min_length=1)
    done: bool = Field(strict=True)

    @field_validator("text")
    @classmethod
    def nonblank(cls, text: str) -> str:
        text = text.strip()
        if not text:
            raise ValueError("text must not be blank")
        return text


class CustomerReply(TextReply):
    pass


class SalesReply(TextReply):
    pass


class HotlineReply(TextReply):
    @field_validator("text")
    @classmethod
    def spoken_numbers(cls, text: str) -> str:
        if any(char.isdecimal() for char in text):
            raise ValueError("Hotline text must spell out every digit in Vietnamese, including names/codes; "
                             "preserve each original value and identifier, do not delete digits.")
        return text


class SessionReview(StrictModel):
    score: int = Field(ge=1, le=5)
    summary: str = Field(min_length=1)
    issues: list[str] = Field(default_factory=list)


class EntityTurn(StrictModel):
    idx: int = Field(ge=1)
    entities: dict[str, Any]


class EntityResponse(StrictModel):
    turns: list[EntityTurn]
    entities: dict[str, Any]

    @model_validator(mode="after")
    def unique_indices(self) -> "EntityResponse":
        if len({turn.idx for turn in self.turns}) != len(self.turns):
            raise ValueError("Duplicate entity turn idx")
        return self


class Turn(StrictModel):
    idx: int = Field(ge=1)
    speaker: Literal["A", "C"]
    text: str = Field(min_length=1)
    entities: dict[str, Any] | None = None


class ChatSession(StrictModel):
    session_id: str
    journey_id: str
    session_index: int
    channel: Literal["facebook", "zalo"]
    call_date: str
    turns: list[Turn]


class CallSession(StrictModel):
    session_id: str
    journey_id: str
    session_index: int
    channel: Literal["hotline"]
    call_date: str
    audio_path: str


class CustomerConversation(StrictModel):
    customer_id: str
    name: str
    sessions: list[ChatSession | CallSession]


class GroundTruthDialogue(StrictModel):
    id: str
    customer_region: str | None
    customer_gender: Literal["f", "m", "u"]
    agent_gender: Literal["f", "m"]
    agent_region: Literal["bac", "trung", "nam"]
    scenario_ref: str
    noisy: bool
    note: str
    turns: list[Turn]
    full_text: str
    entities: dict[str, Any]
    n_turns: int

    @model_validator(mode="after")
    def consistent_transcript(self) -> "GroundTruthDialogue":
        if self.n_turns != len(self.turns) or self.full_text != " ".join(turn.text for turn in self.turns):
            raise ValueError("n_turns/full_text must match turns")
        if [turn.idx for turn in self.turns] != list(range(1, len(self.turns) + 1)):
            raise ValueError("Turn indices must be consecutive")
        return self


class GroundTruthDocument(StrictModel):
    description: str
    normalization_rule: str
    dialogues: list[GroundTruthDialogue]
