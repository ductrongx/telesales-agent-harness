#!/usr/bin/env python
"""Compare two judge runs (V1 vs V2) over the same journeys, for an approved improvement.

    .\\.venv\\Scripts\\python.exe scripts/judge/judge_before_after.py --before runs/v1 --after runs/v2

What it does: lines up the journeys the two runs share, reports per-criterion score deltas,
how the attributed causes moved, and whether the comparison is even admissible -- same
scenarios, same seeds, same rubric version, same judge model. A comparison that changed two
things at once is reported as inadmissible rather than quietly summarised.

What it refuses to do: call the system improved. A judge score is this judge's opinion, and
an improvement claim needs the organisers' own evaluator on a holdout split as well. The
output says so in the payload, so a reader of the JSON cannot miss it.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _results(run_dir: str | Path) -> list[dict]:
    path = Path(run_dir) / "semantic_judge" / "judge_results.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} không tồn tại; hãy chạy scripts/judge/run_judge_eval.py trước")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _scores(results: list[dict]) -> dict[tuple[str, str], int]:
    return {(row["journey_id"], entry["criterion_id"]): entry["score"]
            for row in results for entry in row.get("criteria") or []
            if entry.get("status") == "evaluated" and entry.get("score") is not None}


def _fingerprint(results: list[dict]) -> dict[str, Any]:
    return {
        "journeys": sorted(row["journey_id"] for row in results),
        "rubric_version": sorted({row.get("rubric_version") for row in results}),
        "rubric_hash": sorted({row.get("rubric_hash") for row in results}),
        "judge_model": sorted({row.get("judge_model") for row in results}),
        "prompt_version": sorted({row.get("prompt_version") for row in results}),
        "seeds": sorted({row.get("seed") for row in results}, key=lambda s: (s is None, s)),
    }


def noise_band(baselines: list[list[dict]]) -> dict[str, Any]:
    """How far a criterion's score moves when *nothing* changes.

    Measured, not assumed: several runs of the same scenario, seed, model and config still
    produce different conversations, because the simulated customer is stochastic. A V1→V2
    delta smaller than this band is not evidence of anything. Without this, the easiest way
    to "prove" an improvement is to re-run until the number looks better.
    """
    per_criterion: dict[str, list[int]] = {}
    for results in baselines:
        for row in results:
            for entry in row.get("criteria") or []:
                if entry.get("status") == "evaluated" and entry.get("score") is not None:
                    per_criterion.setdefault(entry["criterion_id"], []).append(entry["score"])
    band = {}
    for criterion, scores in sorted(per_criterion.items()):
        band[criterion] = {"observations": len(scores),
                           "scores": scores,
                           "spread": max(scores) - min(scores) if scores else None}
    return band


def compare(before: list[dict], after: list[dict],
            band: dict[str, Any] | None = None) -> dict[str, Any]:
    first, second = _fingerprint(before), _fingerprint(after)
    blockers = [key for key in ("rubric_version", "rubric_hash", "judge_model",
                                "prompt_version", "seeds")
                if first[key] != second[key]]
    shared = sorted(set(first["journeys"]) & set(second["journeys"]))
    if not shared:
        blockers.append("no_shared_journeys")

    left, right = _scores(before), _scores(after)
    pairs = [key for key in left if key in right and key[0] in shared]
    per_criterion: dict[str, dict[str, Any]] = {}
    for _, criterion in sorted({(key[1], key[1]) for key in pairs}):
        keys = [key for key in pairs if key[1] == criterion]
        deltas = [right[key] - left[key] for key in keys]
        entry = {
            "journeys": len(keys),
            "before_mean": round(mean(left[key] for key in keys), 2),
            "after_mean": round(mean(right[key] for key in keys), 2),
            "delta_mean": round(mean(deltas), 2),
            "improved": sum(1 for delta in deltas if delta > 0),
            "unchanged": sum(1 for delta in deltas if delta == 0),
            "regressed": sum(1 for delta in deltas if delta < 0),
        }
        if band and criterion in band and band[criterion]["spread"] is not None:
            spread = band[criterion]["spread"]
            entry["noise_spread"] = spread
            entry["exceeds_noise"] = abs(entry["delta_mean"]) > spread
            entry["verdict"] = ("vượt dải nhiễu" if entry["exceeds_noise"]
                                else "nằm trong dải nhiễu, chưa kết luận được")
        per_criterion[criterion] = entry
    causes_before = Counter(finding["cause"] for row in before
                            for finding in row.get("findings") or [])
    causes_after = Counter(finding["cause"] for row in after
                           for finding in row.get("findings") or [])
    return {
        "admissible": not blockers,
        "blockers": blockers,
        "fingerprint": {"before": first, "after": second},
        "shared_journeys": shared,
        "compared_pairs": len(pairs),
        "per_criterion": per_criterion,
        "causes": {"before": dict(causes_before), "after": dict(causes_after),
                   "delta": {cause: causes_after.get(cause, 0) - causes_before.get(cause, 0)
                             for cause in sorted(set(causes_before) | set(causes_after))}},
        "noise_band": band,
        "any_criterion_exceeds_noise": (
            any(entry.get("exceeds_noise") for entry in per_criterion.values())
            if band else None),
        "interpretation_limits": [
            "Điểm judge là ý kiến của judge này, không phải điểm của ban tổ chức.",
            "Delta nhỏ hơn dải nhiễu (--baseline-run) không phải bằng chứng gì cả: khách mô "
            "phỏng là ngẫu nhiên nên hai lần chạy y nguyên cấu hình đã lệch tới 2 điểm.",
            "Chỉ số đáng tin để kết luận là tỷ lệ tái phát của lỗi mục tiêu "
            "(scripts/judge/judge_target_failure.py), vì nó chỉ đọc trace nên không tự dao động.",
            "Muốn kết luận hệ thống tốt lên: chạy evals/reference_eval.py trên split "
            "holdout và so TSR, giữ nguyên dataset/seed/model ngoài phần đã sửa.",
            "Chỉ so khi improvement đã được người duyệt áp dụng; trước đó đây chỉ là chẩn đoán.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--before", required=True, help="V1 run dir (already judged)")
    parser.add_argument("--after", required=True, help="V2 run dir (already judged)")
    parser.add_argument("--baseline-run", nargs="*", default=[],
                        help="run dir(s) judged under the SAME config as V1, to measure the "
                             "noise band a delta has to beat")
    parser.add_argument("--out", help="write the comparison here as JSON")
    args = parser.parse_args(argv)
    band = noise_band([_results(run_dir) for run_dir in args.baseline_run]) \
        if args.baseline_run else None
    report = compare(_results(args.before), _results(args.after), band)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if report["admissible"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
