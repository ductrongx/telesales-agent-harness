#!/usr/bin/env python
"""Build a blinded labelling pack so a person can check the judge, and score it afterwards.

    build:  .\\.venv\\Scripts\\python.exe scripts/judge/judge_label_pack.py build \\
                --run-dir runs/llm-judge-development/judge-m2-full --source-run runs/judge-m2 \\
                --run-dir runs/llm-judge-development/sim-dev-01 \\
                --count 24 --out runs/llm-judge-development/calibration/pack-01
    score:  .\\.venv\\Scripts\\python.exe scripts/judge/judge_label_pack.py score \\
                --pack runs/llm-judge-development/calibration/pack-01

Why blinded. Finding precision and attribution accuracy are the two numbers the judge cannot
produce about itself. A labeller who sees the judge's cause will anchor on it, and the
resulting "agreement" would measure suggestibility, not accuracy. So the readable pack shows
the criterion, the quoted evidence and the behaviour claimed -- and nothing else. The judge's
own score, cause, severity, confirmation and rationale go into ``_key/key.json``, which the
scorer reads and the labeller does not open.

Why no model does this labelling. An LLM standing in for the human would make the number a
measurement of two models agreeing, which is exactly what the question is asking about. This
script has no model call anywhere in it, by design: if no human labels exist, ``score``
reports that and stops rather than filling the gap.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

#: BTC's own agreement protocol asks for at least 20 pairs; the same floor applies here.
MIN_SAMPLES = 20

FINDING_FIELDS = ["item_id", "real_defect", "cause", "severity", "reviewer_id", "note"]
SCORE_FIELDS = ["item_id", "score", "reviewer_id", "note"]


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _read_jsonl(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _item_id(finding: dict) -> str:
    return "it_" + hashlib.sha256(
        f"{finding['journey_id']}|{finding['finding_id']}".encode()).hexdigest()[:12]


# --------------------------------------------------------------------------------------
# Sampling
# --------------------------------------------------------------------------------------


def stratified_sample(findings: Sequence[dict], *, count: int, seed: int) -> list[dict]:
    """A spread over criteria, causes and confirmation levels, not the first N.

    Round-robin over strata keyed by ``(criterion, cause, confirmation)``: the rare strata --
    a verified harness defect, the single knowledge gap -- are the ones worth a human's time,
    and a uniform draw over 99 findings would mostly return ``agent_reasoning``.
    """
    strata: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for finding in findings:
        strata[(finding["criterion_id"], finding["cause"],
                finding["confirmation"])].append(finding)
    rng = random.Random(seed)
    for bucket in strata.values():
        rng.shuffle(bucket)
    order = sorted(strata, key=lambda key: (len(strata[key]), key))
    chosen: list[dict] = []
    while len(chosen) < count:
        progressed = False
        for key in order:
            if strata[key]:
                chosen.append(strata[key].pop())
                progressed = True
                if len(chosen) == count:
                    break
        if not progressed:
            break
    return chosen


# --------------------------------------------------------------------------------------
# Evidence quoting
# --------------------------------------------------------------------------------------


def _packets(run_dirs: Sequence[tuple[Path, str | None]], variant: str) -> dict[str, Any]:
    """journey_id -> evidence packet, rebuilt from the trace (pure function of it)."""
    from ecommerce_callcenter_agent.evaluation.semantic_judge import evidence as E
    from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA

    packets: dict[str, Any] = {}
    for run_dir, source in run_dirs:
        target = Path(source) if source else run_dir
        for journey in TA.load_journeys(target, variant=variant):
            packets[journey.journey_id] = E.build_packet(journey)
    return packets


def quoted_evidence(packet, refs: Iterable[str]) -> list[str]:
    """The packet lines the finding cites, verbatim, in packet order."""
    from ecommerce_callcenter_agent.evaluation.semantic_judge.evidence import normalise_ref

    wanted = {normalise_ref(ref) for ref in refs}
    lines: list[str] = []
    for line in packet.text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("["):
            continue
        ref = stripped[1:stripped.find("]")] if "]" in stripped else ""
        if normalise_ref(ref) in wanted:
            lines.append(stripped)
    return lines


# --------------------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------------------


def command_build(args: argparse.Namespace) -> int:
    from ecommerce_callcenter_agent.evaluation.semantic_judge.contracts import CAUSES
    from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import load_rubric

    rubric = load_rubric()
    run_dirs: list[tuple[Path, str | None]] = []
    sources = list(args.source_run or [])
    for index, run_dir in enumerate(args.run_dir):
        run_dirs.append((Path(run_dir),
                         sources[index] if index < len(sources) else None))

    results: list[dict] = []
    for run_dir, _ in run_dirs:
        path = Path(run_dir) / "semantic_judge" / "judge_results.jsonl"
        if not path.exists():
            raise SystemExit(f"{path} không tồn tại; chạy scripts/judge/run_judge_eval.py trước")
        results.extend(_read_jsonl(path))

    findings = [finding for row in results for finding in row.get("findings") or []]
    model_findings = [finding for finding in findings
                      if not str(finding["finding_id"]).startswith("sjr_")]
    sample = stratified_sample(model_findings, count=args.count, seed=args.seed)
    if not sample:
        raise SystemExit("không có finding nào để chấm")

    packets = _packets(run_dirs, args.variant)
    out = Path(args.out)
    (out / "items").mkdir(parents=True, exist_ok=True)
    (out / "_key").mkdir(parents=True, exist_ok=True)

    key: dict[str, Any] = {"rubric_version": rubric.version,
                           "rubric_hash": rubric.source_hash, "items": {}}
    rows: list[dict] = []
    score_pairs: dict[tuple[str, str], dict] = {}
    for position, finding in enumerate(sample, 1):
        item_id = _item_id(finding)
        packet = packets.get(finding["journey_id"])
        if packet is None:
            raise SystemExit(f"không rebuild được evidence cho {finding['journey_id']}")
        criterion = rubric.by_id(finding["criterion_id"])
        quotes = quoted_evidence(packet, finding["evidence_refs"])
        body = [
            f"# Mẫu {position:02d} · `{item_id}`",
            "",
            f"- Hành trình: `{finding['journey_id']}`  ·  call `{finding.get('call')}`"
            f"  ·  lượt `{finding.get('turn')}`",
            f"- Tiêu chí: **{criterion.id} — {criterion.name}**",
            "",
            "## Tiêu chí nói gì",
            "",
            criterion.question,
            "",
            "## Hành vi bị nêu (cần bạn xác nhận đúng/sai)",
            "",
            f"- Quan sát: {finding['observed']}",
            f"- Kỳ vọng: {finding['expected']}",
            "",
            "## Bằng chứng được dẫn (nguyên văn từ trace, đã che PII)",
            "",
            *(f"```\n{line}\n```" for line in quotes),
            "",
            "## Bạn điền vào `labels_findings.csv`",
            "",
            "| cột | giá trị |",
            "|---|---|",
            "| `real_defect` | `yes` nếu đây đúng là một thiếu sót thật; `no` nếu không "
            "phải; `unclear` nếu bằng chứng không đủ để bạn kết luận |",
            "| `cause` | chọn MỘT nhãn: " + ", ".join(f"`{cause}`" for cause in CAUSES) + " |",
            "| `severity` | `low` / `medium` / `high` |",
            "| `note` | vì sao, một hai câu |",
            "",
            "> Tài liệu này KHÔNG chứa kết luận của judge (điểm, nguyên nhân, mức nghiêm "
            "trọng). Đừng mở `_key/` trước khi chấm xong.",
        ]
        (out / "items" / f"{position:02d}_{item_id}.md").write_text(
            "\n".join(body) + "\n", encoding="utf-8")
        rows.append({"item_id": item_id, "real_defect": "", "cause": "", "severity": "",
                     "reviewer_id": "", "note": ""})
        key["items"][item_id] = {
            "finding_id": finding["finding_id"],
            "journey_id": finding["journey_id"],
            "criterion_id": finding["criterion_id"],
            "judge_cause": finding["cause"],
            "judge_suspected_cause": finding["suspected_cause"],
            "judge_confirmation": finding["confirmation"],
            "judge_severity": finding["severity"],
            "judge_score": finding.get("score"),
            "evidence_refs": finding["evidence_refs"],
            "evidence_quoted": len(quotes),
            "routing": finding["routing"],
        }
        score_pairs[(finding["journey_id"], finding["criterion_id"])] = finding

    # Criterion-level score labelling: the same journeys, judged 0-4 by the person, with the
    # whole packet available. Separate file because it is a different question.
    score_rows: list[dict] = []
    for (journey_id, criterion_id), finding in sorted(score_pairs.items()):
        item_id = "sc_" + hashlib.sha256(
            f"{journey_id}|{criterion_id}".encode()).hexdigest()[:12]
        packet = packets[journey_id]
        criterion = rubric.by_id(criterion_id)
        judge_score = next(
            (entry.get("score") for row in results if row["journey_id"] == journey_id
             for entry in row.get("criteria") or []
             if entry["criterion_id"] == criterion_id), None)
        safe = journey_id.replace("#", "_").replace("@", "_").replace(":", "_")
        packet_file = out / "journeys" / f"{safe}.md"
        packet_file.parent.mkdir(parents=True, exist_ok=True)
        packet_file.write_text(
            f"# Bằng chứng đầy đủ · `{journey_id}`\n\n```\n{packet.text}\n```\n",
            encoding="utf-8")
        score_rows.append({"item_id": item_id, "score": "", "reviewer_id": "", "note": ""})
        key["items"][item_id] = {
            "kind": "criterion_score", "journey_id": journey_id,
            "criterion_id": criterion_id, "judge_score": judge_score,
            "packet": str(packet_file.relative_to(out)),
            "criterion_name": criterion.name,
        }

    with (out / "labels_findings.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FINDING_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    with (out / "labels_scores.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SCORE_FIELDS)
        writer.writeheader()
        writer.writerows(score_rows)
    (out / "_key" / "key.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")

    strata = Counter((finding["criterion_id"], finding["cause"]) for finding in sample)
    readme = [
        "# Bộ chấm độc lập cho LLM judge ngữ nghĩa",
        "",
        f"- Mẫu finding: **{len(rows)}** (tối thiểu cần {MIN_SAMPLES})",
        f"- Mẫu điểm tiêu chí: **{len(score_rows)}**",
        f"- Rubric: `{rubric.version}` (`{rubric.source_hash[:12]}`)",
        "",
        "## Cách chấm",
        "",
        "1. Đọc `items/*.md` theo thứ tự. Mỗi tệp có tiêu chí, hành vi bị nêu và bằng chứng "
        "nguyên văn.",
        "2. Điền `labels_findings.csv`: `real_defect`, `cause`, `severity`, `reviewer_id`, "
        "`note`.",
        "3. Nếu chấm cả điểm tiêu chí: đọc `journeys/*.md` (bằng chứng đầy đủ của hành "
        "trình) rồi điền `labels_scores.csv` với điểm 0–4 của bạn.",
        "4. Chạy `scripts/judge/judge_label_pack.py score --pack <thư mục này>`.",
        "",
        "## Hai điều quan trọng",
        "",
        "- `_key/` chứa kết luận của judge. **Không mở trước khi chấm xong** — nếu đọc "
        "trước, con số đo được chỉ là mức bạn bị neo theo judge, không phải độ đúng của judge.",
        "- Trả lời `unclear` là một đáp án hợp lệ và hữu ích. Nó nói rằng bằng chứng không "
        "đủ, và đó chính là thứ cần biết.",
        "",
        "## Thang điểm 0–4",
        "",
        "```",
        rubric.scale_text,
        "```",
        "",
        "## Phân bố mẫu (tiêu chí × nguyên nhân do judge gán, chỉ để kiểm tra độ đa dạng)",
        "",
        "| Tiêu chí | Nguyên nhân | Số mẫu |",
        "|---|---|---|",
        *(f"| {criterion} | {cause} | {count} |"
          for (criterion, cause), count in sorted(strata.items())),
    ]
    (out / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")

    print(json.dumps({
        "pack": str(out), "finding_items": len(rows), "score_items": len(score_rows),
        "meets_minimum": len(rows) >= MIN_SAMPLES,
        "strata": {f"{criterion}/{cause}": count
                   for (criterion, cause), count in sorted(strata.items())},
        "note": "chưa có nhãn người; chạy 'score' sau khi điền CSV",
    }, ensure_ascii=False, indent=2))
    return 0


# --------------------------------------------------------------------------------------
# score
# --------------------------------------------------------------------------------------


def _labels(path: Path, fields: Sequence[str]) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [row for row in csv.DictReader(handle)]
    return [row for row in rows
            if any((row.get(field) or "").strip() for field in fields
                   if field not in ("item_id", "reviewer_id", "note"))]


def weighted_kappa(pairs: Sequence[tuple[int, int]], *, categories: int = 5) -> dict[str, Any]:
    """Quadratic-weighted kappa for ordered 0-4 scores.

    Ordered scores need the weighting: being one point apart is not the same mistake as
    being four points apart, and plain Cohen's kappa cannot tell those apart.
    """
    total = len(pairs)
    if total == 0:
        return {"n": 0, "kappa_quadratic": None,
                "undefined_reason": "không có cặp nào để tính"}
    weight = [[((i - j) ** 2) / ((categories - 1) ** 2) for j in range(categories)]
              for i in range(categories)]
    observed = [[0.0] * categories for _ in range(categories)]
    for human, llm in pairs:
        observed[human][llm] += 1 / total
    human_share = [sum(1 for human, _ in pairs if human == value) / total
                   for value in range(categories)]
    llm_share = [sum(1 for _, llm in pairs if llm == value) / total
                 for value in range(categories)]
    numerator = sum(weight[i][j] * observed[i][j]
                    for i in range(categories) for j in range(categories))
    denominator = sum(weight[i][j] * human_share[i] * llm_share[j]
                      for i in range(categories) for j in range(categories))
    exact = sum(1 for human, llm in pairs if human == llm)
    within = sum(1 for human, llm in pairs if abs(human - llm) <= 1)
    result = {"n": total, "exact_agreement": round(exact / total, 4),
              "within_one_point": round(within / total, 4),
              "mean_abs_error": round(sum(abs(h - l) for h, l in pairs) / total, 3)}
    if denominator == 0:
        result.update(kappa_quadratic=None, undefined_reason=(
            "phân bố suy biến: chênh lệch kỳ vọng bằng 0 nên kappa không xác định"))
    else:
        result["kappa_quadratic"] = round(1 - numerator / denominator, 4)
    return result


def command_score(args: argparse.Namespace) -> int:
    from ecommerce_callcenter_agent.evaluation.judge_alignment import cohens_kappa
    from ecommerce_callcenter_agent.evaluation.semantic_judge.contracts import CAUSES

    pack = Path(args.pack)
    key = json.loads((pack / "_key" / "key.json").read_text(encoding="utf-8"))
    finding_labels = _labels(pack / "labels_findings.csv", FINDING_FIELDS)
    score_labels = _labels(pack / "labels_scores.csv", SCORE_FIELDS)

    if not finding_labels and not score_labels:
        payload = {
            "pack": str(pack),
            "status": "BLOCKED",
            "reason": ("chưa có nhãn người nào trong labels_findings.csv hoặc "
                       "labels_scores.csv"),
            "items_waiting": len([item for item in key["items"].values()
                                  if item.get("kind") != "criterion_score"]),
            "finding_precision": None, "attribution_accuracy": None,
            "measured_with_an_llm_instead": False,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2)
                                      + "\n", encoding="utf-8")
        return 5

    verdicts = Counter()
    cause_pairs: list[tuple[str, str]] = []
    severity_pairs: list[tuple[str, str]] = []
    by_confirmation: dict[str, Counter] = defaultdict(Counter)
    unknown: list[str] = []
    detail: list[dict] = []
    for row in finding_labels:
        item = key["items"].get(row["item_id"])
        if item is None:
            unknown.append(row["item_id"])
            continue
        verdict = (row.get("real_defect") or "").strip().lower()
        if verdict not in ("yes", "no", "unclear"):
            unknown.append(row["item_id"])
            continue
        verdicts[verdict] += 1
        by_confirmation[item["judge_confirmation"]][verdict] += 1
        human_cause = (row.get("cause") or "").strip()
        if verdict == "yes" and human_cause in CAUSES:
            cause_pairs.append((human_cause, item["judge_cause"]))
        human_severity = (row.get("severity") or "").strip().lower()
        if human_severity in ("low", "medium", "high"):
            severity_pairs.append((human_severity, item["judge_severity"]))
        detail.append({
            "item_id": row["item_id"], "criterion_id": item["criterion_id"],
            "journey_id": item["journey_id"], "human_real_defect": verdict,
            "human_cause": human_cause or None, "judge_cause": item["judge_cause"],
            "judge_confirmation": item["judge_confirmation"],
            "cause_agrees": (human_cause == item["judge_cause"]) if human_cause else None,
            "reviewer_id": row.get("reviewer_id") or None,
            "note": row.get("note") or None,
        })

    decided = verdicts["yes"] + verdicts["no"]
    score_pairs: list[tuple[int, int]] = []
    for row in score_labels:
        item = key["items"].get(row["item_id"])
        if item is None or item.get("kind") != "criterion_score":
            unknown.append(row["item_id"])
            continue
        try:
            human = int(str(row["score"]).strip())
        except (TypeError, ValueError):
            unknown.append(row["item_id"])
            continue
        judge = item.get("judge_score")
        if judge is None or not 0 <= human <= 4:
            continue
        score_pairs.append((human, int(judge)))

    payload = {
        "pack": str(pack),
        "status": "COMPLETED" if decided >= MIN_SAMPLES else "PARTIAL",
        "rubric_version": key.get("rubric_version"),
        "labels_imported": {"findings": len(finding_labels), "scores": len(score_labels)},
        "unusable_rows": unknown,
        "finding_precision": {
            "yes": verdicts["yes"], "no": verdicts["no"], "unclear": verdicts["unclear"],
            "decided": decided,
            "precision": round(verdicts["yes"] / decided, 4) if decided else None,
            "meets_minimum_sample": decided >= MIN_SAMPLES,
            "minimum_sample": MIN_SAMPLES,
            "denominator_rule": "chỉ tính yes/no; 'unclear' bị loại và được đếm riêng",
        },
        "precision_by_confirmation": {level: dict(counts)
                                      for level, counts in sorted(by_confirmation.items())},
        "attribution_accuracy": {
            "pairs": len(cause_pairs),
            "accuracy": (round(sum(1 for human, judge in cause_pairs if human == judge)
                               / len(cause_pairs), 4) if cause_pairs else None),
            **cohens_kappa(cause_pairs, labels=CAUSES),
            "scope": "chỉ các finding người chấm xác nhận là thật (real_defect=yes)",
        },
        "severity_agreement": cohens_kappa(severity_pairs,
                                           labels=("low", "medium", "high")),
        "criterion_score_agreement": weighted_kappa(score_pairs),
        "detail": detail,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="tạo bộ chấm độc lập (không gọi mô hình)")
    build.add_argument("--run-dir", nargs="+", required=True,
                       help="(các) run dir đã có semantic_judge/judge_results.jsonl")
    build.add_argument("--source-run", nargs="*",
                       help="run dir chứa trace gốc, nếu judge ghi ra --out-dir khác")
    build.add_argument("--variant", default="full")
    build.add_argument("--count", type=int, default=24)
    build.add_argument("--seed", type=int, default=42)
    build.add_argument("--out", required=True)
    build.set_defaults(func=command_build)

    score = sub.add_parser("score", help="đọc nhãn người và tính các chỉ số")
    score.add_argument("--pack", required=True)
    score.add_argument("--out")
    score.set_defaults(func=command_score)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
