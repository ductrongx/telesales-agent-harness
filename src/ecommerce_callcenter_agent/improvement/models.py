"""Validated contracts for the C.5 exemplar feedback workflow."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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


class OperatorFeedback(BaseModel):
    """Một phản hồi do người vận hành (hoặc khách) tạo ra, trỏ vào hội thoại thật.

    Khác ``FeedbackEvent``: tín hiệu kia đến từ một lần chạy bộ đánh giá và luôn có
    ``run_id``/``scenario_id``. Phản hồi này đến từ vận hành, nên bằng chứng của nó là
    một hội thoại. Mọi văn bản tự do ở đây PHẢI đã đi qua PII masking trước khi tạo
    object: store không bao giờ là chỗ đầu tiên dữ liệu cá nhân bị chặn.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    source_type: Literal["staff", "customer", "system"]
    kind: Literal["answer_rating", "knowledge_gap", "wrong_answer",
                  "repeat_question", "handoff_reason"]
    rating: Literal["up", "down"] | None = None
    severity: Literal["low", "medium", "high"] = "medium"
    conversation_id: str | None = None
    turn_ref: str | None = None
    intent: str | None = None
    question: str | None = None
    description: str = Field(min_length=1, max_length=2000)
    expected_behavior: str | None = Field(default=None, max_length=2000)
    #: Nhãn ghi nhận, không phải danh tính đã xác thực.
    reporter_id: str = Field(min_length=1, max_length=128)
    status: Literal["pending", "triaged", "linked", "dismissed"] = "pending"
    evidence_ref: str = Field(min_length=1)
    payload: dict = Field(default_factory=dict)
    dedupe_key: str = Field(min_length=1)
    created_at: str
    updated_at: str

    @field_validator("description", "expected_behavior", "question")
    @classmethod
    def no_raw_token_syntax(cls, value):
        """Cú pháp token nội bộ không được đi vào kho cải tiến dưới dạng chữ."""
        if isinstance(value, str) and "[[" in value:
            raise ValueError("text must be masked before it reaches the improvement store")
        return value


class KnowledgeGap(BaseModel):
    """Một nhóm câu hỏi mà Agent chưa trả lời được, kèm bằng chứng và trạng thái."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    question_key: str = Field(min_length=1)
    question_pattern: str = Field(min_length=1, max_length=500)
    category: str = Field(min_length=1)
    root_cause: Literal["missing_knowledge", "retrieval_failure", "outdated_knowledge",
                        "conflicting_policy", "reasoning_failure", "unclassified"]
    severity: Literal["low", "medium", "high"]
    occurrence_count: int = Field(default=1, ge=1)
    status: Literal["open", "sourcing", "resolved", "dismissed"] = "open"
    policy_source_refs: list[str] = Field(default_factory=list)
    resolution_note: str | None = None
    resolved_by: str | None = None
    regression_case: dict | None = None
    first_seen_at: str
    last_seen_at: str
    updated_at: str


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


QA_SUBSYSTEMS = ("guardrail", "tool", "prompt", "retrieval", "runtime", "memory")
QA_EXPOSURES = ("guard_blocked", "customer_visible")
QA_STATUSES = ("open", "triaged", "in_progress", "resolved", "dismissed", "rolled_back")


class QaTicket(BaseModel):
    """Ticket sự cố kỹ thuật (Guard / Tool / Prompt / Retrieval / Runtime / Memory).

    Tách riêng khỏi ``knowledge_gaps`` và ``lessons`` để lỗi kỹ thuật hay chặn nháp của
    guardrail không làm nhiễu hàng đợi bổ sung tài liệu hoặc rút kỹ năng hội thoại.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    dedupe_key: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=300)
    subsystem: Literal["guardrail", "tool", "prompt", "retrieval", "runtime", "memory"]
    cause: str = Field(min_length=1, max_length=120)
    exposure: Literal["guard_blocked", "customer_visible"] = "customer_visible"
    severity: Literal["low", "medium", "high"] = "medium"
    status: Literal["open", "triaged", "in_progress", "resolved", "dismissed", "rolled_back"] = "open"
    occurrence_count: int = Field(default=1, ge=1)
    conversation_id: str | None = None
    turn_ref: str | None = None
    summary: str = Field(min_length=1, max_length=2000)
    expected_behavior: str | None = Field(default=None, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list)
    provenance: dict = Field(default_factory=dict)
    reviewed_by: str | None = None
    review_note: str | None = None
    resolution_note: str | None = None
    fix_commit_or_ref: str | None = None
    regression_case: dict | None = None
    regression_verified: bool = False
    created_at: str
    updated_at: str

    @field_validator("title", "summary", "expected_behavior", "review_note", "resolution_note")
    @classmethod
    def no_raw_vault_tokens(cls, value):
        if isinstance(value, str) and "[[" in value:
            raise ValueError("text must be masked before it reaches qa_tickets")
        return value


class ApprovedSkill(BaseModel):
    """Một kỹ năng ứng viên đã qua kiểm duyệt của con người và đủ điều kiện đóng gói vào release."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    lesson_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    trigger_conditions: list[str] = Field(min_length=1)
    procedure: list[str] = Field(min_length=1)
    constraints: list[str] = Field(min_length=1)
    safety_checks: dict = Field(default_factory=dict)
    version: int = Field(default=1, ge=1)
    status: Literal["approved"] = "approved"
    reviewed_by: str = Field(min_length=1)
    review_note: str = Field(min_length=1)
    created_at: str
    updated_at: str

    @field_validator("trigger_conditions", "procedure", "constraints")
    @classmethod
    def nonempty_skill_items(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("skill items must not be blank")
        return value


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    release_id: str
    version: str
    parent_release_id: str | None = None
    exemplar_ids: list[str] = Field(default_factory=list)
    exemplars: list[Exemplar] = Field(default_factory=list)
    skill_ids: list[str] = Field(default_factory=list)
    skills: list[ApprovedSkill] = Field(default_factory=list)
    created_at: str
    approved_by: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_release_contents(self):
        if [item.id for item in self.exemplars] != self.exemplar_ids:
            raise ValueError("exemplar_ids must match exemplars order and membership")
        if [item.id for item in self.skills] != self.skill_ids:
            raise ValueError("skill_ids must match skills order and membership")
        if not self.exemplar_ids and not self.skill_ids:
            raise ValueError("release manifest requires at least one approved exemplar or skill")
        return self

