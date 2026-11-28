"""Human sampling, label import, and Human-LLM agreement for the BTC judge.

The organisers' protocol: draw at least 20 random ``(call, criterion)`` pairs that have both
an LLM verdict and a human verdict, then report Cohen's kappa or percentage agreement; a
kappa below 0.6 means the judge is not yet trustworthy and the errors must be analysed.

Three things this module refuses to do, because each one would make the number meaningless:

* **It never produces a human label.** There is no model call here at all. If no reviewer
  has filled the sheet in, ``agreement`` says so and reports nothing.
* **It never shows the reviewer the LLM's answer.** The exported sheet carries the rubric
  and the evidence packet, and no verdict, evidence or score from the judge -- an
  independent label is the whole point of the exercise.
* **It never reports a kappa it cannot compute.** With one label class on both sides the
  expected agreement is 1 and kappa is 0/0; that is reported as undefined with the reason,
  not rounded to 1.0 or 0.0.
"""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from ecommerce_callcenter_agent.evaluation.judge_context import (
    Rubric, canonical_json, sha256_text,
)

#: Columns of ``human_samples.csv``. The three the reviewer fills in come last; nothing in
#: this list carries the judge's opinion.
SAMPLE_COLUMNS = (
    "sample_id", "scenario_id", "call_id", "criterion_id", "variant_blind",
    "rubric_applies_to", "rubric_pass_if", "rubric_fail_examples", "evidence",
    "evidence_hash", "rubric_hash", "human_verdict", "human_evidence", "reviewer_id",
    "reviewed_at",
)

VERDICTS = ("PASS", "FAIL")
MIN_SAMPLES = 20


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------------------
# Sampling
# --------------------------------------------------------------------------------------


def judged_records(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only pairs with a real verdict. A gated or failed pair is not a sampling unit."""
    return [row for row in records
            if row.get("status") == "completed" and row.get("verdict") in VERDICTS]


@dataclass
class SamplingResult:
    manifest: dict[str, Any]
    rows: list[dict[str, Any]]


def draw_sample(records: Sequence[dict[str, Any]], *, count: int = MIN_SAMPLES,
                seed: int = 42, variants: Sequence[str] | None = None,
                rubric: Rubric | None = None) -> SamplingResult:
    """A reproducible uniform random sample of judged ``(call, criterion)`` pairs.

    Uniform over the whole eligible population -- not over the ones the judge passed, and
    not over the easy criteria. ``seed`` plus the population's hash is what makes the draw
    repeatable; both go in the manifest, so a reviewer can be handed the same 20 pairs
    again a month later.

    Stratified or adversarial extras are a *different* call with its own manifest; this
    function only ever returns the organisers' random sample.
    """
    population = judged_records(records)
    if variants:
        population = [row for row in population if row["variant"] in variants]
    population.sort(key=lambda row: (row["variant"], row["scenario_id"], row["call"],
                                     row["criterion_id"]))
    if count > len(population):
        raise ValueError(
            f"chỉ có {len(population)} cặp (call, criterion) đã chấm, không lấy được {count} mẫu")

    chosen = random.Random(seed).sample(population, count)
    chosen.sort(key=lambda row: (row["variant"], row["scenario_id"], row["call"],
                                 row["criterion_id"]))

    rows = [{"sample_id": f"S{index:03d}", **row} for index, row in enumerate(chosen, 1)]
    coverage_criterion: dict[str, int] = {}
    coverage_call: dict[str, int] = {}
    for row in rows:
        coverage_criterion[row["criterion_id"]] = coverage_criterion.get(row["criterion_id"], 0) + 1
        key = f"{row['variant']}/{row['call_id']}"
        coverage_call[key] = coverage_call.get(key, 0) + 1

    manifest = {
        "drawn_at": _utc_now(),
        "method": "uniform random over all judged (call, criterion) pairs",
        "seed": seed,
        "count": count,
        "meets_btc_minimum": count >= MIN_SAMPLES,
        "btc_minimum": MIN_SAMPLES,
        "population_size": len(population),
        "population_hash": sha256_text(canonical_json(
            [row["cache_key"] for row in population])),
        "variants": sorted({row["variant"] for row in population}),
        "rubric_hash": rows[0]["rubric_hash"] if rows else (rubric.sha256 if rubric else None),
        "prompt_version": rows[0]["prompt_version"] if rows else None,
        "judge_model_alias": rows[0]["judge_model"] if rows else None,
        "sample_ids": [row["sample_id"] for row in rows],
        # Identity only. The manifest is an artifact of the sampling step and must stay
        # safe to hand to a reviewer, so no LLM verdict or evidence is copied into it.
        "samples": [{key: row[key] for key in
                     ("sample_id", "variant", "scenario_id", "call_id", "call",
                      "criterion_id", "evidence_hash", "rubric_hash", "cache_key")}
                    for row in rows],
        "coverage_by_criterion": dict(sorted(coverage_criterion.items())),
        "coverage_by_call": dict(sorted(coverage_call.items())),
        "criteria_not_sampled": sorted(
            {row["criterion_id"] for row in population} - set(coverage_criterion)),
        "note": ("Bộ mẫu này KHÔNG chứa verdict/evidence của LLM. Người chấm làm việc độc "
                 "lập theo nguyên bản rubric."),
    }
    return SamplingResult(manifest=manifest, rows=rows)


def export_sheet(result: SamplingResult, *, rubric: Rubric, path: str | Path,
                 evidence_lookup: dict[tuple[str, str, str], str] | None = None) -> Path:
    """Write ``human_samples.csv``: rubric plus evidence, blank verdict columns.

    ``variant_blind`` is a stable alias (``A``/``B``) rather than ``full`` /
    ``baseline_no_memory``: a reviewer who knows which arm has memory is no longer blind,
    and the real variant stays in the judge results for the analysis.
    """
    aliases = {variant: chr(ord("A") + index) for index, variant in
               enumerate(sorted({row["variant"] for row in result.rows}))}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(SAMPLE_COLUMNS))
        writer.writeheader()
        for row in result.rows:
            criterion = rubric.by_id(row["criterion_id"])
            key = (row["variant"], row["call_id"], row["criterion_id"])
            evidence = (evidence_lookup or {}).get(key, "")
            writer.writerow({
                "sample_id": row["sample_id"], "scenario_id": row["scenario_id"],
                "call_id": row["call_id"], "criterion_id": row["criterion_id"],
                "variant_blind": aliases[row["variant"]],
                "rubric_applies_to": criterion.applies_to,
                "rubric_pass_if": criterion.pass_if,
                "rubric_fail_examples": " | ".join(criterion.fail_examples),
                "evidence": evidence, "evidence_hash": row["evidence_hash"],
                "rubric_hash": row["rubric_hash"],
                "human_verdict": "", "human_evidence": "", "reviewer_id": "",
                "reviewed_at": ""})
    result.manifest["variant_alias"] = aliases
    result.manifest["sheet"] = str(path.as_posix())
    return path


def export_review_markdown(result: SamplingResult, *, rubric: Rubric, path: str | Path,
                           evidence_lookup: dict[tuple[str, str, str], str]) -> Path:
    """A readable review sheet beside the CSV. Same content, no judge verdict either."""
    lines = ["# Phiếu chấm tay — LLM-as-a-Judge (BTC J01–J12)", "",
             f"- Rút mẫu: {result.manifest['drawn_at']}  ",
             f"- Seed: `{result.manifest['seed']}` — số mẫu: {result.manifest['count']}"
             f"/{result.manifest['population_size']} cặp đã chấm  ",
             f"- Rubric hash: `{result.manifest['rubric_hash']}`", "",
             "Điền `human_verdict` (PASS/FAIL), `human_evidence`, `reviewer_id` vào "
             "`human_annotations.csv`. Phiếu này **không** chứa kết quả của LLM judge.", ""]
    for row in result.rows:
        criterion = rubric.by_id(row["criterion_id"])
        evidence = evidence_lookup.get(
            (row["variant"], row["call_id"], row["criterion_id"]), "")
        lines += [
            f"## {row['sample_id']} — {row['criterion_id']} — {row['call_id']} "
            f"(nhóm {result.manifest.get('variant_alias', {}).get(row['variant'], '?')})",
            "", f"**applies_to:** {criterion.applies_to}", "",
            f"**pass_if:** {criterion.pass_if}", ""]
        if criterion.fail_examples:
            lines += ["**fail_examples:**", *[f"- {example}" for example in criterion.fail_examples], ""]
        lines += ["<details><summary>Bằng chứng</summary>", "", "```json", evidence, "```",
                  "", "</details>", "", "| human_verdict | human_evidence |", "|---|---|",
                  "|  |  |", ""]
    path = Path(path)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------------------


@dataclass
class ImportReport:
    labels: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    skipped_blank: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def import_human_labels(path: str | Path, result_rows: Sequence[dict[str, Any]],
                        *, manifest: dict[str, Any] | None = None) -> ImportReport:
    """Read a filled sheet and check it against the sample it was drawn from.

    Rejects, rather than guesses at: an unknown ``sample_id``, the same id twice, a verdict
    that is not PASS/FAIL, a blank ``human_evidence``, and a sheet whose rubric or evidence
    hash no longer matches the packet the reviewer was shown. The last one is what stops two
    different calls' labels being merged after a re-judge.
    """
    report = ImportReport()
    index = {row["sample_id"]: row for row in result_rows}
    expected_rubric = {row["rubric_hash"] for row in result_rows}

    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        report.errors.append(f"{path}: không có dòng nào")
        return report
    for column in ("sample_id", "human_verdict"):
        if column not in rows[0]:
            report.errors.append(f"{path}: thiếu cột {column!r}")
            return report

    for number, row in enumerate(rows, 2):
        sample_id = (row.get("sample_id") or "").strip()
        verdict = (row.get("human_verdict") or "").strip().upper()
        if not sample_id:
            report.errors.append(f"{path}:{number}: sample_id rỗng")
            continue
        if sample_id not in index:
            report.errors.append(
                f"{path}:{number}: sample_id {sample_id!r} không thuộc bộ mẫu đã rút")
            continue
        if sample_id in report.labels:
            report.errors.append(f"{path}:{number}: sample_id {sample_id!r} bị gán nhãn 2 lần")
            continue
        if not verdict:
            report.skipped_blank.append(sample_id)
            continue
        if verdict not in VERDICTS:
            report.errors.append(
                f"{path}:{number}: human_verdict {row.get('human_verdict')!r} "
                "phải là PASS hoặc FAIL")
            continue
        evidence = (row.get("human_evidence") or "").strip()
        if not evidence:
            report.errors.append(f"{path}:{number}: {sample_id} thiếu human_evidence")
            continue

        expected = index[sample_id]
        for column, value in (("criterion_id", expected["criterion_id"]),
                              ("call_id", expected["call_id"]),
                              ("evidence_hash", expected["evidence_hash"])):
            given = (row.get(column) or "").strip()
            if given and given != value:
                report.errors.append(
                    f"{path}:{number}: {sample_id} có {column}={given!r}, "
                    f"bộ mẫu ghi {value!r} — nhãn của cặp khác")
        given_rubric = (row.get("rubric_hash") or "").strip()
        if given_rubric and given_rubric not in expected_rubric:
            report.errors.append(
                f"{path}:{number}: {sample_id} chấm theo rubric_hash={given_rubric!r}, "
                f"khác rubric của lần chấm LLM")

        report.labels[sample_id] = {
            "sample_id": sample_id, "human_verdict": verdict, "human_evidence": evidence,
            "reviewer_id": (row.get("reviewer_id") or "").strip() or None,
            "reviewed_at": (row.get("reviewed_at") or "").strip() or None}

    if manifest:
        unexpected = sorted(set(report.labels) - set(manifest.get("sample_ids") or []))
        if unexpected:
            report.errors.append(
                "nhãn không có trong sampling_manifest: " + ", ".join(unexpected))
    return report


# --------------------------------------------------------------------------------------
# Agreement
# --------------------------------------------------------------------------------------


def cohens_kappa(pairs: Sequence[tuple[str, str]],
                 labels: Sequence[str] = VERDICTS) -> dict[str, Any]:
    """Cohen's kappa for two raters over ``pairs`` of ``(human, llm)`` labels.

    Returns the parts as well as the value, because the parts are what an error analysis
    needs. ``kappa`` is ``None`` when ``1 - Pe`` is zero -- both raters used a single label,
    so chance agreement is already total and the statistic is undefined. Reporting 1.0 there
    would claim perfect reliability from a degenerate distribution.
    """
    total = len(pairs)
    if total == 0:
        return {"n": 0, "observed_agreement": None, "expected_agreement": None,
                "kappa": None, "kappa_undefined_reason": "không có cặp nào để tính"}

    agree = sum(1 for human, llm in pairs if human == llm)
    observed = agree / total
    expected = 0.0
    for label in labels:
        human_share = sum(1 for human, _ in pairs if human == label) / total
        llm_share = sum(1 for _, llm in pairs if llm == label) / total
        expected += human_share * llm_share

    result: dict[str, Any] = {
        "n": total, "agree": agree, "disagree": total - agree,
        "observed_agreement": round(observed, 4),
        "expected_agreement": round(expected, 4)}
    if abs(1.0 - expected) < 1e-12:
        result.update(kappa=None, kappa_undefined_reason=(
            "phân bố nhãn suy biến: cả người và LLM chỉ dùng một nhãn, "
            "Pe = 1 nên (Po - Pe) / (1 - Pe) không xác định"))
    else:
        result["kappa"] = round((observed - expected) / (1.0 - expected), 4)
    return result


def confusion(pairs: Sequence[tuple[str, str]]) -> dict[str, int]:
    """PASS is the positive class. Named explicitly so the derived rates are unambiguous."""
    counts = {"human_PASS_llm_PASS": 0, "human_PASS_llm_FAIL": 0,
              "human_FAIL_llm_PASS": 0, "human_FAIL_llm_FAIL": 0}
    for human, llm in pairs:
        key = f"human_{human}_llm_{llm}"
        if key in counts:
            counts[key] += 1
    return counts


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 4)


def agreement(records: Sequence[dict[str, Any]], labels: dict[str, dict[str, Any]],
              sample_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Human-LLM agreement over the labelled part of the sample.

    A pair enters the calculation only when both sides produced a valid PASS/FAIL for the
    *same* ``(variant, call, criterion)`` and the same evidence packet. Everything excluded
    is counted and named, so the denominator can be audited.
    """
    by_sample = {row["sample_id"]: row for row in sample_rows}
    by_key = {(row["variant"], row["call_id"], row["criterion_id"]): row
              for row in records if row.get("status") == "completed"}

    pairs: list[tuple[str, str]] = []
    detail: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    for sample_id, label in sorted(labels.items()):
        sample = by_sample.get(sample_id)
        if sample is None:
            excluded.append({"sample_id": sample_id, "reason": "không có trong bộ mẫu"})
            continue
        key = (sample["variant"], sample["call_id"], sample["criterion_id"])
        llm = by_key.get(key)
        if llm is None:
            excluded.append({"sample_id": sample_id,
                             "reason": "không còn verdict LLM hợp lệ cho cặp này"})
            continue
        if llm["evidence_hash"] != sample["evidence_hash"]:
            excluded.append({"sample_id": sample_id,
                             "reason": "evidence packet đã thay đổi sau khi chấm tay"})
            continue
        if llm.get("verdict") not in VERDICTS:
            excluded.append({"sample_id": sample_id, "reason": "verdict LLM không hợp lệ"})
            continue
        pairs.append((label["human_verdict"], llm["verdict"]))
        detail.append({
            "sample_id": sample_id, "variant": sample["variant"],
            "scenario_id": sample["scenario_id"], "call_id": sample["call_id"],
            "criterion_id": sample["criterion_id"],
            "human_verdict": label["human_verdict"], "llm_verdict": llm["verdict"],
            "agree": label["human_verdict"] == llm["verdict"],
            "human_evidence": label["human_evidence"], "llm_evidence": llm.get("evidence"),
            "reviewer_id": label.get("reviewer_id"),
            "evidence_hash": sample["evidence_hash"]})

    matrix = confusion(pairs)
    stats = cohens_kappa(pairs)
    true_pass = matrix["human_PASS_llm_PASS"]
    false_pass = matrix["human_FAIL_llm_PASS"]
    false_fail = matrix["human_PASS_llm_FAIL"]
    true_fail = matrix["human_FAIL_llm_FAIL"]

    report: dict[str, Any] = {
        "computed_at": _utc_now(),
        "positive_class": "PASS",
        "labels_imported": len(labels),
        "pairs_used": stats["n"],
        "meets_btc_minimum": stats["n"] >= MIN_SAMPLES,
        "btc_minimum": MIN_SAMPLES,
        "excluded": excluded,
        "exclusion_rule": ("chỉ dùng cặp có đồng thời verdict người (PASS/FAIL) và verdict "
                           "LLM status=completed trên cùng evidence packet"),
        **{key: stats[key] for key in
           ("observed_agreement", "expected_agreement", "kappa") if key in stats},
        "kappa_undefined_reason": stats.get("kappa_undefined_reason"),
        "confusion_matrix": matrix,
        "false_pass": false_pass,
        "false_fail": false_fail,
        "false_pass_rate": _ratio(false_pass, false_pass + true_fail),
        "false_fail_rate": _ratio(false_fail, false_fail + true_pass),
        "precision_pass": _ratio(true_pass, true_pass + false_pass),
        "recall_pass": _ratio(true_pass, true_pass + false_fail),
        "reliable_at_0_6": None if stats.get("kappa") is None else stats["kappa"] >= 0.6,
        "pairs": detail,
    }
    precision, recall = report["precision_pass"], report["recall_pass"]
    report["f1_pass"] = (
        None if precision is None or recall is None or precision + recall == 0
        else round(2 * precision * recall / (precision + recall), 4))
    if stats["n"] < MIN_SAMPLES:
        report["warning"] = (
            f"chỉ có {stats['n']} cặp có cả nhãn người và verdict LLM; BTC yêu cầu ≥ "
            f"{MIN_SAMPLES}. Human Alignment CHƯA hoàn thành.")
    return report


def disagreement_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Every pair the two raters split on, with both sides' evidence for the analysis."""
    return [dict(pair, disagreement_type=(
        "false_pass" if pair["llm_verdict"] == "PASS" else "false_fail"))
        for pair in report.get("pairs", []) if not pair["agree"]]


def pending_notice(result: SamplingResult) -> dict[str, Any]:
    """Recorded when a sample is exported but nobody has labelled it yet."""
    return {
        "status": "pending_human_review",
        "exported_at": result.manifest["drawn_at"],
        "samples": result.manifest["count"],
        "btc_minimum": MIN_SAMPLES,
        "human_alignment_complete": False,
        "kappa": None,
        "reason": ("Chưa có nhãn người thật. Không sinh nhãn bằng LLM và không báo cáo "
                   "Cohen's kappa khi chưa có người chấm."),
    }


def write_json(path: str | Path, payload: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path
