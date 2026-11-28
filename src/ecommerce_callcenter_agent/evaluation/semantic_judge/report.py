"""Writing a judge run down: artifacts under the run dir, and a report a person can read.

Everything lands in ``<run_dir>/semantic_judge/`` so a judge run never overwrites the trace
it judged, and never touches ``<run_dir>/judge/`` where the organisers' PASS/FAIL harness
keeps its own output.

The summary deliberately reports three numbers side by side for every criterion: how many
journeys were evaluated, how many were not applicable, and how many were short of evidence.
A mean score over only the evaluated journeys is the honest number, and it is meaningless
without knowing how many journeys it left out.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any, Iterable, Sequence

from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import SemanticRubric


def judge_dir(run_dir: str | Path) -> Path:
    path = Path(run_dir) / "semantic_judge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def results_path(run_dir: str | Path) -> Path:
    return judge_dir(run_dir) / "judge_results.jsonl"


def findings_path(run_dir: str | Path) -> Path:
    return judge_dir(run_dir) / "findings.jsonl"


def cache_dir(run_dir: str | Path) -> Path:
    return judge_dir(run_dir) / "cache"


def load_results(run_dir: str | Path) -> list[dict[str, Any]]:
    path = results_path(run_dir)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def write_results(run_dir: str | Path, results: Iterable[dict[str, Any]]) -> Path:
    path = results_path(run_dir)
    with path.open("w", encoding="utf-8") as handle:
        for row in results:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


def write_findings(run_dir: str | Path, results: Sequence[dict[str, Any]]) -> Path:
    path = findings_path(run_dir)
    with path.open("w", encoding="utf-8") as handle:
        for row in results:
            for finding in row.get("findings") or []:
                handle.write(json.dumps(finding, ensure_ascii=False) + "\n")
    return path


def summarise(results: Sequence[dict[str, Any]], rubric: SemanticRubric) -> dict[str, Any]:
    """Per-criterion status counts and mean score, plus cause and routing distributions."""
    per_criterion: dict[str, dict[str, Any]] = {}
    for criterion in rubric.criteria:
        rows = [entry for row in results for entry in row.get("criteria") or []
                if entry.get("criterion_id") == criterion.id]
        scores = [entry["score"] for entry in rows
                  if entry.get("status") == "evaluated" and entry.get("score") is not None]
        statuses = Counter(entry.get("status") for entry in rows)
        per_criterion[criterion.id] = {
            "name": criterion.name,
            "journeys": len(rows),
            "evaluated": statuses.get("evaluated", 0),
            "not_applicable": statuses.get("not_applicable", 0),
            "insufficient_evidence": statuses.get("insufficient_evidence", 0),
            "error": statuses.get("error", 0),
            "mean_score": round(mean(scores), 2) if scores else None,
            "min_score": min(scores) if scores else None,
            "findings": sum(len([finding for finding in row.get("findings") or []
                                 if finding.get("criterion_id") == criterion.id])
                            for row in results),
        }
    findings = [finding for row in results for finding in row.get("findings") or []]
    usage_totals: dict[str, Any] = defaultdict(int)
    cost = 0.0
    cost_known = False
    for row in results:
        usage = row.get("usage") or {}
        for key in ("model_calls", "cache_hits", "input_tokens", "output_tokens",
                    "total_tokens"):
            usage_totals[key] += int(usage.get(key) or 0)
        if usage.get("estimated_cost_usd") is not None:
            cost += float(usage["estimated_cost_usd"])
            cost_known = True
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rubric_version": rubric.version,
        "rubric_hash": rubric.source_hash,
        "journeys": len(results),
        "criteria": per_criterion,
        "findings_total": len(findings),
        "findings_by_cause": dict(Counter(finding.get("cause") for finding in findings)),
        "findings_by_routing": dict(Counter(finding.get("routing")
                                            for finding in findings)),
        "findings_by_confirmation": dict(Counter(finding.get("confirmation")
                                                 for finding in findings)),
        "findings_by_severity": dict(Counter(finding.get("severity")
                                             for finding in findings)),
        "rejected_findings": sum(len(row.get("rejected") or []) for row in results),
        "errors": sum(len(row.get("errors") or []) for row in results),
        "usage": {**usage_totals,
                  "estimated_cost_usd": round(cost, 6) if cost_known else None},
    }


def write_summary(run_dir: str | Path, results: Sequence[dict[str, Any]],
                  rubric: SemanticRubric, manifest: dict[str, Any] | None = None
                  ) -> tuple[Path, dict[str, Any]]:
    summary = summarise(results, rubric)
    if manifest:
        summary["run"] = manifest
    path = judge_dir(run_dir) / "judge_summary.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return path, summary


def _table(rows: Sequence[Sequence[str]], header: Sequence[str]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def render_markdown(results: Sequence[dict[str, Any]], rubric: SemanticRubric,
                    summary: dict[str, Any]) -> str:
    lines = [
        "# Báo cáo LLM-as-a-Judge ngữ nghĩa (J01–J10)",
        "",
        f"- Rubric: `{rubric.version}` (`{rubric.source_hash[:12]}`)",
        f"- Hành trình đã chấm: {summary['journeys']}",
        f"- Finding hợp lệ: {summary['findings_total']}; bị loại vì bằng chứng không tồn "
        f"tại: {summary['rejected_findings']}; lỗi mô hình: {summary['errors']}",
        "",
        "> Điểm trong báo cáo này là chẩn đoán nội bộ. Nó KHÔNG phải điểm của ban tổ chức "
        "và không thay thế `evals/reference_eval.py`.",
        "",
        "## 1. Theo tiêu chí",
        "",
    ]
    rows = []
    for criterion_id, data in summary["criteria"].items():
        rows.append([
            criterion_id, data["name"],
            str(data["evaluated"]), str(data["not_applicable"]),
            str(data["insufficient_evidence"]),
            "—" if data["mean_score"] is None else f"{data['mean_score']}",
            "—" if data["min_score"] is None else str(data["min_score"]),
            str(data["findings"])])
    lines += _table(rows, ["ID", "Tiêu chí", "Đã chấm", "N/A", "Thiếu bằng chứng",
                           "Điểm TB", "Thấp nhất", "Finding"])
    lines += ["", "## 2. Quy nguyên nhân", ""]
    lines += _table([[cause, str(count)] for cause, count
                     in sorted(summary["findings_by_cause"].items())],
                    ["Nguyên nhân", "Số finding"])
    lines += ["", "### Đích xử lý", ""]
    lines += _table([[routing, str(count)] for routing, count
                     in sorted(summary["findings_by_routing"].items())],
                    ["Đích", "Số finding"])
    lines += ["", "### Mức xác nhận", ""]
    lines += _table([[key, str(count)] for key, count
                     in sorted(summary["findings_by_confirmation"].items())],
                    ["Mức", "Số finding"])

    lines += ["", "## 3. Finding theo hành trình", ""]
    for row in results:
        scores = ", ".join(
            f"{entry['criterion_id']}={entry['score']}" for entry in row.get("criteria") or []
            if entry.get("status") == "evaluated" and entry.get("score") is not None)
        lines += [f"### {row['journey_id']}", "",
                  f"- nguồn: {row.get('source')}, calls: {', '.join(row.get('calls') or [])}",
                  f"- điểm: {scores or '—'}"]
        findings = row.get("findings") or []
        if not findings:
            lines.append("- không có finding")
        for finding in findings:
            lines += [
                f"- **{finding['criterion_id']}** · `{finding['cause']}` "
                f"({finding['confirmation']}, {finding['severity']}) → "
                f"{finding['routing']}",
                f"  - quan sát: {finding['observed']}",
                f"  - kỳ vọng: {finding['expected']}",
                f"  - bằng chứng: {', '.join(finding['evidence_refs'])}",
                f"  - đề xuất: {finding['recommended_action']}",
            ]
            for note in finding.get("attribution_notes") or []:
                lines.append(f"  - ghi chú quy nguyên nhân: {note}")
        lines.append("")
    rejected = [item for row in results for item in row.get("rejected") or []]
    if rejected:
        lines += ["## 4. Finding bị loại (bằng chứng không tồn tại)", ""]
        lines += _table([[item.get("criterion_id") or "—", item.get("journey_id") or "—",
                          ", ".join(item.get("unknown_refs") or []),
                          (item.get("observed") or "")[:120]] for item in rejected],
                        ["Tiêu chí", "Hành trình", "Ref không có", "Nội dung"])
    return "\n".join(lines) + "\n"


def write_report(run_dir: str | Path, results: Sequence[dict[str, Any]],
                 rubric: SemanticRubric, summary: dict[str, Any]) -> Path:
    path = judge_dir(run_dir) / "judge_report.md"
    path.write_text(render_markdown(results, rubric, summary), encoding="utf-8")
    return path


def write_manifest(run_dir: str | Path, manifest: dict[str, Any]) -> Path:
    path = judge_dir(run_dir) / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
