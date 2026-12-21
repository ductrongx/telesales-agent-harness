#!/usr/bin/env python
"""BTC LLM-as-a-Judge harness: judge an existing evaluation run, offline.

Reads the artifacts an evaluation run already produced (``runs/<id>/<variant>.jsonl`` plus
the scenario directory that run recorded) and never touches the agent runtime or the
organisers' reference evaluator.

    python scripts/judge/run_judge.py evaluate --run-dir runs/final --variant full
    python scripts/judge/run_judge.py evaluate --run-dir runs/final --variant baseline_no_memory --resume
    python scripts/judge/run_judge.py sample   --run-dir runs/final --count 20 --seed 42
    python scripts/judge/run_judge.py agreement --run-dir runs/final --human-labels runs/final/judge/human_annotations.csv
    python scripts/judge/run_judge.py report   --run-dir runs/final

Artifacts all land in ``runs/<id>/judge/``. Nothing here writes a human label, and a step
with no human labels yet says so rather than reporting a kappa.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from ecommerce_callcenter_agent.evaluation import judge as J
from ecommerce_callcenter_agent.evaluation import judge_alignment as A
from ecommerce_callcenter_agent.evaluation import judge_context as C


def _utf8_console() -> None:
    # Windows consoles default to cp1252 and cannot print the report's Vietnamese.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _evidence_lookup(run_dir: Path, variants: list[str],
                     scenarios: str | None) -> dict[tuple[str, str, str], str]:
    """Rebuild the evidence packets for a run, keyed by (variant, call, criterion).

    Rebuilt rather than stored: the packet is a pure function of the trace, the scenario and
    the rubric, and a mismatch shows up as a changed ``evidence_hash`` -- which is exactly
    the check the import step makes.
    """
    rubric = C.load_rubric()
    lookup: dict[tuple[str, str, str], str] = {}
    for variant in variants:
        trace, sidecar, briefs = J.trace_paths(run_dir, variant)
        directory = J.scenarios_dir_for(run_dir, scenarios)
        units = C.load_call_units(trace, C.load_scenario_map(directory),
                                  annotations_path=sidecar, briefs_path=briefs)
        for unit in units:
            for criterion in rubric.criteria:
                packet = C.build_evidence(criterion.id, unit)
                lookup[(variant, unit.call_id, criterion.id)] = packet.as_text()
    return lookup


# --------------------------------------------------------------------------------------
# evaluate
# --------------------------------------------------------------------------------------


def command_evaluate(args: argparse.Namespace) -> int:
    rubric = C.load_rubric(args.rubric) if args.rubric else C.load_rubric()
    config = J.JudgeConfig(model=args.model, temperature=args.temperature,
                           max_tokens=args.max_tokens, max_attempts=args.max_attempts,
                           concurrency=args.concurrency, seed=args.seed)
    if args.dry_run:
        plan = J.plan_variant(run_dir=args.run_dir, variant=args.variant, rubric=rubric,
                              config=config, scenarios_dir=args.scenarios,
                              criteria=args.criteria)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    manifest = J.judge_variant(
        run_dir=args.run_dir, variant=args.variant, rubric=rubric, config=config,
        client=J.default_client(), scenarios_dir=args.scenarios, resume=args.resume,
        criteria=args.criteria, run_id=args.run_id)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    _, summary = J.write_summary(args.run_dir, rubric)
    print(f"\njudge_summary.json: {json.dumps(summary['totals'], ensure_ascii=False)}")
    return 1 if manifest["errors"] else 0


# --------------------------------------------------------------------------------------
# sample
# --------------------------------------------------------------------------------------


def command_sample(args: argparse.Namespace) -> int:
    rubric = C.load_rubric()
    records = J.load_results(args.run_dir)
    if not records:
        print(f"chưa có judge_results.jsonl trong {args.run_dir}/judge — chạy evaluate trước",
              file=sys.stderr)
        return 2
    result = A.draw_sample(records, count=args.count, seed=args.seed,
                           variants=args.variants, rubric=rubric)
    directory = J.judge_dir(args.run_dir)
    lookup = _evidence_lookup(Path(args.run_dir), result.manifest["variants"], args.scenarios)
    A.export_sheet(result, rubric=rubric, path=directory / "human_samples.csv",
                   evidence_lookup=lookup)
    A.export_review_markdown(result, rubric=rubric,
                             path=directory / "human_samples.md", evidence_lookup=lookup)
    A.write_json(directory / "sampling_manifest.json", result.manifest)

    annotations = directory / "human_annotations.csv"
    if not annotations.exists():
        A.write_json(directory / "human_alignment_status.json", A.pending_notice(result))
    print(json.dumps({key: value for key, value in result.manifest.items()
                      if key != "samples"}, ensure_ascii=False, indent=2))
    print(f"\nphiếu chấm tay: {(directory / 'human_samples.csv').as_posix()}")
    print(f"phiếu dạng Markdown: {(directory / 'human_samples.md').as_posix()}")
    if not annotations.exists():
        print("CHƯA có nhãn người: điền human_samples.csv rồi lưu thành "
              f"{annotations.as_posix()}, sau đó chạy lệnh agreement.")
    return 0


# --------------------------------------------------------------------------------------
# agreement
# --------------------------------------------------------------------------------------


def command_agreement(args: argparse.Namespace) -> int:
    directory = J.judge_dir(args.run_dir)
    manifest_path = directory / "sampling_manifest.json"
    if not manifest_path.exists():
        print(f"chưa có {manifest_path} — chạy lệnh sample trước", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sample_rows = manifest.get("samples") or []
    labels_path = Path(args.human_labels) if args.human_labels else directory / "human_annotations.csv"
    if not labels_path.exists():
        A.write_json(directory / "human_alignment_status.json", {
            **A.pending_notice(A.SamplingResult(manifest=manifest, rows=sample_rows)),
            "expected_labels_file": labels_path.as_posix()})
        print(f"chưa có nhãn người tại {labels_path}. Human Alignment CHƯA hoàn thành; "
              "không tính Cohen's kappa và không sinh nhãn thay người.", file=sys.stderr)
        return 3

    report = A.import_human_labels(labels_path, sample_rows, manifest=manifest)
    if report.errors:
        print("nhãn người không hợp lệ:", file=sys.stderr)
        for error in report.errors:
            print(f"  - {error}", file=sys.stderr)
        return 2

    result = A.agreement(J.load_results(args.run_dir), report.labels, sample_rows)
    result["labels_file"] = labels_path.as_posix()
    result["labels_blank"] = report.skipped_blank
    A.write_json(directory / "agreement.json", result)
    A.write_jsonl(directory / "disagreements.jsonl", A.disagreement_rows(result))
    A.write_json(directory / "human_alignment_status.json", {
        "status": "completed" if result["meets_btc_minimum"] else "insufficient_samples",
        "human_alignment_complete": bool(result["meets_btc_minimum"]),
        "pairs_used": result["pairs_used"], "kappa": result.get("kappa"),
        "observed_agreement": result.get("observed_agreement"),
        "reliable_at_0_6": result.get("reliable_at_0_6")})
    print(json.dumps({key: value for key, value in result.items() if key != "pairs"},
                     ensure_ascii=False, indent=2))
    return 0


# --------------------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------------------


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value * 100:.1f}%"
    return str(value)


def _signed(value: Any) -> str:
    return "—" if value is None else f"{value * 100:+.1f} pp"


def command_report(args: argparse.Namespace) -> int:
    rubric = C.load_rubric()
    directory = J.judge_dir(args.run_dir)
    records = J.load_results(args.run_dir)
    if not records:
        print(f"chưa có judge_results.jsonl trong {directory}", file=sys.stderr)
        return 2
    _, summary = J.write_summary(args.run_dir, rubric)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    agreement = None
    if (directory / "agreement.json").exists():
        agreement = json.loads((directory / "agreement.json").read_text(encoding="utf-8"))
    pending = None
    if (directory / "human_alignment_status.json").exists():
        pending = json.loads(
            (directory / "human_alignment_status.json").read_text(encoding="utf-8"))

    lines = [f"# Báo cáo LLM-as-a-Judge — `{Path(args.run_dir).name}`", ""]
    first = next(iter(manifest["variants"].values()))
    lines += [
        "## 1. Tái lập", "",
        f"- Git revision: `{first.get('git_revision')}`",
        f"- Rubric: `{first['rubric_path']}` — SHA-256 `{first['rubric_hash']}`",
        f"- Kịch bản: `{first['scenarios_dir']}` — dataset hash `{first['dataset_hash']}`",
        f"- Prompt version: `{first['prompt_version']}`",
        f"- Judge model (alias): `{first['judge_model_alias']}` → "
        f"`{first.get('judge_model_resolved')}`",
        f"- Tham số judge: `{json.dumps(first['judge_parameters'], ensure_ascii=False)}`", ""]
    lines += ["| Variant | Trace | Trace hash | Cuộc gọi | Cặp | Chấm mới | Dùng cache | "
              "Gate | Lỗi | Thời gian (s) | Token |", "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for variant, entry in sorted(manifest["variants"].items()):
        usage = entry.get("usage") or {}
        lines.append(
            f"| `{variant}` | `{Path(entry['trace']).name}` | `{entry['trace_hash'][:12]}…` | "
            f"{entry['calls']} | {entry['pairs_total']} | {entry['pairs_judged_now']} | "
            f"{entry['pairs_reused_from_cache']} | {entry['pairs_gated']} | "
            f"{entry['errors']} | {entry['elapsed_s']} | {usage.get('total_tokens', 0)} |")

    lines += ["", "## 2. Tổng hợp theo variant", "",
              "| Variant | Cặp | Chấm được | PASS | FAIL | PASS rate | Không áp dụng | "
              "Thiếu evidence | Lỗi |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for variant, totals in sorted(summary["totals"].items()):
        lines.append(
            f"| `{variant}` | {totals['pairs']} | {totals['completed']} | {totals['pass']} | "
            f"{totals['fail']} | {_fmt(totals['pass_rate'])} | {totals['not_applicable']} | "
            f"{totals['insufficient_evidence']} | {totals['error']} |")

    lines += ["", "## 3. Theo từng tiêu chí J01–J12", ""]
    variants = summary["variants"]
    header = "| Criterion | applies_to | " + " | ".join(
        f"{variant}: áp dụng / chấm / PASS rate" for variant in variants) + " |"
    lines += [header, "|---|---|" + "---|" * len(variants)]
    for criterion_id, entry in summary["criteria"].items():
        cells = []
        for variant in variants:
            stats = entry["by_variant"][variant]
            cells.append(f"{stats['judged'] + stats['error']} / {stats['judged']} / "
                         f"{_fmt(stats['pass_rate'])}")
        lines.append(f"| `{criterion_id}` | {entry['applies_to']} | " + " | ".join(cells) + " |")

    if summary["comparison"]:
        lines += ["", "## 4. Full vs Baseline (no memory)", "",
                  "| Criterion | Áp dụng (full) | Áp dụng (baseline) | PASS full | "
                  "PASS baseline | Delta | Cặp tương ứng | PASS full (cặp tương ứng) | "
                  "PASS baseline (cặp tương ứng) |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for row in summary["comparison"]:
            lines.append(
                f"| `{row['criterion_id']}` | {row['applicable_full']} | "
                f"{row['applicable_baseline']} | {_fmt(row['pass_rate_full'])} | "
                f"{_fmt(row['pass_rate_baseline'])} | {_signed(row['delta'])} | "
                f"{row['matched_calls']} | {_fmt(row['matched_pass_rate_full'])} | "
                f"{_fmt(row['matched_pass_rate_baseline'])} |")
        lines += ["", "Judge Results là nhóm kết quả bổ sung. Không nhập vào RQR, CCR, TSR "
                  "hay Hallucination Rate của `reference_eval.py`.", ""]

    lines += ["", "## 5. Đồng thuận với người chấm", ""]
    if agreement:
        lines += [
            f"- Số cặp hợp lệ cả hai phía: **{agreement['pairs_used']}** "
            f"(BTC yêu cầu ≥ {agreement['btc_minimum']})",
            f"- Percentage agreement: **{_fmt(agreement.get('observed_agreement'))}**",
            f"- Cohen's kappa: **{agreement.get('kappa') if agreement.get('kappa') is not None else 'không xác định'}**"
            + (f" — {agreement['kappa_undefined_reason']}"
               if agreement.get("kappa_undefined_reason") else ""),
            f"- Đạt ngưỡng tin cậy κ ≥ 0,6: **{agreement.get('reliable_at_0_6')}**",
            f"- false PASS: {agreement['false_pass']} (rate {_fmt(agreement['false_pass_rate'])}), "
            f"false FAIL: {agreement['false_fail']} (rate {_fmt(agreement['false_fail_rate'])})",
            f"- Confusion matrix (PASS là lớp dương): "
            f"`{json.dumps(agreement['confusion_matrix'], ensure_ascii=False)}`",
            f"- Loại trừ: {len(agreement['excluded'])} mẫu — {agreement['exclusion_rule']}", ""]
        rows = A.disagreement_rows(agreement)
        if rows:
            lines += ["### Phân tích bất đồng", "",
                      "| sample | criterion | call | người | LLM | loại |",
                      "|---|---|---|---|---|---|"]
            for row in rows:
                lines.append(
                    f"| {row['sample_id']} | `{row['criterion_id']}` | {row['call_id']} | "
                    f"{row['human_verdict']} | {row['llm_verdict']} | {row['disagreement_type']} |")
            lines.append("")
    else:
        lines += ["**CHƯA hoàn thành.** Chưa có nhãn người thật nào được nhập, nên không có "
                  "percentage agreement và không có Cohen's kappa. Bộ mẫu đã xuất và đang ở "
                  "trạng thái chờ chấm.", ""]
        if pending:
            lines.append(f"- Trạng thái: `{json.dumps(pending, ensure_ascii=False)}`")
            lines.append("")

    sampling_path = directory / "sampling_manifest.json"
    if sampling_path.exists():
        sampling = json.loads(sampling_path.read_text(encoding="utf-8"))
        lines += ["## 6. Bộ mẫu chấm tay", "",
                  f"- Số mẫu: **{sampling['count']}** / {sampling['population_size']} cặp đã "
                  f"chấm (ngẫu nhiên đều, seed `{sampling['seed']}`)",
                  f"- Đạt tối thiểu {sampling['btc_minimum']} mẫu: "
                  f"**{sampling['meets_btc_minimum']}**",
                  f"- Bao phủ theo tiêu chí: "
                  f"`{json.dumps(sampling['coverage_by_criterion'], ensure_ascii=False)}`",
                  f"- Tiêu chí có cặp đã chấm nhưng không vào mẫu: "
                  f"`{sampling['criteria_not_sampled']}`", ""]

    path = directory / "judge_report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"đã ghi {path.as_posix()}")
    return 0


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = argparse.ArgumentParser(
        prog="run_judge.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    evaluate = sub.add_parser("evaluate", help="chấm một variant của một evaluation run")
    evaluate.add_argument("--run-dir", required=True)
    evaluate.add_argument("--variant", default=J.FULL, choices=[J.FULL, J.BASELINE])
    evaluate.add_argument("--scenarios", default=None,
                          help="mặc định đọc từ run.json của run dir")
    evaluate.add_argument("--rubric", default=None,
                          help=f"mặc định {C.DEFAULT_RUBRIC_PATH.as_posix()}")
    evaluate.add_argument("--model", default=J.DEFAULT_JUDGE_MODEL,
                          help="alias model trong configs/model.yaml")
    evaluate.add_argument("--temperature", type=float, default=0.0)
    evaluate.add_argument("--max-tokens", type=int, default=700)
    evaluate.add_argument("--max-attempts", type=int, default=3)
    evaluate.add_argument("--concurrency", type=int, default=4)
    evaluate.add_argument("--seed", type=int, default=None)
    evaluate.add_argument("--run-id", default=None)
    evaluate.add_argument("--criteria", nargs="+", default=None,
                          help="chỉ chấm các tiêu chí này (J01 hoặc J01_opening_continuity)")
    evaluate.add_argument("--resume", action="store_true",
                          help="giữ kết quả hợp lệ đã có, chỉ chấm cặp còn thiếu hoặc lỗi")
    evaluate.add_argument("--dry-run", action="store_true",
                          help="chỉ chạy gate và dựng evidence, không gọi model")
    evaluate.set_defaults(handler=command_evaluate)

    sample = sub.add_parser("sample", help="rút mẫu ngẫu nhiên để người chấm độc lập")
    sample.add_argument("--run-dir", required=True)
    sample.add_argument("--count", type=int, default=A.MIN_SAMPLES)
    sample.add_argument("--seed", type=int, default=42)
    sample.add_argument("--variants", nargs="+", default=None)
    sample.add_argument("--scenarios", default=None)
    sample.set_defaults(handler=command_sample)

    agreement = sub.add_parser("agreement", help="tính đồng thuận người–LLM và Cohen's kappa")
    agreement.add_argument("--run-dir", required=True)
    agreement.add_argument("--human-labels", default=None,
                           help="mặc định runs/<id>/judge/human_annotations.csv")
    agreement.set_defaults(handler=command_agreement)

    report = sub.add_parser("report", help="xuất judge_report.md")
    report.add_argument("--run-dir", required=True)
    report.set_defaults(handler=command_report)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
