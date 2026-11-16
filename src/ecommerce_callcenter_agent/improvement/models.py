"""Validated contracts for the C.5 exemplar feedback workflow."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    call: str = Field(min_length=1)
    turn: int | None = Field(default=None, ge=1)
    evidence_ref: str = Field(min_length=1)


class FeedbackEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    source_type: Literal["call_outcome", "auto_eval"]
    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    call: str = Field(min_length=1)
    turn: int | None = Field(default=None, ge=1)
    signal_name: str = Field(min_length=1)
    signal_value: str = Field(min_length=1)
    evidence_ref: str = Field(min_length=1)
    evidence_hash: str | None = None
    payload: dict = Field(default_factory=dict)
    dedupe_key: str = Field(min_length=1)
    created_at: str


class ExampleTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["customer", "agent"]
    content: str = Field(min_length=1, max_length=500)


class Exemplar(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    intent: str = Field(min_length=1)
    tags: list[str] = Field(min_length=1)
    situation: str = Field(min_length=1)
    customer_utterance_pattern: str = Field(min_length=1)
    agent_response_pattern: str = Field(min_length=1)
    strategy: list[str] = Field(min_length=1)
    guardrails: list[str] = Field(min_length=1)
    source_refs: list[EvidenceRef] = Field(min_length=1)
    customer_objection: str = ""
    effective_strategy: str = ""
    example_interaction: list[ExampleTurn] = Field(default_factory=list)
    interaction_is_paraphrase: bool = True
    why_it_worked: str = ""
    extraction_model: str | None = None
    extractor_version: str | None = None
    extraction_prompt_hash: str | None = None
    extraction_usage: dict | None = None
    extraction_validation: dict = Field(default_factory=dict)

    @field_validator("tags", "strategy", "guardrails")
    @classmethod
    def nonempty_items(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("items must not be blank")
        return value


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    release_id: str
    version: str
    parent_release_id: str | None = None
    exemplar_ids: list[str]
    exemplars: list[Exemplar]
    created_at: str
    approved_by: str = Field(min_length=1)

