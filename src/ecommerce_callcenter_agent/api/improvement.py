"""Local operator endpoints for reading C.5 proposals and running one synthetic demo."""
from __future__ import annotations

import asyncio
import getpass
import json
import os
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator
from typing import Literal

from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.api.settings import REPO_ROOT
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

router = APIRouter(prefix="/improvement", tags=["improvement"])
SCENE_ID = "C5OK-007"
SCENARIOS = REPO_ROOT / "dataset/generated/dev_scenarios/c5_order_confirm_single/scenarios"
SCENE_FILE = SCENARIOS / f"{SCENE_ID}.json"
RUNS_DIR = REPO_ROOT / "runs/c5/ui-demo"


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
        "default_reviewer": getpass.getuser(),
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


async def _run_step(*args: str, cwd: Path, env: dict[str, str]) -> tuple[int, str]:
    from ecommerce_callcenter_agent import process_guard

    process_guard.install()
    process = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=300)
    except TimeoutError:
        process.kill()
        await process.communicate()
        return 124, "timeout"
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


@router.post("/c5-demo")
async def run_c5_demo(request: Request):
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

    request.app.state.c5_demo_running = True
    run_id = f"c5-ui-{uuid4().hex[:12]}"
    output = RUNS_DIR / run_id
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    python = sys.executable
    db_path = str(settings.improvement_db.resolve())
    try:
        output.mkdir(parents=True, exist_ok=False)
        commands = [
            [python, str(REPO_ROOT / "scripts/run_c5_eval.py"), "--scenarios", str(SCENARIOS),
             "--release", "baseline", "--run-id", run_id, "--out", str(output), "--db", db_path,
             "--model", settings.model, "--mcp-config", str(settings.mcp_config_path),
             "--turn-timeout", str(settings.agent_timeout)],
            [python, str(REPO_ROOT / "evals/reference_eval.py"), "--scenarios", str(SCENARIOS),
             "--trace", str(output / "full.jsonl"), "--out", str(output / "report.json")],
            [python, "-m", "ecommerce_callcenter_agent.improvement.cli", "--db", db_path,
             "feedback", "ingest", "--trace", str(output / "full.jsonl"), "--scenarios",
             str(SCENARIOS), "--eval-report", str(output / "report.json")],
            [python, "-m", "ecommerce_callcenter_agent.improvement.cli", "--db", db_path,
             "proposal", "generate", "--trace", str(output / "full.jsonl"), "--scenarios",
             str(SCENARIOS), "--run-id", run_id],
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
