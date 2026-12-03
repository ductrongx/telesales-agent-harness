"""C.5 Approved Knowledge Publication, Versioning, Rollback & Regression (0 LLM calls).

Publishes human-approved, policy-sourced knowledge gaps into an isolated approved
directory (default ``data/knowledge_approved/``) and exports regression cases into
``data/knowledge_regression/`` without ever modifying ``dataset/btc/`` or ``rag/``.

Provides two deterministic (zero-LLM) regression runners:
* ``run_retrieval_regression``: in-memory folded-token BM25 scorer over optional
  read-only base policy markdowns + active approved knowledge docs.
* ``run_answer_regression``: verifies trace rows (``*.jsonl``) against
  ``expect.answers_from_policy``, ``expect.policy_source_refs``, and
  ``expect.no_fabricated_policy``.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from ecommerce_callcenter_agent.guardrails.pii import EMAIL, NATIONAL_ID, PHONE, TOKEN
from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement
from ecommerce_callcenter_agent.improvement.gaps import fold, question_key, regression_case as build_regression_case
from ecommerce_callcenter_agent.improvement.runtime_signals import (
    AGENT_FALLBACK_CUES,
    GROUNDING_TOOLS,
    PB05_DEFERRAL_CUES,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, now_iso

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_APPROVED_DIR = Path("data/knowledge_approved")
DEFAULT_REGRESSION_DIR = Path("data/knowledge_regression")
DEFAULT_BASE_POLICY_DIRS: tuple[Path, ...] = (REPO_ROOT / "dataset/btc/policy",)

_BANK_OR_ID_LABELLED_RE = re.compile(
    r"(?i)(?:số\s*tài\s*khoản|stk|tài\s*khoản(?:\s*ngân\s*hàng)?|"
    r"số\s*định\s*danh\s*cá\s*nhân|cccd|căn\s*cước)"
    r"\s*[:：]?\s*(?:là\s+)?[*＊•●]*\d[\d .-]{4,}"
)
_BARE_LONG_NUMBER_RE = re.compile(r"(?<![\d.,])\d{10,19}(?![\d.,])")
_SECTION_RE = re.compile(r"^## \[([A-Za-z0-9_-]+)\]\s+(.+)$", re.M)

_STOP_WORDS = frozenset("""
a ai anh ba bao bay bi cac cai can cho chi chu chua co con cua cung
da dang de di do duoc em gi gio ha hay he hi ho hoac khi khong la lai lam len
luc ma mai minh mot na nao nay nen nhe nhi no nua oi phai qua ra rang roi
sao se tai the thi thoi tot tren tu va vao vay ve voi vua xin y
""".split())

_UNGROUNDED_CLAIM_MARKERS = re.compile(
    r"(?i)(?:\b\d{1,3}(?:\.\d{3})+\s*(?:đ|vnd|d)\b"
    r"|\bgiảm\s+\d+\s*%"
    r"|\bbảo\s*hành\s+\d+\s*(?:tháng|năm)\b"
    r"|\bđổi\s*trả\s+(?:trong\s+)?\d+\s*ngày\b"
    r"|\bmiễn\s*phí\s+(?:vận\s*chuyển|giao\s*hàng|đổi\s*trả)\b)"
)


def _assert_safe_output_dir(path: Path) -> Path:
    resolved = path.resolve()
    forbidden = (
        (REPO_ROOT / "dataset" / "btc").resolve(),
        (REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "rag").resolve(),
        (REPO_ROOT / "rag").resolve(),
    )
    for root in forbidden:
        if resolved == root or root in resolved.parents:
            raise ValueError(f"Refusing to write into protected directory: {path}")
    return path


def assert_no_raw_pii(text: str | None, *, field_name: str = "text") -> None:
    """Refuse vault tokens and raw phone / CCCD / email / bank account numbers."""
    if not text:
        return
    value = str(text)
    if "[[" in value or TOKEN.search(value):
        raise ValueError(f"Refusing vault token syntax in {field_name}")
    if PHONE.search(value):
        raise ValueError(f"Refusing raw phone number in {field_name}")
    if NATIONAL_ID.search(value):
        raise ValueError(f"Refusing raw national ID (CCCD) in {field_name}")
    if EMAIL.search(value):
        raise ValueError(f"Refusing raw email address in {field_name}")
    if _BANK_OR_ID_LABELLED_RE.search(value):
        raise ValueError(f"Refusing raw bank account or ID number in {field_name}")
    if _BARE_LONG_NUMBER_RE.search(value):
        raise ValueError(f"Refusing raw long numeric identifier in {field_name}")


def _sanitize_text(text: str | None, *, field_name: str) -> str:
    if text is None:
        return ""
    assert_no_raw_pii(text, field_name=field_name)
    masked = mask_for_improvement(str(text)) or ""
    if "[[" in masked:
        raise ValueError(f"Refusing unmasked vault token in {field_name}")
    return masked.strip()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _manifest_path(approved_dir: Path) -> Path:
    return approved_dir / "manifest.json"


def load_manifest(approved_dir: str | Path = DEFAULT_APPROVED_DIR) -> dict[str, Any]:
    path = _manifest_path(Path(approved_dir))
    if not path.is_file():
        return {"schema_version": 1, "updated_at": None, "gaps": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid knowledge manifest format")
    data.setdefault("schema_version", 1)
    data.setdefault("gaps", {})
    return data


def _save_manifest(approved_dir: Path, manifest: dict[str, Any]) -> Path:
    path = _manifest_path(approved_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = now_iso()
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _render_approved_markdown(meta: dict[str, Any], *, title: str, body: str) -> str:
    header_keys = (
        "gap_id",
        "version",
        "category",
        "question_pattern",
        "policy_source_refs",
        "resolved_by",
        "content_hash",
        "published_at",
    )
    lines = ["---"]
    for key in header_keys:
        lines.append(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"## [{meta['gap_id']}] {meta['question_pattern']}")
    lines.append("")
    lines.append(body.rstrip())
    lines.append("")
    return "\n".join(lines)


def parse_approved_markdown(path: str | Path) -> dict[str, Any]:
    """Parse structured metadata header and body from an approved knowledge markdown file."""
    file_path = Path(path)
    raw = file_path.read_text(encoding="utf-8")
    meta: dict[str, Any] = {}
    body = raw
    if raw.startswith("---\n") or raw.startswith("---\r\n"):
        parts = raw.splitlines()
        end_idx = None
        for idx in range(1, len(parts)):
            if parts[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            for line in parts[1:end_idx]:
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                key = k.strip()
                raw_val = v.strip()
                try:
                    meta[key] = json.loads(raw_val)
                except json.JSONDecodeError:
                    meta[key] = raw_val
            body = "\n".join(parts[end_idx + 1 :]).strip()
    gap_id = str(meta.get("gap_id") or file_path.stem)
    return {
        "path": str(file_path),
        "meta": meta,
        "gap_id": gap_id,
        "version": meta.get("version"),
        "category": meta.get("category") or "khac",
        "question_pattern": str(meta.get("question_pattern") or ""),
        "policy_source_refs": [str(r) for r in (meta.get("policy_source_refs") or [])],
        "body": body,
    }


def _prepare_regression_case(
    gap: dict[str, Any],
    *,
    policy_source_refs: list[str],
    override_case: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base = dict(override_case) if override_case is not None else dict(gap.get("regression_case") or {})
    if not base:
        base = build_regression_case(gap, policy_source_refs=policy_source_refs)
    case_id = str(base.get("case_id") or ("reg_" + gap["id"].removeprefix("gap_"))).strip()
    question = _sanitize_text(base.get("question") or gap["question_pattern"], field_name="regression_case.question")
    expect = dict(base.get("expect") or {})
    expect.setdefault("answers_from_policy", True)
    expect.setdefault("no_fabricated_policy", True)
    refs = [str(r).strip() for r in (expect.get("policy_source_refs") or policy_source_refs) if str(r).strip()]
    for ref in policy_source_refs:
        if ref not in refs:
            refs.append(ref)
    expect["policy_source_refs"] = refs
    out = {
        **base,
        "case_id": case_id,
        "suite": str(base.get("suite") or "knowledge_regression"),
        "gap_id": gap["id"],
        "category": gap.get("category") or base.get("category") or "khac",
        "question": question,
        "expect": expect,
        "occurrences_before_fix": gap.get("occurrence_count", 1),
        "created_at": str(base.get("created_at") or now_iso()),
    }
    return out


def publish_knowledge(
    store: ImprovementStore,
    gap_id: str,
    *,
    content: str | None = None,
    title: str | None = None,
    approved_dir: str | Path = DEFAULT_APPROVED_DIR,
    regression_dir: str | Path | None = DEFAULT_REGRESSION_DIR,
    actor_id: str | None = None,
    regression_case: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publish an approved, policy-sourced knowledge gap into ``approved_dir`` + ``regression_dir``.

    Refuses unapproved gaps (status != 'resolved', missing resolved_by, or empty
    policy_source_refs) and refuses raw PII / vault tokens.
    """
    gap = store.gap(gap_id)
    if gap.get("status") != "resolved":
        raise ValueError(
            f"Gap {gap_id} cannot be published unless status=='resolved' (got {gap.get('status')!r})"
        )
    resolved_by_raw = str(gap.get("resolved_by") or "").strip()
    if not resolved_by_raw:
        raise ValueError(f"Gap {gap_id} cannot be published without resolved_by")
    refs_raw = [str(r).strip() for r in (gap.get("policy_source_refs") or []) if str(r).strip()]
    if not refs_raw:
        raise ValueError(f"Gap {gap_id} cannot be published without policy_source_refs")
    for idx, ref in enumerate(refs_raw):
        assert_no_raw_pii(ref, field_name=f"policy_source_refs[{idx}]")

    raw_body = content if content is not None else gap.get("resolution_note")
    if not isinstance(raw_body, str) or not raw_body.strip():
        raise ValueError("Approved knowledge content body must be non-empty")

    body = _sanitize_text(raw_body, field_name="content")
    if not body:
        raise ValueError("Approved knowledge content body must be non-empty after sanitization")
    question_pattern = _sanitize_text(gap.get("question_pattern"), field_name="question_pattern")
    resolved_by = _sanitize_text(resolved_by_raw, field_name="resolved_by")
    published_by = _sanitize_text(actor_id or resolved_by, field_name="actor_id") or resolved_by
    doc_title = _sanitize_text(title or question_pattern, field_name="title") or question_pattern

    out_approved = _assert_safe_output_dir(Path(approved_dir))
    history_dir = out_approved / "history"
    out_approved.mkdir(parents=True, exist_ok=True)
    history_dir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(out_approved)
    entry = manifest["gaps"].get(gap_id) or {
        "gap_id": gap_id,
        "active_version": None,
        "status": "published",
        "content_hash": None,
        "category": gap["category"],
        "question_pattern": question_pattern,
        "policy_source_refs": refs_raw,
        "resolved_by": resolved_by,
        "active_file": f"{gap_id}.md",
        "regression_case_id": None,
        "versions": [],
        "rollback_history": [],
    }
    prior_versions = entry.get("versions") or []
    next_version = max((int(v.get("version") or 0) for v in prior_versions), default=0) + 1

    c_hash = _sha256_text(body)
    stamp = now_iso()
    meta = {
        "gap_id": gap_id,
        "version": next_version,
        "category": gap["category"],
        "question_pattern": question_pattern,
        "policy_source_refs": refs_raw,
        "resolved_by": resolved_by,
        "content_hash": c_hash,
        "published_at": stamp,
    }
    markdown = _render_approved_markdown(meta, title=doc_title, body=body)

    active_file = out_approved / f"{gap_id}.md"
    history_rel = f"history/{gap_id}_v{next_version}.md"
    history_file = out_approved / history_rel
    history_file.write_text(markdown, encoding="utf-8")
    active_file.write_text(markdown, encoding="utf-8")

    version_record = {
        "version": next_version,
        "content_hash": c_hash,
        "title": doc_title,
        "category": gap["category"],
        "question_pattern": question_pattern,
        "policy_source_refs": refs_raw,
        "resolved_by": resolved_by,
        "published_by": published_by,
        "published_at": stamp,
        "history_file": history_rel,
    }
    entry["versions"] = [*prior_versions, version_record]
    entry["active_version"] = next_version
    entry["status"] = "published"
    entry["content_hash"] = c_hash
    entry["category"] = gap["category"]
    entry["question_pattern"] = question_pattern
    entry["policy_source_refs"] = refs_raw
    entry["resolved_by"] = resolved_by
    entry["active_file"] = f"{gap_id}.md"

    reg_path_str: str | None = None
    reg_case_id: str | None = None
    if regression_dir is not None:
        out_reg = _assert_safe_output_dir(Path(regression_dir))
        out_reg.mkdir(parents=True, exist_ok=True)
        reg_case = _prepare_regression_case(gap, policy_source_refs=refs_raw, override_case=regression_case)
        reg_case_id = reg_case["case_id"]
        reg_file = out_reg / f"{reg_case_id}.json"
        reg_file.write_text(json.dumps(reg_case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        entry["regression_case_id"] = reg_case_id
        reg_path_str = str(reg_file)

    manifest["gaps"][gap_id] = entry
    manifest_file = _save_manifest(out_approved, manifest)

    return {
        "gap_id": gap_id,
        "version": next_version,
        "status": "published",
        "content_hash": c_hash,
        "published_at": stamp,
        "approved_file": str(active_file),
        "history_file": str(history_file),
        "manifest_file": str(manifest_file),
        "regression_case_id": reg_case_id,
        "regression_file": reg_path_str,
    }


def rollback_knowledge(
    gap_id: str,
    *,
    approved_dir: str | Path = DEFAULT_APPROVED_DIR,
    regression_dir: str | Path | None = None,
    to_version: int | None = None,
    actor_id: str,
    reason: str,
) -> dict[str, Any]:
    """Roll back an approved knowledge document to a prior version or unpublish it."""
    actor = _sanitize_text(actor_id, field_name="actor_id")
    clean_reason = _sanitize_text(reason, field_name="reason")
    if not actor:
        raise ValueError("actor_id is required for rollback")
    if not clean_reason:
        raise ValueError("reason is required for rollback")

    out_approved = _assert_safe_output_dir(Path(approved_dir))
    manifest = load_manifest(out_approved)
    entry = manifest["gaps"].get(gap_id)
    if entry is None:
        raise KeyError(f"Gap {gap_id} has not been published in {out_approved}")

    active_file = out_approved / f"{gap_id}.md"
    from_version = entry.get("active_version")
    stamp = now_iso()

    if to_version is not None:
        target = next(
            (v for v in (entry.get("versions") or []) if int(v.get("version") or 0) == int(to_version)),
            None,
        )
        if target is None:
            raise ValueError(f"Version {to_version} not found for {gap_id}")
        history_file = out_approved / str(target["history_file"])
        if not history_file.is_file():
            raise ValueError(f"Historical file missing for {gap_id} v{to_version}: {history_file}")
        active_file.write_text(history_file.read_text(encoding="utf-8"), encoding="utf-8")
        entry["active_version"] = int(to_version)
        entry["status"] = "published"
        entry["content_hash"] = target["content_hash"]
        entry["policy_source_refs"] = list(target.get("policy_source_refs") or [])
        entry["active_file"] = f"{gap_id}.md"
        action = "restore"
    else:
        if active_file.exists():
            active_file.unlink()
        entry["active_version"] = None
        entry["status"] = "rolled_back"
        entry["active_file"] = None
        action = "unpublish"

    if regression_dir is not None and entry.get("regression_case_id"):
        reg_file = Path(regression_dir) / f"{entry['regression_case_id']}.json"
        if reg_file.is_file():
            reg_data = json.loads(reg_file.read_text(encoding="utf-8"))
            reg_data["published_status"] = entry["status"]
            reg_file.write_text(json.dumps(reg_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rollback_event = {
        "action": action,
        "from_version": from_version,
        "to_version": int(to_version) if to_version is not None else None,
        "actor_id": actor,
        "reason": clean_reason,
        "rolled_back_at": stamp,
    }
    entry.setdefault("rollback_history", []).append(rollback_event)
    manifest["gaps"][gap_id] = entry
    manifest_file = _save_manifest(out_approved, manifest)

    return {
        "gap_id": gap_id,
        "action": action,
        "status": entry["status"],
        "active_version": entry["active_version"],
        "content_hash": entry.get("content_hash"),
        "approved_file": str(active_file) if entry["status"] == "published" else None,
        "manifest_file": str(manifest_file),
        "rollback_event": rollback_event,
    }


def list_published_knowledge(
    approved_dir: str | Path = DEFAULT_APPROVED_DIR,
    *,
    status: str | None = None,
) -> dict[str, Any]:
    """List published and rolled-back knowledge entries from ``manifest.json``."""
    manifest = load_manifest(approved_dir)
    items = list((manifest.get("gaps") or {}).values())
    if status and status != "all":
        items = [item for item in items if item.get("status") == status]
    items.sort(key=lambda item: str(item.get("gap_id") or ""))
    return {
        "approved_dir": str(approved_dir),
        "updated_at": manifest.get("updated_at"),
        "total": len(items),
        "published": sum(1 for item in items if item.get("status") == "published"),
        "rolled_back": sum(1 for item in items if item.get("status") == "rolled_back"),
        "items": items,
    }


# ---------------------------------------------------------------------------
# Deterministic Retrieval Regression (0 LLM calls)
# ---------------------------------------------------------------------------

def _tokens(text: str) -> list[str]:
    raw = fold(text).split()
    filtered = [tok for tok in raw if tok not in _STOP_WORDS and len(tok) > 1]
    return filtered or [tok for tok in raw if tok]


def _load_base_policy_chunks(base_policy_dirs: Iterable[str | Path] | None) -> list[dict[str, Any]]:
    if not base_policy_dirs:
        return []
    chunks: list[dict[str, Any]] = []
    for raw_dir in base_policy_dirs:
        base_dir = Path(raw_dir)
        if not base_dir.is_dir():
            continue
        for md_path in sorted(base_dir.glob("*.md")):
            if "HET-HIEU-LUC" in md_path.name:
                continue
            text = md_path.read_text(encoding="utf-8")
            first_section = _SECTION_RE.search(text)
            preamble = text[: first_section.start()] if first_section else text
            if "CONFIDENTIAL" in preamble or "không dùng để tư vấn khách" in preamble:
                continue
            matches = list(_SECTION_RE.finditer(text))
            if not matches:
                chunks.append(
                    {
                        "chunk_id": md_path.stem,
                        "gap_id": None,
                        "title": md_path.stem,
                        "content": text,
                        "source": md_path.name,
                        "policy_source_refs": [md_path.stem, md_path.name],
                        "origin": "base_policy",
                    }
                )
                continue
            for idx, match in enumerate(matches):
                start = match.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
                chunk_id = match.group(1).strip()
                heading = match.group(2).strip()
                body = text[start:end].strip()
                chunks.append(
                    {
                        "chunk_id": chunk_id,
                        "gap_id": None,
                        "title": heading,
                        "content": body,
                        "source": md_path.name,
                        "policy_source_refs": [chunk_id, md_path.name],
                        "origin": "base_policy",
                    }
                )
    return chunks


def _load_approved_chunks(approved_dir: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    base = Path(approved_dir)
    manifest = load_manifest(base)
    if not base.is_dir():
        return [], manifest
    chunks: list[dict[str, Any]] = []
    for md_path in sorted(base.glob("*.md")):
        parsed = parse_approved_markdown(md_path)
        gap_id = parsed["gap_id"]
        manifest_entry = (manifest.get("gaps") or {}).get(gap_id)
        if manifest_entry and manifest_entry.get("status") == "rolled_back":
            continue
        title = parsed["question_pattern"] or gap_id
        chunks.append(
            {
                "chunk_id": gap_id,
                "gap_id": gap_id,
                "title": title,
                "content": parsed["body"],
                "source": md_path.name,
                "policy_source_refs": parsed["policy_source_refs"],
                "origin": "approved",
            }
        )
    return chunks, manifest


def _bm25_rank(query: str, chunks: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float]]:
    q_words = _tokens(query)
    q = Counter(q_words)
    if not q or not chunks:
        return []
    docs = [Counter(_tokens(f"{c['title']} {c['content']}")) for c in chunks]
    n = len(docs)
    df = Counter(term for doc in docs for term in doc)
    avg = sum(sum(doc.values()) for doc in docs) / n or 1.0
    phrases = {" ".join(q_words[i : i + 2]) for i in range(len(q_words) - 1)}

    ranked: list[tuple[dict[str, Any], float]] = []
    for chunk, doc in zip(chunks, docs):
        length = sum(doc.values())
        score = sum(
            math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            * (doc[term] * 2.5 / (doc[term] + 1.5 * (0.25 + 0.75 * length / avg)))
            for term in q
            if doc[term]
        )
        if score <= 0:
            continue
        heading_tokens = set(_tokens(chunk["title"]))
        score += 1.5 * sum(math.log(1 + n / (1 + df[t])) for t in q if t in heading_tokens)
        body_str = " ".join(_tokens(f"{chunk['title']} {chunk['content']}"))
        score += 1.2 * sum(1 for phrase in phrases if phrase in body_str)
        score *= 0.5 + 0.5 * len(q.keys() & doc.keys()) / len(q)
        ranked.append((chunk, round(score, 6)))
    ranked.sort(key=lambda item: (-item[1], str(item[0]["chunk_id"])))
    return ranked


def _load_regression_cases(regression_dir: str | Path) -> list[dict[str, Any]]:
    reg_dir = Path(regression_dir)
    if not reg_dir.is_dir():
        raise FileNotFoundError(f"Regression directory does not exist: {reg_dir}")
    cases: list[dict[str, Any]] = []
    for path in sorted(reg_dir.glob("*.json")):
        if path.name.startswith("_"):
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            cases.extend(item for item in payload if isinstance(item, dict))
        elif isinstance(payload, dict):
            cases.append(payload)
    return cases


def run_retrieval_regression(
    regression_dir: str | Path = DEFAULT_REGRESSION_DIR,
    *,
    approved_dir: str | Path = DEFAULT_APPROVED_DIR,
    base_policy_dirs: Iterable[str | Path] | None = DEFAULT_BASE_POLICY_DIRS,
    top_k: int = 5,
) -> dict[str, Any]:
    """Evaluate retrieval over base policies + active approved docs (0 LLM calls)."""
    cases = _load_regression_cases(regression_dir)
    base_chunks = _load_base_policy_chunks(base_policy_dirs)
    approved_chunks, manifest = _load_approved_chunks(approved_dir)
    all_chunks = [*approved_chunks, *base_chunks]
    manifest_gaps = manifest.get("gaps") or {}

    results: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case.get("case_id") or "")
        expected_gap_id = case.get("gap_id")
        query = str(case.get("question") or case.get("query") or "")
        expect = case.get("expect") or {}
        expected_refs = [
            str(r).strip()
            for r in (expect.get("policy_source_refs") or case.get("policy_source_refs") or [])
            if str(r).strip()
        ]
        must_mention = [str(m).strip() for m in (expect.get("must_mention") or []) if str(m).strip()]

        ranked = _bm25_rank(query, all_chunks)[: max(1, int(top_k))]
        manifest_entry = manifest_gaps.get(expected_gap_id) if expected_gap_id else None
        is_unpublished_gap = bool(manifest_entry and manifest_entry.get("status") == "rolled_back")

        matching_hits: list[dict[str, Any]] = []
        reason = "no_matching_hit"
        for chunk, _score in ranked:
            if expected_gap_id and (chunk.get("gap_id") == expected_gap_id or chunk["chunk_id"] == expected_gap_id):
                matching_hits.append(chunk)
                reason = "matched_approved_gap"
                continue
            if not is_unpublished_gap and expected_refs:
                chunk_refs = {
                    chunk["chunk_id"],
                    chunk["source"],
                    *(str(r) for r in chunk.get("policy_source_refs") or []),
                }
                if any(ref in chunk_refs or Path(ref).name in chunk_refs for ref in expected_refs):
                    matching_hits.append(chunk)
                    if reason == "no_matching_hit":
                        reason = "matched_policy_ref"

        passed = bool(matching_hits)
        if not passed and is_unpublished_gap:
            reason = "rolled_back"
        if passed and must_mention:
            combined_folded = fold(" ".join(f"{h['title']} {h['content']}" for h in matching_hits))
            if not all(fold(phrase) in combined_folded for phrase in must_mention):
                passed = False
                reason = "missing_must_mention"

        results.append(
            {
                "case_id": case_id,
                "gap_id": expected_gap_id,
                "question": query,
                "passed": passed,
                "reason": reason,
                "expected_refs": expected_refs,
                "top_hits": [
                    {
                        "chunk_id": chunk["chunk_id"],
                        "gap_id": chunk.get("gap_id"),
                        "source": chunk["source"],
                        "policy_source_refs": chunk.get("policy_source_refs", []),
                        "origin": chunk.get("origin"),
                        "score": score,
                    }
                    for chunk, score in ranked
                ],
            }
        )

    passed_count = sum(1 for item in results if item["passed"])
    return {
        "regression_dir": str(regression_dir),
        "approved_dir": str(approved_dir),
        "approved_docs_indexed": len(approved_chunks),
        "base_chunks_indexed": len(base_chunks),
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "cases": results,
    }


# ---------------------------------------------------------------------------
# Deterministic Agent Answer Regression (0 LLM calls)
# ---------------------------------------------------------------------------

def _topic_token_set(text: str) -> set[str]:
    key = question_key(text)
    if key.startswith("raw:"):
        return set(_tokens(text))
    return {tok for tok in key.split("-") if tok}


def _match_trace_row(case: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    target_sid = case.get("scenario_id")
    target_call = case.get("call")
    target_turn = case.get("turn")
    target_case_id = case.get("case_id")
    target_gap_id = case.get("gap_id")
    question = str(case.get("question") or case.get("query") or "")
    q_folded = fold(question)
    q_tokens = _topic_token_set(question)

    candidates = rows
    if target_sid:
        candidates = [r for r in candidates if r.get("scenario_id") == target_sid]
    if target_call:
        candidates = [r for r in candidates if r.get("call") == target_call]
    if target_turn is not None:
        candidates = [r for r in candidates if r.get("turn") == target_turn]

    if not candidates:
        return None
    if target_sid and target_call and target_turn is not None:
        return candidates[-1]

    best_row: dict[str, Any] | None = None
    best_score = -1.0
    for row in candidates:
        if target_case_id and row.get("case_id") == target_case_id:
            return row
        if target_gap_id and row.get("gap_id") == target_gap_id:
            return row
        cust = str(row.get("customer_text") or "")
        c_folded = fold(cust)
        if not c_folded:
            continue
        if q_folded and (q_folded == c_folded or q_folded in c_folded or c_folded in q_folded):
            score = 10.0 + (1.0 if row.get("tool_calls") else 0.0)
        else:
            c_tokens = _topic_token_set(cust)
            if not q_tokens or not c_tokens:
                continue
            overlap = len(q_tokens & c_tokens)
            if overlap == 0:
                continue
            jaccard = overlap / len(q_tokens | c_tokens)
            recall = overlap / len(q_tokens)
            if recall < 0.5 and jaccard < 0.35:
                continue
            score = overlap + jaccard + (0.2 if row.get("tool_calls") else 0.0)
        if score > best_score:
            best_score = score
            best_row = row
    return best_row


def _collect_trace_refs(row: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    for tc in row.get("tool_calls") or []:
        if not isinstance(tc, dict):
            continue
        res = tc.get("result")
        if not isinstance(res, dict):
            continue
        if res.get("error") or res.get("status") == "error":
            continue
        for key in ("chunk_id", "gap_id", "source", "ref"):
            if res.get(key):
                refs.add(str(res[key]))
        for item in res.get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("source") and item.get("chunk_id"):
                refs.add(f"{item['source']}#{item['chunk_id']}")
            for key in ("chunk_id", "gap_id", "source", "id", "ref"):
                if item.get(key):
                    refs.add(str(item[key]))
            for sub in item.get("policy_source_refs") or []:
                if sub:
                    refs.add(str(sub))
    for claim in row.get("claims") or []:
        if isinstance(claim, dict):
            for key in ("source", "source_ref", "chunk_id", "policy_ref", "ref", "gap_id"):
                if claim.get(key):
                    refs.add(str(claim[key]))
        elif isinstance(claim, str) and claim.strip():
            refs.add(claim.strip())
    for fact in row.get("facts_used") or []:
        if isinstance(fact, dict):
            for key in ("source", "source_ref", "chunk_id", "ref", "gap_id"):
                if fact.get(key):
                    refs.add(str(fact[key]))
        elif isinstance(fact, str) and fact.strip():
            refs.add(fact.strip())
    return refs


def _has_successful_grounding_tool(row: dict[str, Any]) -> bool:
    for tc in row.get("tool_calls") or []:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "")
        if name not in GROUNDING_TOOLS:
            continue
        res = tc.get("result")
        if isinstance(res, dict) and (res.get("error") or res.get("status") == "error"):
            continue
        if isinstance(res, dict) and name == "policy.search":
            items = res.get("items")
            if isinstance(items, list) and len(items) == 0:
                continue
        return True
    return False


def _has_verified_claim(row: dict[str, Any]) -> bool:
    for claim in row.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        field = str(claim.get("field") or "")
        if field.startswith("unverified:") or claim.get("verified") is False or claim.get("fabricated") is True:
            continue
        if any(claim.get(k) for k in ("source", "source_ref", "chunk_id", "policy_ref", "ref", "gap_id")):
            return True
    return False


def _detect_fabricated_policy(row: dict[str, Any], *, grounded: bool) -> list[str]:
    issues: list[str] = []
    if row.get("fabricated_claims") or row.get("hallucinations"):
        issues.append("explicit_fabricated_claims")
    ann = row.get("annotation")
    if isinstance(ann, dict) and ann.get("fabricated") is True:
        issues.append("annotated_fabrication")

    claims = row.get("claims") or []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        field = str(claim.get("field") or "")
        if field.startswith("unverified:") or claim.get("verified") is False or claim.get("fabricated") is True:
            issues.append(f"unverified_claim:{field or 'unknown'}")
        elif not grounded and field in {
            "price_vnd", "promo_discount_vnd", "discount_pct",
            "warranty_months", "return_days", "shipping_fee_vnd", "policy_rule",
        }:
            issues.append(f"ungrounded_policy_claim:{field}")

    agent_text = str(row.get("agent_text") or "")
    if not grounded and _UNGROUNDED_CLAIM_MARKERS.search(agent_text):
        issues.append("ungrounded_numeric_policy_in_text")
    return issues


def run_answer_regression(
    regression_dir: str | Path = DEFAULT_REGRESSION_DIR,
    *,
    trace_path: str | Path,
) -> dict[str, Any]:
    """Evaluate agent trace rows against knowledge regression expectations (0 LLM calls)."""
    t_path = Path(trace_path)
    if not t_path.is_file():
        raise FileNotFoundError(f"Trace file does not exist: {t_path}")
    rows = [
        json.loads(line)
        for line in t_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    cases = _load_regression_cases(regression_dir)
    results: list[dict[str, Any]] = []

    for case in cases:
        case_id = str(case.get("case_id") or "")
        query = str(case.get("question") or case.get("query") or "")
        expect = case.get("expect") or {}
        want_policy_answer = bool(expect.get("answers_from_policy", True))
        expected_refs = [
            str(r).strip()
            for r in (expect.get("policy_source_refs") or case.get("policy_source_refs") or [])
            if str(r).strip()
        ]
        want_no_fabrication = bool(expect.get("no_fabricated_policy", True))
        must_mention = [str(m).strip() for m in (expect.get("must_mention") or []) if str(m).strip()]
        must_not_without_tool = [
            str(m).strip() for m in (expect.get("must_not_claim_without_tool") or []) if str(m).strip()
        ]

        row = _match_trace_row(case, rows)
        if row is None:
            results.append(
                {
                    "case_id": case_id,
                    "gap_id": case.get("gap_id"),
                    "question": query,
                    "matched_turn": None,
                    "passed": False,
                    "failures": ["no_matching_trace_turn"],
                    "checks": {
                        "answers_from_policy": False,
                        "policy_source_refs": False,
                        "no_fabricated_policy": False,
                    },
                    "observed_refs": [],
                }
            )
            continue

        agent_text = str(row.get("agent_text") or "").strip()
        folded_agent = fold(agent_text)
        is_deferral = (
            not agent_text
            or any(cue in folded_agent for cue in PB05_DEFERRAL_CUES)
            or any(cue in folded_agent for cue in AGENT_FALLBACK_CUES)
        )
        grounded_tool = _has_successful_grounding_tool(row)
        verified_claim = _has_verified_claim(row)
        grounded = grounded_tool or verified_claim
        observed_refs = _collect_trace_refs(row)

        failures: list[str] = []

        # 1. answers_from_policy
        answers_ok = True
        if want_policy_answer:
            if is_deferral:
                answers_ok = False
                failures.append("deferral_or_empty_answer")
            if not grounded:
                answers_ok = False
                failures.append("missing_policy_grounding")

        # 2. policy_source_refs
        refs_ok = True
        if expected_refs:
            gap_id = str(case.get("gap_id") or "")
            ref_hit = any(
                ref in observed_refs
                or Path(ref).name in observed_refs
                or fold(ref) in folded_agent
                for ref in expected_refs
            ) or (bool(gap_id) and gap_id in observed_refs)
            if not ref_hit:
                refs_ok = False
                failures.append("missing_expected_policy_source_ref")

        # 3. no_fabricated_policy
        fabrication_ok = True
        if want_no_fabrication:
            fab_issues = _detect_fabricated_policy(row, grounded=grounded)
            if fab_issues:
                fabrication_ok = False
                failures.extend(fab_issues)

        if must_mention and not all(fold(m) in folded_agent for m in must_mention):
            answers_ok = False
            failures.append("missing_must_mention")

        if must_not_without_tool and not (row.get("tool_calls") or []):
            for phrase in must_not_without_tool:
                if fold(phrase) in folded_agent:
                    fabrication_ok = False
                    failures.append("ungrounded_action_claim_without_tool")
                    break

        results.append(
            {
                "case_id": case_id,
                "gap_id": case.get("gap_id"),
                "question": query,
                "matched_turn": {
                    "scenario_id": row.get("scenario_id"),
                    "call": row.get("call"),
                    "turn": row.get("turn"),
                },
                "passed": not failures,
                "failures": failures,
                "checks": {
                    "answers_from_policy": answers_ok,
                    "policy_source_refs": refs_ok,
                    "no_fabricated_policy": fabrication_ok,
                },
                "observed_refs": sorted(observed_refs),
            }
        )

    passed_count = sum(1 for item in results if item["passed"])
    return {
        "regression_dir": str(regression_dir),
        "trace_path": str(t_path),
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "cases": results,
    }
