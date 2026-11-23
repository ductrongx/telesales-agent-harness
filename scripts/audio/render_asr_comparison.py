"""Render a paired ASR scorecard and readable transcript review."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper", type=Path, required=True)
    parser.add_argument("--pho", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--transcripts-out", type=Path, required=True)
    args = parser.parse_args()

    wrun, prun = read_json(args.whisper / "run.json"), read_json(args.pho / "run.json")
    wr, pr = read_json(args.whisper / "report.json"), read_json(args.pho / "report.json")
    wb = read_json(args.whisper / "baseline" / "report.json")
    pb = read_json(args.pho / "baseline" / "report.json")
    if (wrun["ids"] != prun["ids"] or wrun["status"] != "completed"
            or prun["status"] != "completed"):
        parser.error("Runs must be completed and contain identical ordered IDs")
    if any(wrun.get(k) != prun.get(k) for k in ("ground_truth", "audio_dir", "call_date", "asr_temperature")):
        parser.error("Runs must use the same inputs and ASR temperature")

    ids = wrun["ids"]
    gt_rows = read_json(args.ground_truth)["dialogues"]
    gt = {row["id"]: row for row in gt_rows}
    wraw = read_json(args.whisper / "raw" / "hypotheses.json")
    wpost = read_json(args.whisper / "postprocessed" / "hypotheses.json")
    praw = read_json(args.pho / "raw" / "hypotheses.json")
    ppost = read_json(args.pho / "postprocessed" / "hypotheses.json")

    lines = [
        "# So sánh Whisper-small và PhoWhisper-small trên 30 audio", "",
        f"Hai lượt chạy trên cùng {len(ids)} ID, cùng audio Drive, call_date {wrun['call_date']}, CPU int8, {wrun['workers']} worker, temperature={wrun['asr_temperature']}, rules v2. Whisper hoàn tất {wrun['completed']}/{len(ids)}; PhoWhisper hoàn tất {prun['completed']}/{len(ids)}.", "",
        "| Model + rules v2 | WER ↓ | CER ↓ | Entity Accuracy ↑ | Thời gian ASR cộng dồn |",
        "|---|---:|---:|---:|---:|",
        f"| Whisper-small | {wr['WER']}% | {wr['CER']}% | {wr['entity_accuracy']}% ({sum(x['correct'] for x in wr['entity_errors_by_type'].values())}/{wr['n_entities']}) | {wr['latency']['asr_seconds_total']:.1f} giây |",
        f"| PhoWhisper-small | {pr['WER']}% | {pr['CER']}% | {pr['entity_accuracy']}% ({sum(x['correct'] for x in pr['entity_errors_by_type'].values())}/{pr['n_entities']}) | {pr['latency']['asr_seconds_total']:.1f} giây |", "",
        f"Whisper có WER thấp hơn PhoWhisper ở {sum(wr['per_dialogue'][i]['wer'] < pr['per_dialogue'][i]['wer'] for i in ids)}/30 file. WER/CER raw trước lexical postprocessing: Whisper {wb['WER']}%/{wb['CER']}%; PhoWhisper {pb['WER']}%/{pb['CER']}%.",
        f"Tỷ lệ thời gian ASR/audio: Whisper {wr['latency']['asr_seconds_total'] / wr['latency']['audio_seconds_total']:.2f}x; PhoWhisper {pr['latency']['asr_seconds_total'] / pr['latency']['audio_seconds_total']:.2f}x.", "",
        "## Vấn đề nổi bật", "",
        "1. PhoWhisper thường nối thêm chữ lặp hoặc câu không có trong nhãn ở cuối audio; xem S015-1, S015-2, S062-3, S020-3 và S070-1. Một số file vì vậy có WER/CER trên 100%.",
        "2. Whisper-small sai chủ yếu ở tên riêng, từ mượn và mã đọc thành tiếng. Ví dụ RunLite thành Runelight, Windbreak thành Wilburic/Winbrick, Senko thành Senco. Rules v2 chỉ sửa được những biến thể đã khai báo.",
        "3. Entity extraction cũng có lỗi: Whisper đúng 81/98 slot; PhoWhisper đúng 66/98. Whisper còn thiếu hoặc sai SKU; Pho hụt thêm giá, promo expiry và blocker.",
        "4. Có đoạn mở đầu bị thiếu ở S027-2 của Whisper; ở cùng file PhoWhisper sai nhiều hơn.", "",
        "## Entity theo loại", "",
        "| Entity | Whisper đúng / thiếu / sai | PhoWhisper đúng / thiếu / sai |",
        "|---|---:|---:|",
    ]
    for kind in sorted(set(wr["entity_errors_by_type"]) | set(pr["entity_errors_by_type"])):
        a = wr["entity_errors_by_type"].get(kind, {"correct": 0, "missing": 0, "wrong": 0})
        b = pr["entity_errors_by_type"].get(kind, {"correct": 0, "missing": 0, "wrong": 0})
        lines.append(f"| {kind} | {a['correct']} / {a['missing']} / {a['wrong']} | {b['correct']} / {b['missing']} / {b['wrong']} |")
    lines += ["", "## WER/CER theo ID", "", "| ID | Whisper WER/CER | PhoWhisper WER/CER |", "|---|---:|---:|"]
    for identity in ids:
        a, b = wr["per_dialogue"][identity], pr["per_dialogue"][identity]
        lines.append(f"| {identity} | {a['wer']}% / {a['cer']}% | {b['wer']}% / {b['cer']}% |")
    lines += [
        "", "## Transcript đầy đủ", "",
        f"Xem [bản đối chiếu 30 transcript]({args.transcripts_out.name}) để đọc kịch bản tham chiếu, transcript thô và bản sau rules của cả hai model.", "",
        "Đây là một mẫu mới 30 audio, loại bốn file pilot trước. Không so trực tiếp với benchmark ngày 14/11 vì artifact và danh sách ID cũ không có trong checkout. Kết quả cho thấy PhoWhisper kém trên mẫu này; chưa chứng minh mọi tập tiếng Việt đều như vậy.", "",
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")

    lines = [
        "# Transcript đối chiếu 30 audio", "",
        "Mỗi mục gồm kịch bản tham chiếu, ASR thô của Whisper và PhoWhisper, bản sau rules v2 và entity theo từng model.", "",
    ]
    for identity in ids:
        lines += [
            f"## {identity} — Whisper WER {wr['per_dialogue'][identity]['wer']}%, PhoWhisper WER {pr['per_dialogue'][identity]['wer']}%", "",
            "**Kịch bản tham chiếu**", "", gt[identity]["full_text"], "",
            "**Whisper-small — transcript thô**", "", wraw[identity]["text"], "",
            "**Whisper-small — sau rules v2**", "", wpost[identity]["text"], "",
            "**PhoWhisper-small — transcript thô**", "", praw[identity]["text"], "",
            "**PhoWhisper-small — sau rules v2**", "", ppost[identity]["text"], "",
            "**Entity tham chiếu**", "", json.dumps(gt[identity].get("entities", {}), ensure_ascii=False), "",
            "**Entity Whisper / PhoWhisper**", "",
            "Whisper: " + json.dumps(wpost[identity].get("entities", {}), ensure_ascii=False), "",
            "PhoWhisper: " + json.dumps(ppost[identity].get("entities", {}), ensure_ascii=False), "",
        ]
    args.transcripts_out.parent.mkdir(parents=True, exist_ok=True)
    args.transcripts_out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out)
    print(args.transcripts_out)


if __name__ == "__main__":
    main()
