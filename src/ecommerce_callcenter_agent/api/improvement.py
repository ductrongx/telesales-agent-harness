"""Local operator endpoints for reading C.5 proposals and running one synthetic demo."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import (
    BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator,
)
from typing import Annotated, Literal

from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.api.settings import REPO_ROOT
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id
from ecommerce_callcenter_agent.improvement.evaluation_suite import PUBLIC_CASES, freeze_suite, score_suite
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

router = APIRouter(prefix="/improvement", tags=["improvement"])
SCENE_ID = "C5OK-007"
SCENARIOS = REPO_ROOT / "dataset/generated/dev_scenarios/c5_order_confirm_single/scenarios"
SCENE_FILE = SCENARIOS / f"{SCENE_ID}.json"
RUNS_DIR = REPO_ROOT / "runs/c5/ui-demo"
EVALUATION_DATASET = "btc-plus-regression"


class OperatorFeedbackInput(BaseModel):
    """Một phản hồi từ vận hành. Mọi văn bản tự do được che PII ở lớp dịch vụ."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["answer_rating", "knowledge_gap", "wrong_answer",
                  "repeat_question", "handoff_reason"]
    source_type: Literal["staff", "customer", "system"] = "staff"
    rating: Literal["up", "down"] | None = None
    severity: Literal["low", "medium", "high"] = "medium"
    conversation_id: Annotated[str, StringConstraints(max_length=128)] | None = None
    turn_ref: Annotated[str, StringConstraints(max_length=128)] | None = None
    intent: Annotated[str, StringConstraints(max_length=120)] | None = None
    question: Annotated[str, StringConstraints(max_length=500)] | None = None
    description: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    expected_behavior: Annotated[str, StringConstraints(max_length=2000)] | None = None
    #: Nhãn ghi nhận, không phải danh tính đã xác thực.
    reporter_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    root_cause_hint: Literal["missing_knowledge", "outdated_knowledge", "conflicting_policy",
                             "retrieval_failure", "reasoning_failure"] | None = None

    @field_validator("conversation_id", "turn_ref", "reporter_id")
    @classmethod
    def opaque_ids_only(cls, value):
        if value is None:
            return value
        safe_source_id(value)
        return value

    @model_validator(mode="after")
    def rating_needs_a_target(self):
        if self.kind == "answer_rating":
            if self.rating is None:
                raise ValueError("answer_rating requires rating")
            if not self.conversation_id:
                raise ValueError("answer_rating requires the conversation it refers to")
        return self


class FeedbackStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["pending", "triaged", "linked", "dismissed"]


class GapResolutionInput(BaseModel):
    """Khép một thiếu hụt tri thức: nguồn chính thức, lý do, và ca kiểm thử chống tái phạm."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["sourcing", "resolved", "dismissed"]
    resolved_by: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    note: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    policy_source_refs: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=20)
    add_regression_case: bool = True

    @model_validator(mode="after")
    def resolved_needs_a_source(self):
        if self.status == "resolved" and not self.policy_source_refs:
            raise ValueError("a resolved gap needs at least one official source")
        return self


class SkillReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    reviewer_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    note: Annotated[str, StringConstraints(min_length=3, max_length=1000)]


class ReleaseCreateInput(BaseModel):
    """Đóng gói bản phát hành bất biến từ các proposal và/hoặc kỹ năng ứng viên đã duyệt."""

    model_config = ConfigDict(extra="forbid")

    version: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    proposal_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=100)
    skill_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=100)
    approved_by: Annotated[str, StringConstraints(min_length=1, max_length=128)]

    @field_validator("version", "approved_by")
    @classmethod
    def check_release_identifiers(cls, value: str) -> str:
        safe_source_id(value)
        return value

    @field_validator("proposal_ids", "skill_ids")
    @classmethod
    def check_item_ids(cls, values: list[str]) -> list[str]:
        for item in values:
            safe_source_id(item)
        return values

    @model_validator(mode="after")
    def require_at_least_one_item(self):
        if not self.proposal_ids and not self.skill_ids:
            raise ValueError("release requires at least one approved proposal or skill candidate")
        return self


class ReleaseActivateInput(BaseModel):
    """Kích hoạt hoặc quay lui con trỏ bản phát hành đang chọn (kèm nhật ký bất biến)."""

    model_config = ConfigDict(extra="forbid")

    release_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    actor_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    reason: Annotated[str, StringConstraints(min_length=3, max_length=1000)]

    @field_validator("release_id", "actor_id")
    @classmethod
    def check_activation_ids(cls, value: str) -> str:
        safe_source_id(value)
        return value


class QaTicketCreateInput(BaseModel):
    """Tạo một ticket QA kỹ thuật từ sự cố guard chặn nháp hoặc lỗi tool/runtime."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(max_length=300)] | None = None
    subsystem: Literal["guardrail", "tool", "prompt", "retrieval", "runtime", "memory"] | None = None
    cause: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    exposure: Literal["guard_blocked", "customer_visible"] | None = None
    severity: Literal["low", "medium", "high"] = "medium"
    conversation_id: Annotated[str, StringConstraints(max_length=128)] | None = None
    turn_ref: Annotated[str, StringConstraints(max_length=128)] | None = None
    summary: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    expected_behavior: Annotated[str, StringConstraints(max_length=2000)] | None = None
    evidence_refs: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=30)
    reporter_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    tool_name: Annotated[str, StringConstraints(max_length=120)] | None = None
    reason_code: Annotated[str, StringConstraints(max_length=120)] | None = None

    @field_validator("conversation_id", "turn_ref", "reporter_id")
    @classmethod
    def check_qa_ids(cls, value):
        if value is None:
            return value
        safe_source_id(value)
        return value


class QaTicketReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["triaged", "in_progress", "dismissed"]
    reviewer_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    note: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    subsystem: Literal["guardrail", "tool", "prompt", "retrieval", "runtime", "memory"] | None = None

    @field_validator("reviewer_id")
    @classmethod
    def check_reviewer(cls, value: str) -> str:
        safe_source_id(value)
        return value


class QaTicketResolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_by: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    resolution_note: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    regression_case: dict | None = None
    regression_verified: bool = False
    fix_commit_or_ref: Annotated[str, StringConstraints(max_length=200)] | None = None

    @field_validator("resolved_by")
    @classmethod
    def check_resolver(cls, value: str) -> str:
        safe_source_id(value)
        return value


class QaTicketRollbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    reason: Annotated[str, StringConstraints(min_length=3, max_length=2000)]

    @field_validator("actor_id")
    @classmethod
    def check_actor(cls, value: str) -> str:
        safe_source_id(value)
        return value


class ExperimentInput(BaseModel):
    """Một vòng A/B. Hai nhánh, một bộ test đóng băng, một mô hình."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(min_length=3, max_length=160)]
    control_release: Annotated[str, StringConstraints(min_length=1, max_length=128)] = "baseline"
    candidate_release: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    dataset_id: Annotated[str, StringConstraints(min_length=1, max_length=160)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    created_by: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None

    @model_validator(mode="after")
    def arms_must_differ(self):
        if self.control_release == self.candidate_release:
            raise ValueError("control and candidate must be different releases")
        return self


class ExperimentArmInput(BaseModel):
    """Số liệu thật của một nhánh, kèm tệp báo cáo đã sinh ra chúng."""

    model_config = ConfigDict(extra="forbid")

    arm: Literal["control", "candidate"]
    metrics: dict[str, float] = Field(min_length=1)
    source_ref: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    sample_size: int | None = Field(default=None, ge=1)
    dataset_hash: Annotated[str, StringConstraints(max_length=128)] | None = None

    @field_validator("metrics")
    @classmethod
    def known_metrics_only(cls, value):
        from ecommerce_callcenter_agent.improvement.quality_gate import DIRECTION

        unknown = sorted(set(value) - set(DIRECTION))
        if unknown:
            raise ValueError("unknown metrics: " + ", ".join(unknown))
        return value


class ProposalReview(BaseModel):
    decision: Literal["approve", "reject"]
    reviewer_id: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reviewer_id", "reason", mode="before")
    @classmethod
    def trim_review_text(cls, value):
        return value.strip() if isinstance(value, str) else value


def _settings(request: Request):
    return request.app.state.settings


def _store(request: Request) -> ImprovementStore:
    path = _settings(request).improvement_db
    if path is None:
        raise ApiError(503, "improvement_not_configured",
                       "Cần cấu hình API_IMPROVEMENT_DB để xem và lưu proposal C5.")
    return ImprovementStore(path)


@router.get("/status")
def status(request: Request):
    settings = _settings(request)
    scene = json.loads(SCENE_FILE.read_text(encoding="utf-8")) if SCENE_FILE.exists() else None
    turns = (scene or {}).get("calls", {}).get("call_1", {}).get("customer_turns", [])
    return {
        "proposal_store_configured": settings.improvement_db is not None,
        "demo_enabled": settings.c5_demo_enabled,
        "default_reviewer": settings.default_reviewer,
        "evaluation_model": settings.model,
        "evaluation_dataset": EVALUATION_DATASET,
        "scene_id": SCENE_ID,
        "scene_turns": turns,
        "source_material": [
            "dataset/btc/catalog/products.json",
            "dataset/btc/catalog/promotions.json",
            "dataset/btc/schemas/tools.schema.json",
            "runs/c5/c5-order-confirm-20261116-02/full.jsonl",
        ],
    }


@router.get("/proposals")
def proposals(request: Request, status: str | None = None):
    if status not in {None, "pending", "approved", "rejected"}:
        raise ApiError(422, "validation_error", "Trạng thái proposal không hợp lệ.")
    with _store(request) as store:
        return {"proposals": store.proposals(status=status)}


@router.get("/proposals/{proposal_id}")
def proposal(request: Request, proposal_id: str):
    try:
        safe_source_id(proposal_id)
    except ValueError:
        raise ApiError(404, "proposal_not_found", "Không tìm thấy proposal.") from None
    with _store(request) as store:
        try:
            return {"proposal": store.proposal(proposal_id)}
        except KeyError:
            raise ApiError(404, "proposal_not_found", "Không tìm thấy proposal.") from None


@router.post("/proposals/{proposal_id}/review")
def review_proposal(request: Request, proposal_id: str, review: ProposalReview):
    try:
        safe_source_id(proposal_id)
    except ValueError:
        raise ApiError(404, "proposal_not_found", "Không tìm thấy proposal.") from None
    with _store(request) as store:
        try:
            store.review(proposal_id, review.decision, review.reviewer_id, review.reason)
            return {"proposal": store.proposal(proposal_id)}
        except KeyError:
            raise ApiError(404, "proposal_not_found", "Không tìm thấy proposal.") from None
        except ValueError as exc:
            if "not pending" in str(exc):
                raise ApiError(409, "proposal_review_conflict",
                               "Proposal đã được xử lý; tải lại danh sách trước khi duyệt.") from None
            raise ApiError(422, "validation_error", "Proposal chưa đủ điều kiện để duyệt.") from None



# ─────────────────── C.5 · phản hồi vận hành và thiếu hụt tri thức ───────────────────
# Hai dòng tín hiệu của C.5 nằm ở hai nơi: tín hiệu máy (feedback_events, sinh từ trace của
# bộ đánh giá) và phản hồi người (operator_feedback, sinh từ vận hành). Endpoint đọc hợp
# nhất để giao diện chỉ phải biết một danh sách.

@router.post("/feedback", status_code=201)
def create_feedback(request: Request, body: OperatorFeedbackInput):
    """Nhận một phản hồi thật từ vận hành và gom nó vào thiếu hụt tri thức nếu đúng loại."""
    from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal

    payload = body.model_dump(exclude_none=True)
    hint = payload.pop("root_cause_hint", None)
    if hint:
        payload["payload"] = {"root_cause_hint": hint}
    with _store(request) as store:
        try:
            result = record_operator_signal(store, payload)
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from None
    return result


@router.get("/feedback")
def list_feedback(request: Request,
                  source: str | None = Query(default=None),
                  kind: str | None = Query(default=None),
                  status: str | None = Query(default=None),
                  conversation_id: str | None = Query(default=None),
                  limit: int = Query(default=50, ge=1, le=200),
                  offset: int = Query(default=0, ge=0)):
    """Phản hồi của vận hành, mới nhất trước, kèm số tín hiệu máy đã thu được."""
    for value in (source, kind, status):
        if value is not None and not str(value).replace("_", "").isalnum():
            raise ApiError(422, "validation_error", "Bộ lọc không hợp lệ.")
    with _store(request) as store:
        rows = store.operator_feedback(source_type=source, kind=kind, status=status,
                                       conversation_id=conversation_id, limit=limit, offset=offset)
        return {
            "feedback": rows,
            "total": store.operator_feedback_count(source_type=source, kind=kind, status=status,
                                                   conversation_id=conversation_id),
            "limit": limit, "offset": offset,
            # Tín hiệu máy vẫn là nguồn riêng; đếm ra đây để giao diện nói đúng là C.5 đang
            # chạy trên hai dòng tín hiệu, không phải một.
            "evaluation_signals": len(store.feedback()),
        }


@router.post("/feedback/{feedback_id}/status")
def update_feedback_status(request: Request, feedback_id: str, body: FeedbackStatusInput):
    try:
        safe_source_id(feedback_id)
    except ValueError:
        raise ApiError(404, "feedback_not_found", "Không tìm thấy phản hồi.") from None
    with _store(request) as store:
        try:
            return {"feedback": store.set_feedback_status(feedback_id, body.status)}
        except KeyError:
            raise ApiError(404, "feedback_not_found", "Không tìm thấy phản hồi.") from None


@router.get("/gaps")
def list_gaps(request: Request, status: str | None = Query(default=None),
              limit: int = Query(default=50, ge=1, le=200),
              offset: int = Query(default=0, ge=0)):
    if status not in (None, "open", "sourcing", "resolved", "dismissed"):
        raise ApiError(422, "validation_error", "Trạng thái thiếu hụt tri thức không hợp lệ.")
    with _store(request) as store:
        return {"gaps": store.gaps(status=status, limit=limit, offset=offset),
                "total": store.gap_count(status=status), "limit": limit, "offset": offset}


@router.get("/gaps/{gap_id}")
def get_gap(request: Request, gap_id: str):
    try:
        safe_source_id(gap_id)
    except ValueError:
        raise ApiError(404, "gap_not_found", "Không tìm thấy thiếu hụt tri thức.") from None
    with _store(request) as store:
        try:
            gap = store.gap(gap_id)
        except KeyError:
            raise ApiError(404, "gap_not_found", "Không tìm thấy thiếu hụt tri thức.") from None
        # Bằng chứng kèm theo: chính những phản hồi đã mở ra gap này, đã che PII.
        evidence = [store.one_operator_feedback(item["source_id"])
                    for item in gap["evidence"] if item["source_kind"] == "operator_feedback"]
        return {"gap": gap, "feedback": evidence}


@router.post("/gaps/{gap_id}/resolve")
def resolve_gap(request: Request, gap_id: str, body: GapResolutionInput):
    """Người duyệt khép gap. ``resolved`` bắt buộc có nguồn chính thức, không có ngoại lệ."""
    from ecommerce_callcenter_agent.improvement.gaps import regression_case

    try:
        safe_source_id(gap_id)
    except ValueError:
        raise ApiError(404, "gap_not_found", "Không tìm thấy thiếu hụt tri thức.") from None
    with _store(request) as store:
        try:
            gap = store.gap(gap_id)
        except KeyError:
            raise ApiError(404, "gap_not_found", "Không tìm thấy thiếu hụt tri thức.") from None
        if body.status == "resolved":
            from ecommerce_callcenter_agent.api.policy import verify_gap_sources

            body.policy_source_refs = verify_gap_sources(
                request, gap["question_pattern"], body.policy_source_refs)
        case = None
        if body.status == "resolved" and body.add_regression_case:
            case = regression_case(gap, policy_source_refs=body.policy_source_refs)
        try:
            updated = store.resolve_gap(
                gap_id, status=body.status, resolved_by=body.resolved_by, note=body.note,
                policy_source_refs=body.policy_source_refs, regression_case=case)
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from None
    return {"gap": updated}


# ───────────────── C.5 · ví dụ tốt, bản phát hành, bài học, kịch bản ─────────────────

@router.get("/exemplars")
def list_exemplars(request: Request, limit: int = Query(default=50, ge=1, le=200),
                   offset: int = Query(default=0, ge=0)):
    """Ví dụ đã duyệt, kèm bản phát hành chứa nó và việc nó có đang được dùng hay không."""
    with _store(request) as store:
        return {"exemplars": store.exemplars(limit=limit, offset=offset),
                "total": store.exemplar_count(),
                "active_release": store.active_release_id(),
                "limit": limit, "offset": offset}


@router.get("/releases")
def list_releases(request: Request, limit: int = Query(default=20, ge=1, le=100)):
    """Lịch sử, bản đang áp dụng và nội dung đã duyệt để đóng gói."""
    with _store(request) as store:
        return {"releases": store.releases(limit=limit),
                "active_release": store.active_release_id(),
                "activations": store.activation_history(limit=limit),
                "default_reviewer": _settings(request).default_reviewer,
                "approved_skills": store.skill_candidates(status="approved"),
                "approved_proposals": store.proposals(status="approved"),
                "restart_required": False}


@router.post("/releases", status_code=201, include_in_schema=False)
def create_release(request: Request, body: ReleaseCreateInput):
    """Đóng gói một bản phát hành mới từ các proposal/skill đã qua người duyệt."""
    import sqlite3

    with _store(request) as store:
        try:
            created = store.create_release(
                body.version, body.proposal_ids, body.approved_by, skill_ids=body.skill_ids)
        except sqlite3.IntegrityError:
            raise ApiError(409, "release_conflict",
                           f"Phiên bản phát hành {body.version!r} đã tồn tại.") from None
        except ValueError as exc:
            raise ApiError(409, "release_not_releasable", str(exc)) from None
        return {"release": created["manifest"], "manifest_hash": created["manifest_hash"],
                "restart_required": False}


@router.post("/releases/activate", include_in_schema=False)
def activate_release(request: Request, body: ReleaseActivateInput):
    """Kích hoạt một bản phát hành hoặc quay lui về ``baseline`` / phiên bản trước."""
    target = "baseline" if body.release_id == "baseline" else body.release_id
    with _store(request) as store:
        try:
            store.activate(target, body.actor_id, body.reason, evaluation_dataset=EVALUATION_DATASET)
        except KeyError:
            raise ApiError(404, "release_not_found", "Không tìm thấy bản phát hành.") from None
        except ValueError as exc:
            raise ApiError(409, "release_activation_conflict", str(exc)) from None
        return {"active_release": store.active_release_id(),
                "releases": store.releases(),
                "restart_required": False}


@router.get("/lessons")
def list_lessons(request: Request, status: str | None = Query(default=None),
                 limit: int = Query(default=50, ge=1, le=200),
                 offset: int = Query(default=0, ge=0)):
    if status not in (None, "open", "promoted", "dismissed"):
        raise ApiError(422, "validation_error", "Trạng thái bài học không hợp lệ.")
    with _store(request) as store:
        return {"lessons": store.lessons(status=status, limit=limit, offset=offset),
                "total": store.lesson_count(status=status),
                "skill_candidates": store.skill_candidates(status="candidate"),
                "approved_skills": store.skill_candidates(status="approved"),
                "limit": limit, "offset": offset}


@router.get("/lessons/{lesson_id}")
def get_lesson(request: Request, lesson_id: str):
    try:
        safe_source_id(lesson_id)
    except ValueError:
        raise ApiError(404, "lesson_not_found", "Không tìm thấy bài học.") from None
    with _store(request) as store:
        try:
            lesson = store.lesson(lesson_id)
        except KeyError:
            raise ApiError(404, "lesson_not_found", "Không tìm thấy bài học.") from None
        evidence = [store.one_operator_feedback(item["source_id"])
                    for item in lesson["evidence"] if item["source_kind"] == "operator_feedback"]
        return {"lesson": lesson, "feedback": evidence,
                "review": _promotion_review(store, lesson)}


@router.post("/lessons/{lesson_id}/promote")
def promote_lesson(request: Request, lesson_id: str):
    """Đề xuất một bài học thành kỹ năng ứng viên, nếu nó qua được mọi cổng an toàn.

    Không có đường tắt: cổng nào trượt thì trả 409 kèm tên cổng đó. Và một ứng viên qua
    được cũng mới chỉ là ứng viên — nó còn phải có người duyệt, rồi vào release.
    """
    from ecommerce_callcenter_agent.improvement.lessons import skill_candidate_from_lesson

    try:
        safe_source_id(lesson_id)
    except ValueError:
        raise ApiError(404, "lesson_not_found", "Không tìm thấy bài học.") from None
    with _store(request) as store:
        try:
            lesson = store.lesson(lesson_id)
        except KeyError:
            raise ApiError(404, "lesson_not_found", "Không tìm thấy bài học.") from None
        review = _promotion_review(store, lesson)
        if not review["passed"]:
            raise ApiError(409, "lesson_not_promotable",
                           "Bài học chưa qua cổng an toàn: " + ", ".join(review["failed"]))
        candidate = store.create_skill_candidate(skill_candidate_from_lesson(lesson, review))
        return {"skill": candidate, "lesson": store.lesson(lesson_id)}


@router.post("/skills/{skill_id}/review")
def review_skill(request: Request, skill_id: str, body: SkillReviewInput):
    """Người duyệt quyết định một kỹ năng ứng viên. Duyệt xong vẫn chưa có hiệu lực."""
    try:
        safe_source_id(skill_id)
    except ValueError:
        raise ApiError(404, "skill_not_found", "Không tìm thấy kỹ năng ứng viên.") from None
    with _store(request) as store:
        try:
            skill = store.review_skill_candidate(
                skill_id, decision=body.decision, reviewer_id=body.reviewer_id, note=body.note)
        except KeyError:
            raise ApiError(404, "skill_not_found", "Không tìm thấy kỹ năng ứng viên.") from None
        except ValueError as exc:
            raise ApiError(409, "skill_review_conflict", str(exc)) from None
        return {"skill": skill, "release_required": True, "restart_required": False}


# ─────────────────── C.5 / M2 · vòng đời ticket QA kỹ thuật (R08) ───────────────────

@router.get("/qa-tickets", include_in_schema=False)
def list_qa_tickets(
    request: Request,
    status: str | None = Query(default=None),
    subsystem: str | None = Query(default=None),
    exposure: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    with _store(request) as store:
        try:
            tickets = store.qa_tickets(
                status=status, subsystem=subsystem, exposure=exposure,
                limit=limit, offset=offset,
            )
            total = store.qa_ticket_count(
                status=status, subsystem=subsystem, exposure=exposure,
            )
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from None
        return {"tickets": tickets, "total": total, "limit": limit, "offset": offset}


@router.post("/qa-tickets", status_code=201, include_in_schema=False)
def create_qa_ticket(request: Request, body: QaTicketCreateInput):
    from ecommerce_callcenter_agent.improvement.qa_tickets import ticket_from_guard_event

    try:
        ticket = ticket_from_guard_event(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc)) from None
    with _store(request) as store:
        created, stored = store.upsert_qa_ticket(ticket)
        return {"created": created, "ticket": stored}


@router.get("/qa-tickets/{ticket_id}", include_in_schema=False)
def get_qa_ticket(request: Request, ticket_id: str):
    try:
        safe_source_id(ticket_id)
    except ValueError:
        raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
    with _store(request) as store:
        try:
            return {"ticket": store.qa_ticket(ticket_id)}
        except KeyError:
            raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None


@router.post("/qa-tickets/{ticket_id}/review", include_in_schema=False)
def review_qa_ticket(request: Request, ticket_id: str, body: QaTicketReviewInput):
    from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

    try:
        safe_source_id(ticket_id)
    except ValueError:
        raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
    with _store(request) as store:
        try:
            ticket = store.review_qa_ticket(
                ticket_id,
                status=body.status,
                reviewer_id=body.reviewer_id,
                note=mask_for_improvement(body.note) or body.note,
                subsystem=body.subsystem,
            )
        except KeyError:
            raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
        except ValueError as exc:
            raise ApiError(409, "qa_ticket_review_conflict", str(exc)) from None
        return {"ticket": ticket}


@router.post("/qa-tickets/{ticket_id}/resolve", include_in_schema=False)
def resolve_qa_ticket(request: Request, ticket_id: str, body: QaTicketResolveInput):
    from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

    try:
        safe_source_id(ticket_id)
    except ValueError:
        raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
    with _store(request) as store:
        try:
            ticket = store.resolve_qa_ticket(
                ticket_id,
                resolved_by=body.resolved_by,
                resolution_note=mask_for_improvement(body.resolution_note) or body.resolution_note,
                regression_case=body.regression_case,
                regression_verified=body.regression_verified,
                fix_commit_or_ref=body.fix_commit_or_ref,
            )
        except KeyError:
            raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
        except ValueError as exc:
            raise ApiError(409, "qa_ticket_resolve_conflict", str(exc)) from None
        return {"ticket": ticket}


@router.post("/qa-tickets/{ticket_id}/rollback", include_in_schema=False)
def rollback_qa_ticket(request: Request, ticket_id: str, body: QaTicketRollbackInput):
    from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

    try:
        safe_source_id(ticket_id)
    except ValueError:
        raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
    with _store(request) as store:
        try:
            ticket = store.rollback_qa_ticket(
                ticket_id,
                actor_id=body.actor_id,
                reason=mask_for_improvement(body.reason) or body.reason,
            )
        except KeyError:
            raise ApiError(404, "qa_ticket_not_found", "Không tìm thấy ticket QA.") from None
        except ValueError as exc:
            raise ApiError(409, "qa_ticket_rollback_conflict", str(exc)) from None
        return {"ticket": ticket}


@router.get("/experiments")
def list_experiments(request: Request, status: str | None = Query(default=None),
                     limit: int = Query(default=50, ge=1, le=200),
                     offset: int = Query(default=0, ge=0)):
    from ecommerce_callcenter_agent.improvement.quality_gate import (
        BUSINESS_TOLERANCE, COST_TOLERANCE, DIRECTION, REQUIRED,
    )

    if status not in (None, "pending", "running", "completed", "failed"):
        raise ApiError(422, "validation_error", "Trạng thái thí nghiệm không hợp lệ.")
    with _store(request) as store:
        experiments = store.experiments(status=status, limit=limit, offset=offset)
        jobs = request.app.state.improvement_jobs
        for experiment in experiments:
            experiment["evaluation_running"] = experiment["id"] in jobs
        return {"experiments": experiments,
                "total": store.experiment_count(status=status),
                "limit": limit, "offset": offset,
                # Ngưỡng được công bố chứ không giấu trong code: người đọc kết quả phải
                # biết cổng đang đo bằng thước nào.
                "quality_gate": {"direction": DIRECTION, "required": list(REQUIRED),
                                 "business_tolerance": BUSINESS_TOLERANCE,
                                 "cost_tolerance": COST_TOLERANCE}}


@router.post("/experiments", status_code=201)
def create_experiment(request: Request, body: ExperimentInput):
    """Mở một vòng A/B. Chưa có số liệu nào, và trạng thái nói đúng như vậy."""
    from ecommerce_callcenter_agent.improvement.store import content_hash, now_iso

    stamp = now_iso()
    with _store(request) as store:
        arms = []
        for release in (body.control_release, body.candidate_release):
            if release != "baseline":
                try:
                    actual_id, _ = store.pinned_release(release)
                except (KeyError, ValueError):
                    raise ApiError(422, "validation_error",
                                   f"Không có bản phát hành: {release}") from None
                arms.append(actual_id if body.dataset_id == EVALUATION_DATASET else release)
            else:
                arms.append(release)
        if arms[0] == arms[1]:
            raise ApiError(422, "validation_error", "Hai nhánh phải dùng hai bản khác nhau.")
        experiment = {
            "id": "exp_" + content_hash([body.name, body.candidate_release, stamp])[:16],
            "name": body.name, "control_release": arms[0],
            "candidate_release": arms[1], "dataset_id": body.dataset_id,
            "dataset_hash": None, "model": body.model, "status": "pending",
            "quality_gate_json": None, "note": body.note, "created_by": body.created_by,
            "created_at": stamp, "updated_at": stamp,
        }
        return {"experiment": store.create_experiment(experiment)}


@router.get("/experiments/{experiment_id}")
def get_experiment(request: Request, experiment_id: str):
    try:
        safe_source_id(experiment_id)
    except ValueError:
        raise ApiError(404, "experiment_not_found", "Không tìm thấy thí nghiệm.") from None
    with _store(request) as store:
        try:
            return {"experiment": store.experiment(experiment_id)}
        except KeyError:
            raise ApiError(404, "experiment_not_found", "Không tìm thấy thí nghiệm.") from None


@router.post("/experiments/{experiment_id}/results")
def record_experiment_results(request: Request, experiment_id: str, body: ExperimentArmInput):
    """Gắn số liệu của một nhánh; khi đủ hai nhánh thì chấm cổng chất lượng ngay.

    Giao diện không tự sinh tiến độ hay con số: số liệu đến từ báo cáo của bộ đánh giá, và
    ``source_ref`` ghi lại chính tệp đó để ai cũng kiểm lại được.
    """
    from ecommerce_callcenter_agent.improvement.quality_gate import evaluate

    if experiment_id in request.app.state.improvement_jobs:
        raise ApiError(409, "evaluation_running", "Vòng này đang được máy chủ đánh giá.")

    try:
        safe_source_id(experiment_id)
    except ValueError:
        raise ApiError(404, "experiment_not_found", "Không tìm thấy thí nghiệm.") from None
    with _store(request) as store:
        try:
            if store.experiment(experiment_id)["dataset_id"] == EVALUATION_DATASET:
                raise ApiError(409, "manual_results_disabled",
                               "Vòng này nhận kết quả trực tiếp từ máy chủ đánh giá.")
            experiment = store.record_experiment_arm(
                experiment_id, arm=body.arm, metrics=body.metrics,
                source_ref=body.source_ref, sample_size=body.sample_size,
                dataset_hash=body.dataset_hash)
        except KeyError:
            raise ApiError(404, "experiment_not_found", "Không tìm thấy thí nghiệm.") from None
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from None
        control, candidate = experiment["metrics"]["control"], experiment["metrics"]["candidate"]
        if control and candidate:
            gate = evaluate(control, candidate)
            if gate.status != "incomplete":
                experiment = store.settle_experiment(
                    experiment_id, gate=gate.as_dict(),
                    status="completed" if gate.status == "pass" else "failed")
            else:
                experiment = {**experiment, "quality_gate": gate.as_dict()}
        return {"experiment": experiment}


@router.post("/experiments/{experiment_id}/run", status_code=202)
async def start_evaluation(request: Request, experiment_id: str):
    settings = _settings(request)
    jobs = request.app.state.improvement_jobs
    if jobs or request.app.state.c5_demo_running:
        raise ApiError(409, "improvement_busy", "Đang có tác vụ chạy. Thử lại khi tác vụ kết thúc.")
    with _store(request) as store:
        try:
            experiment = store.experiment(experiment_id)
        except KeyError:
            raise ApiError(404, "experiment_not_found", "Không tìm thấy thí nghiệm.") from None
    if (experiment["status"] != "pending" or experiment["dataset_id"] != EVALUATION_DATASET
            or experiment["model"] != settings.model):
        raise ApiError(409, "evaluation_unavailable",
                       "Tạo vòng mới để chạy trên bộ BTC và mô hình đã cấu hình.")
    if not PUBLIC_CASES.is_dir():
        raise ApiError(503, "dataset_unavailable", "Bộ đánh giá BTC chưa sẵn sàng.")
    jobs[experiment_id] = asyncio.create_task(_evaluate_experiment(settings, experiment, jobs))
    return {"status": "running"}


async def _evaluate_experiment(settings, experiment: dict, jobs: dict) -> None:
    experiment_id = experiment["id"]
    output = REPO_ROOT / "runs/c5/web-evaluation" / experiment_id / uuid4().hex[:12]
    db_path = settings.improvement_db.resolve()
    index_snapshot = output / "policy-index.json"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8",
           "SUDO_RAG_INDEX": str(index_snapshot)}
    failure_reason = "Lượt đánh giá bị lỗi. Bạn có thể mở vòng mới và chạy lại."
    try:
        from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index

        output.mkdir(parents=True, exist_ok=False)
        suite = await asyncio.to_thread(_snapshot_suite, db_path, experiment["candidate_release"], output)
        scenarios = output / "scenarios"
        current_index = await asyncio.to_thread(
            ensure_policy_index, settings.rag_index, settings.policy_dir)
        await asyncio.to_thread(shutil.copyfile, current_index, index_snapshot)
        manifests = {}
        for arm in ("control", "candidate"):
            arm_dir = output / arm
            code, _ = await _run_step(
                sys.executable, str(REPO_ROOT / "scripts/improvement/run_c5_eval.py"),
                "--scenarios", str(scenarios), "--release", experiment[f"{arm}_release"],
                "--run-id", f"{experiment_id}-{arm}", "--out", str(arm_dir), "--db", str(db_path),
                "--model", experiment["model"], "--model-config", str(settings.model_config_path.resolve()),
                "--mcp-config", str(settings.mcp_config_path.resolve()),
                "--turn-timeout", str(settings.agent_timeout), cwd=REPO_ROOT, env=env, timeout=1800)
            if code:
                raise RuntimeError(f"{arm} runner returned {code}")
            manifests[arm] = json.loads((arm_dir / "run.json").read_text(encoding="utf-8"))
        control, candidate = manifests["control"], manifests["candidate"]
        for key in ("dataset_sha256", "n_scenarios", "implementation_sha256",
                    "mcp_config_sha256", "model_config_sha256", "scorer_sha256"):
            if control[key] != candidate[key]:
                failure_reason = "Cấu hình hoặc mã nguồn đã đổi giữa hai nhánh. Hãy chạy lại trên cùng phiên bản."
                raise ValueError(f"Evaluation arms differ on {key}")
        report_path = output / "report.json"
        code, _ = await _run_step(
            sys.executable, str(REPO_ROOT / "scripts/improvement/c5_ab_report.py"),
            "--control", str(output / "control"), "--candidate", str(output / "candidate"),
            "--scenarios", str(scenarios), "--out", str(report_path),
            cwd=REPO_ROOT, env=env)
        if code:
            raise RuntimeError(f"Evaluation report returned {code}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        await asyncio.to_thread(_attach_regressions, output, suite, report)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        gate = report["gate"]
        with ImprovementStore(db_path) as store:
            store.complete_evaluation(
                experiment_id, metrics={arm: gate[f"{arm}_metrics"] for arm in manifests},
                source=report_path.relative_to(REPO_ROOT).as_posix(),
                sample_size=control["n_scenarios"], dataset_hash=control["dataset_sha256"],
                gate=gate["result"])
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.getLogger(__name__).exception("Evaluation %s failed", experiment_id)
        with ImprovementStore(db_path) as store:
            if store.experiment(experiment_id)["status"] == "pending":
                store.settle_experiment(experiment_id, status="failed", gate={
                    "status": "incomplete",
                    "reasons": [failure_reason],
                })
    finally:
        jobs.pop(experiment_id, None)


def _snapshot_suite(db_path: Path, candidate: str, output: Path) -> dict:
    with ImprovementStore(db_path) as store:
        return freeze_suite(store, candidate, output)


def _attach_regressions(output: Path, suite: dict, report: dict) -> None:
    result = report["gate"]["result"]
    arms = {arm: score_suite(output, suite, output / arm / "full.jsonl")
            for arm in ("control", "candidate")}
    cases = [
        {"id": sid, **detail, **{arm: scores[sid] for arm, scores in arms.items()}}
        for sid, detail in suite["targeted"].items()
    ]
    failures = sum(not case["candidate"]["passed"] for case in cases)
    if failures:
        result["status"] = "fail"
        result["reasons"].append(f"Bản ứng viên chưa đạt {failures}/{len(cases)} ca chống tái phạm.")
    result["suite"] = {key: value for key, value in suite.items() if key != "targeted"}
    result["regression_results"] = cases


def _promotion_review(store, lesson: dict) -> dict:
    """Cổng an toàn, tính trên chính dữ liệu đang có của bài học này."""
    from ecommerce_callcenter_agent.improvement.lessons import promotion_review
    from ecommerce_callcenter_agent.skills.registry import ALLOWED

    taken = set(ALLOWED) | {skill["name"] for skill in store.skill_candidates()
                            if skill["lesson_id"] != lesson["id"]}
    return promotion_review(lesson, existing_skill_names=taken)

async def _run_step(*args: str, cwd: Path, env: dict[str, str], timeout: float = 300) -> tuple[int, str]:
    from ecommerce_callcenter_agent import process_guard

    process_guard.install()
    process = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.communicate()
        return 124, "timeout"
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    return process.returncode or 0, output.decode("utf-8", errors="replace")


def _orders(trace_path: Path) -> list[dict]:
    result = []
    for line in trace_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        for call in row.get("tool_calls", []):
            tool_result = call.get("result")
            if (call.get("name") == "order.create" and isinstance(tool_result, dict)
                    and tool_result.get("order_id") and not tool_result.get("error")):
                result.append({"scenario_id": row.get("scenario_id"),
                               "order_id": tool_result["order_id"],
                               "status": tool_result.get("status"),
                               "total_vnd": tool_result.get("total_vnd")})
    return result


def _rejection_reasons(path: Path) -> dict[str, int]:
    reasons: Counter[str] = Counter()
    if not path.exists():
        return {}
    for line in path.read_text(encoding="utf-8").splitlines():
        for refused in json.loads(line).get("rejected_calls", []):
            if refused.get("tool_name") == "order.create":
                reasons[str(refused.get("reason_code") or "unknown")] += 1
    return dict(reasons)


def _check_demo(request: Request):
    settings = _settings(request)
    if not settings.c5_demo_enabled:
        raise ApiError(403, "c5_demo_disabled",
                       "Bật API_C5_DEMO_ENABLED=true rồi khởi động lại backend để chạy scene C5 giả lập.")
    if settings.improvement_db is None:
        raise ApiError(503, "improvement_not_configured",
                       "Cần cấu hình API_IMPROVEMENT_DB để lưu proposal C5.")
    if not SCENE_FILE.is_file():
        raise ApiError(503, "c5_demo_scene_missing", "Không tìm thấy scene C5 demo đã cấu hình.")
    if request.app.state.c5_demo_running:
        raise ApiError(409, "c5_demo_running", "Một lượt chạy C5 demo đang thực hiện.")
    if request.app.state.improvement_jobs:
        raise ApiError(409, "improvement_busy", "Đang có tác vụ đánh giá.")
    return settings


@router.get("/exemplar-run")
def exemplar_run(request: Request):
    return {"run": request.app.state.exemplar_run}


@router.post("/exemplar-run", status_code=202)
async def start_exemplar_run(request: Request):
    settings = _check_demo(request)
    request.app.state.c5_demo_running = True
    request.app.state.exemplar_run = {"status": "running"}
    jobs = request.app.state.improvement_jobs

    async def run():
        try:
            result = await _generate_demo(request, settings)
            request.app.state.exemplar_run = {
                "status": "completed", "count": result["proposal_count"]}
        except ApiError as exc:
            request.app.state.exemplar_run = {"status": "failed", "message": exc.message}
        except Exception:
            logging.getLogger(__name__).exception("Exemplar generation failed")
            request.app.state.exemplar_run = {
                "status": "failed", "message": "Không thể sinh hội thoại mẫu. Xem nhật ký máy chủ."}
        finally:
            jobs.pop("exemplar", None)

    jobs["exemplar"] = asyncio.create_task(run())
    return {"run": request.app.state.exemplar_run}


@router.post("/c5-demo")
async def run_c5_demo(request: Request):
    settings = _check_demo(request)
    request.app.state.c5_demo_running = True
    return await _generate_demo(request, settings)


async def _generate_demo(request: Request, settings):
    run_id = f"c5-ui-{uuid4().hex[:12]}"
    output = RUNS_DIR / run_id
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    python = sys.executable
    db_path = str(settings.improvement_db.resolve())
    try:
        output.mkdir(parents=True, exist_ok=False)
        commands = [
            [python, str(REPO_ROOT / "scripts/improvement/run_c5_eval.py"), "--scenarios", str(SCENARIOS),
             "--release", "baseline", "--run-id", run_id, "--out", str(output), "--db", db_path,
             "--model", settings.model, "--model-config", str(settings.model_config_path.resolve()),
             "--mcp-config", str(settings.mcp_config_path.resolve()),
             "--turn-timeout", str(settings.agent_timeout)],
            [python, str(REPO_ROOT / "evals/reference_eval.py"), "--scenarios", str(SCENARIOS),
             "--trace", str(output / "full.jsonl"), "--out", str(output / "report.json")],
            [python, "-m", "ecommerce_callcenter_agent.improvement.cli", "--db", db_path,
             "feedback", "ingest", "--trace", str(output / "full.jsonl"), "--scenarios",
             str(SCENARIOS), "--eval-report", str(output / "report.json"),
             "--run-id", run_id, "--c5-synthetic"],
            [python, "-m", "ecommerce_callcenter_agent.improvement.cli", "--db", db_path,
             "proposal", "generate", "--trace", str(output / "full.jsonl"), "--scenarios",
             str(SCENARIOS), "--run-id", run_id, "--model", settings.model, "--c5-synthetic"],
        ]
        for index, command in enumerate(commands, start=1):
            code, _ = await _run_step(*command, cwd=REPO_ROOT, env=env)
            if code != 0:
                raise ApiError(502, "c5_demo_failed",
                               f"C5 demo dừng ở bước {index}; xem artifact tại runs/c5/ui-demo/{run_id}.")
        report = json.loads((output / "report.json").read_text(encoding="utf-8"))
        orders = _orders(output / "full.jsonl")
        with ImprovementStore(db_path) as store:
            feedback = store.feedback(run_id=run_id)
            proposal_ids = []
            for item in store.proposals():
                detail = store.proposal(item["id"])
                if any(event.get("run_id") == run_id for event in detail["feedback"]):
                    proposal_ids.append(item["id"])
        task = report.get("system", {}).get("task_success_rate", {})
        task_rate = task.get("value") if isinstance(task, dict) else None
        return {
            "run_id": run_id, "scene_id": SCENE_ID,
            "task_success_rate": task_rate, "order_count": len(orders), "orders": orders,
            "proposal_ids": proposal_ids,
            "proposal_count": len(proposal_ids),
            "feedback_count": len(feedback),
            "order_rejections": _rejection_reasons(output / "full.rejections.jsonl"),
            "scenario_failures": task.get("failures", []) if isinstance(task, dict) else [],
            "report_path": f"runs/c5/ui-demo/{run_id}/report.json",
        }
    finally:
        request.app.state.c5_demo_running = False
