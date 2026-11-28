"""Loading the semantic rubric, and the gate that decides a criterion is not applicable.

The rubric lives in ``configs/judge_semantic.yaml`` so its wording can be reviewed without
reading Python, but the *set* of criterion ids is fixed in :mod:`.contracts`: a config file
may reword a criterion, not invent one. The rubric's SHA-256 and its declared version go
into every cache key and into the provenance of every piece of feedback, so a reworded
rubric re-judges instead of reusing an answer given to different words.

The applicability gate here is deterministic and costs no LLM call. It exists so a judge
never spends a call -- or worse, invents a complaint -- about a criterion the journey had
no occasion to exercise.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ecommerce_callcenter_agent.evaluation.judge_context import REPO_ROOT, sha256_text
from ecommerce_callcenter_agent.evaluation.semantic_judge.contracts import CRITERION_IDS

DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "judge_semantic.yaml"


@dataclass(frozen=True)
class SemanticCriterion:
    id: str
    name: str
    question: str
    default_cause: str
    requires: str | None = None
    harness_only: bool = False


@dataclass(frozen=True)
class RuntimeConfig:
    model: str = "summary"
    temperature: float = 0.0
    max_tokens: int = 2048
    timeout: float = 60.0
    max_attempts: int = 3
    concurrency: int = 4
    token_budget: int = 400_000


@dataclass(frozen=True)
class SemanticRubric:
    version: str
    prompt_version: str
    scale: dict[str, str]
    criteria: tuple[SemanticCriterion, ...]
    runtime: RuntimeConfig
    source_path: Path
    source_hash: str

    def by_id(self, criterion_id: str) -> SemanticCriterion:
        for criterion in self.criteria:
            if criterion.id == criterion_id:
                return criterion
        raise KeyError(criterion_id)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(criterion.id for criterion in self.criteria)

    @property
    def scale_text(self) -> str:
        return "\n".join(f"{key} = {value}" for key, value in sorted(self.scale.items()))


def load_rubric(path: str | Path = DEFAULT_CONFIG_PATH) -> SemanticRubric:
    """Read the rubric, refusing a file that drifted from the fixed criterion set."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8")
    payload: dict[str, Any] = yaml.safe_load(raw) or {}
    criteria = []
    for entry in payload.get("criteria") or []:
        criteria.append(SemanticCriterion(
            id=str(entry["id"]).upper(), name=str(entry["name"]),
            question=" ".join(str(entry["question"]).split()),
            default_cause=str(entry.get("default_cause") or "insufficient_evidence"),
            requires=entry.get("requires"), harness_only=bool(entry.get("harness_only"))))
    found = tuple(criterion.id for criterion in criteria)
    if found != CRITERION_IDS:
        raise ValueError(
            f"{path}: criteria must be exactly {list(CRITERION_IDS)}, found {list(found)}")
    runtime_raw = payload.get("runtime") or {}
    runtime = RuntimeConfig(
        model=str(runtime_raw.get("model", "summary")),
        temperature=float(runtime_raw.get("temperature", 0.0)),
        max_tokens=int(runtime_raw.get("max_tokens", 2048)),
        timeout=float(runtime_raw.get("timeout", 60.0)),
        max_attempts=int(runtime_raw.get("max_attempts", 3)),
        concurrency=int(runtime_raw.get("concurrency", 4)),
        token_budget=int(runtime_raw.get("token_budget", 400_000)))
    if not payload.get("version"):
        raise ValueError(f"{path}: a rubric must declare a version")
    return SemanticRubric(
        version=str(payload["version"]),
        prompt_version=str(payload.get("prompt_version") or "sj-prompt-1"),
        scale={str(key): str(value) for key, value in (payload.get("scale") or {}).items()},
        criteria=tuple(criteria), runtime=runtime, source_path=path,
        source_hash=sha256_text(raw))
