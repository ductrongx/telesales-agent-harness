"""Strict schemas for model replies, raw conversations, and explicit ASR validation."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from entity_contract import aggregate_entities, validate_entities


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
    handoff: bool = Field(strict=True)

    @model_validator(mode="after")
    def handoff_ends_contact(self) -> "SalesReply":
        if self.handoff and not self.done:
            raise ValueError("A confirmed human handoff must end contact with done=true")
        return self


class HotlineReply(TextReply):
    @field_validator("text")
    @classmethod
    def spoken_numbers(cls, text: str) -> str:
        if any(char.isdecimal() for char in text):
            raise ValueError("Hotline text must spell out every digit in Vietnamese, including names/codes; "
                             "preserve each original value and identifier, do not delete digits.")
        return text


class HotlineSalesReply(SalesReply, HotlineReply):
    pass


class SessionReview(StrictModel):
    score: int = Field(ge=1, le=5)
    summary: str = Field(min_length=1)
    issues: list[str] = Field(default_factory=list)



class ConversationTurn(StrictModel):
    idx: int = Field(ge=1)
    speaker: Literal["A", "C"]
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def nonblank(cls, text: str) -> str:
        text = text.strip()
        if not text:
            raise ValueError("text must not be blank")
        return text


class Turn(ConversationTurn):
    entities: dict[str, Any] | None = None

    @field_validator("entities")
    @classmethod
    def typed_entities(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_entities(value) if value is not None else None

    @model_validator(mode="after")
    def customer_blocker_only(self) -> "Turn":
        if self.speaker != "C" and self.entities and "blocker" in self.entities:
            raise ValueError("blocker must be expressed by the customer, not an agent recap")
        return self


class ConversationSession(StrictModel):
    session_id: str
    journey_id: str
    session_index: int
    channel: Literal["hotline", "facebook", "zalo"]
    call_date: str
    scenario_type: str
    persona_id: str
    customer_gender: Literal["f", "m", "u"]
    customer_region: str | None
    agent_gender: Literal["f", "m"]
    agent_region: Literal["bac", "trung", "nam"]
    turns: list[ConversationTurn]
    stop_reason: Literal["customer_done", "handoff", "max_pairs"]

    @model_validator(mode="after")
    def ordered_turns(self) -> "ConversationSession":
        if not self.turns or [turn.idx for turn in self.turns] != list(range(1, len(self.turns) + 1)):
            raise ValueError("Turns must be nonempty with consecutive indices")
        if any(turn.speaker != ("C" if turn.idx % 2 else "A") for turn in self.turns):
            raise ValueError("Turns must alternate customer and agent")
        return self


class ScenarioConversation(StrictModel):
    customer_id: str
    journey_id: str
    name: str
    honorific: str | None
    phone: str | None
    fb_id: str | None
    zalo_id: str | None
    region: str | None
    province_city: str | None
    district: str | None
    address_detail: str | None
    shared_phone_with: str | None
    orders: list[dict[str, Any]]
    sessions: list[ConversationSession] = Field(min_length=1)

    @model_validator(mode="after")
    def scenario_sessions(self) -> "ScenarioConversation":
        if any(session.journey_id != self.journey_id for session in self.sessions):
            raise ValueError("Session journey_id must match the scenario journey_id")
        ids = [session.session_id for session in self.sessions]
        indices = [session.session_index for session in self.sessions]
        if len(ids) != len(set(ids)) or len(indices) != len(set(indices)):
            raise ValueError("Scenario session IDs and indices must be unique")
        if any(index < 1 for index in indices):
            raise ValueError("Session indices must be positive")
        if indices != sorted(indices):
            raise ValueError("Scenario sessions must be ordered by session_index")
        return self



class GroundTruthDialogue(StrictModel):
    id: str
    customer_region: str | None = None
    customer_gender: Literal["f", "m", "u"]
    agent_gender: Literal["f", "m"]
    agent_region: Literal["bac", "trung", "nam"]
    scenario_ref: str
    noisy: bool
    note: str
    turns: list[Turn]
    full_text: str
    entities: dict[str, Any]
    entities_multi: list[str] = Field(default_factory=list)
    n_turns: int

    @field_validator("entities")
    @classmethod
    def typed_entities(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_entities(value)

    @model_validator(mode="after")
    def consistent_transcript(self) -> "GroundTruthDialogue":
        if self.n_turns != len(self.turns) or self.full_text != " ".join(turn.text for turn in self.turns):
            raise ValueError("n_turns/full_text must match turns")
        if [turn.idx for turn in self.turns] != list(range(1, len(self.turns) + 1)):
            raise ValueError("Turn indices must be consecutive")
        aggregate, multi = aggregate_entities(self.turns)
        if aggregate != self.entities or multi != sorted(self.entities_multi):
            raise ValueError("Dialogue entities/entities_multi must match turn annotations")
        return self


class GroundTruthDocument(StrictModel):
    description: str = ""
    normalization_rule: str = ""
    hypotheses_format: str | None = None
    entities_rule: str | None = None
    scenario_ref_rule: str | None = None
    reference_date: str | None = None
    dialogues: list[GroundTruthDialogue]

    @model_validator(mode="after")
    def unique_dialogues(self) -> "GroundTruthDocument":
        ids = [dialogue.id for dialogue in self.dialogues]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate hotline transcript IDs")
        return self


