"""Compare three completed ASR eval directories with identical dialogue IDs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(directory: Path) -> tuple[dict, dict]:
    return (json.loads((directory / "run.json").read_text(encoding="utf-8")),
            json.loads((directory / "report.json").read_text(encoding="utf-8")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper", type=Path, required=True)
    parser.add_argument("--pho-legacy", type=Path, required=True)
    parser.add_argument("--pho-v2", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="New Markdown report path")
    args = parser.parse_args()
    directories = [args.whisper, args.pho_legacy, args.pho_v2]
    rows = [load(path) for path in directories]
    ids = rows[0][0]["ids"]
    if any(run["ids"] != ids or run["status"] != "completed" for run, _ in rows):
        parser.error("All three runs must be completed and use the same dialogue IDs")
    for field in ("ground_truth", "audio_dir", "call_date", "asr_only", "asr_temperature"):
        if any(run.get(field) != rows[0][0].get(field) for run, _ in rows[1:]):
            parser.error(f"All three runs must use the same {field}")
    if [run["rules_profile"] for run, _ in rows] != ["legacy", "legacy", "v2"]:
        parser.error("Expected legacy, legacy, v2 rules profiles in that order")
    if rows[1][0]["asr_model"] != rows[2][0]["asr_model"]:
        parser.error("Both PhoWhisper runs must use the same ASR model")
    if rows[0][0]["asr_model"] == rows[1][0]["asr_model"]:
        parser.error("Whisper and PhoWhisper runs must use distinct ASR models")
    if args.out.exists():
        parser.error("Output report already exists")
    lines = ["# So sánh ASR", "", f"Audio IDs: {len(ids)} — " + ", ".join(ids), "",
             "| Cấu hình | WER | CER | Entity Accuracy | ASR giây | Audio giây | Hoàn tất |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    labels = ("Whisper-small + rules cũ", "PhoWhisper-small + rules cũ",
              "PhoWhisper-small + rules v2")
    for label, (run, report) in zip(labels, rows):
        latency = report["latency"]
        entity = report["entity_accuracy"] if report["entity_accuracy"] is not None else "N/A"
        lines.append(f"| {label} | {report['WER']} | {report['CER']} | "
                     f"{entity} | {latency['asr_seconds_total']} | "
                     f"{latency['audio_seconds_total']} | {run['completed']}/{len(ids)} |")
    if any(run.get("asr_only") for run, _ in rows):
        lines.extend(["", "Entity Accuracy: N/A vì --asr-only bỏ qua diarization và extraction."])
    lines.extend(["", "## Lỗi theo loại entity", "",
                  "Số liệu: correct / missing / wrong; đo bằng phép so khớp entity của runner hiện có.", ""])
    for label, (_, report) in zip(labels, rows):
        lines.append(f"### {label}")
        lines.append("")
        for kind, counts in sorted(report.get("entity_errors_by_type", {}).items()):
            lines.append(f"- {kind}: {counts['correct']} / {counts['missing']} / {counts['wrong']}")
        lines.append("")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
