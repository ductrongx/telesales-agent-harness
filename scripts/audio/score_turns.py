"""Create transcript-level turn labels and score diarization without timing claims.

The source dialogues define turn order, role and text, but the existing WAVs do
not carry per-turn timestamps. This scorer evaluates lexical turn boundaries and
speaker identity on matched words; it cannot measure time-based DER/JER.
"""
from __future__ import annotations

import argparse
import hashlib
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import unicodedata
import wave


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).lower()
    return re.findall(r"[^\W_]+", text, flags=re.UNICODE)


def build_reference(source: dict, ids: set[str] | None = None,
                    turn_labels_dir: Path | None = None) -> dict:
    dialogues = []
    for row in source["dialogues"]:
        if ids is not None and row["id"] not in ids:
            continue
        turns = row["turns"]
        if not turns or any(turn["idx"] != index or turn["speaker"] not in {"A", "C"}
                            or not turn["text"].strip()
                            for index, turn in enumerate(turns, 1)):
            raise ValueError(f"Invalid source turns for {row['id']}")
        labels = [
            {"idx": turn["idx"], "speaker": turn["speaker"], "text": turn["text"],
             "start": None, "end": None} for turn in turns]
        if turn_labels_dir is not None:
            sidecar = turn_labels_dir / f"{row['id']}.turns.json"
            if sidecar.is_file():
                timed = json.loads(sidecar.read_text(encoding="utf-8"))
                if timed.get("id") != row["id"] or len(timed.get("turns", [])) != len(labels):
                    raise ValueError(f"Turn-label sidecar mismatch for {row['id']}")
                if timed.get("audio_sha256"):
                    audio = turn_labels_dir / f"{row['id']}.wav"
                    if not audio.is_file():
                        raise ValueError(f"Missing sidecar audio for {row['id']}")
                    with audio.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    with wave.open(str(audio), "rb") as stream:
                        frames, sample_rate = stream.getnframes(), stream.getframerate()
                    if (digest != timed["audio_sha256"] or frames != timed.get("total_frames")
                            or sample_rate != timed.get("sample_rate")):
                        raise ValueError(f"Turn-label WAV checksum/frame mismatch for {row['id']}")
                for expected, measured in zip(labels, timed["turns"]):
                    if any(expected[key] != measured.get(key) for key in ("idx", "speaker", "text")):
                        raise ValueError(f"Turn-label sidecar content mismatch for {row['id']}")
                    start, end = measured.get("start"), measured.get("end")
                    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or not 0 <= start < end:
                        raise ValueError(f"Invalid turn-label timestamps for {row['id']}")
                    if "start_frame" in measured and "end_frame" in measured:
                        rate = timed.get("sample_rate")
                        if (not isinstance(rate, int) or rate <= 0 or
                                abs(start - measured["start_frame"] / rate) > 1e-6 or
                                abs(end - measured["end_frame"] / rate) > 1e-6):
                            raise ValueError(f"Turn-label frame/timestamp mismatch for {row['id']}")
                    expected["start"], expected["end"] = start, end
        dialogues.append({"id": row["id"], "turns": labels})
    timed_count = sum(all(turn["start"] is not None for turn in row["turns"]) for row in dialogues)
    return {"schema_version": 1,
            "source": "scenario transcript turns in ASR ground_truth.json",
            "timing_status": (f"sample-frame sidecars for {timed_count}/{len(dialogues)} dialogues; "
                              "remaining WAVs have no per-turn synthesis timestamps"),
            "metrics_supported": ["turn_count", "lexical_boundary_f1", "matched_word_speaker_accuracy"],
            "metrics_unsupported": ["DER", "JER", "overlap_detection"],
            "dialogues": dialogues}


def flatten(turns: list[dict], role_key: str) -> tuple[list[str], list[str], list[int]]:
    words, labels, boundaries = [], [], []
    for index, turn in enumerate(turns):
        chunk = tokens(turn.get("text", ""))
        words.extend(chunk)
        labels.extend([str(turn[role_key])] * len(chunk))
        if index + 1 < len(turns):
            boundaries.append(len(words))
    return words, labels, boundaries


def score_dialogue(reference: dict, prediction: dict, tolerance_words: int) -> dict:
    ref_turns, pred_turns = reference["turns"], prediction.get("turns", [])
    ref_words, ref_roles, ref_boundaries = flatten(ref_turns, "speaker")
    pred_words, pred_speakers, pred_boundaries = flatten(pred_turns, "speaker_id")
    matches = [(a + offset, b + offset)
               for a, b, length in SequenceMatcher(None, ref_words, pred_words,
                                                   autojunk=False).get_matching_blocks()
               for offset in range(length)]
    # Only exact matched words contribute to speaker identity. A single predicted
    # speaker cannot map to both reference roles; unknown stays unknown.
    counts: dict[str, dict[str, int]] = {}
    for ref_index, pred_index in matches:
        speaker = pred_speakers[pred_index]
        if speaker != "unknown":
            slot = counts.setdefault(speaker, {"A": 0, "C": 0})
            slot[ref_roles[ref_index]] += 1
    speakers = list(counts)
    mappings = [({}, 0)]
    for speaker in speakers:
        mappings += [({speaker: role}, counts[speaker][role]) for role in ("A", "C")]
    for left in speakers:
        for right in speakers:
            if left != right:
                mappings.append(({left: "A", right: "C"},
                                 counts[left]["A"] + counts[right]["C"]))
    mapping, correct_speaker_words = max(mappings, key=lambda item: item[1])

    # Project each reference boundary to the nearest matched-word gap. Boundaries
    # without anchors on both sides are unscorable, never guessed from duration.
    projected = []
    for boundary in ref_boundaries:
        before = next(((a, b) for a, b in reversed(matches) if a < boundary), None)
        after = next(((a, b) for a, b in matches if a >= boundary), None)
        if before is not None and after is not None:
            projected.append((before[1] + after[1] + 1) / 2)
    remaining = set(pred_boundaries)
    hits = 0
    for target in projected:
        candidates = [position for position in remaining
                      if abs(position - target) <= tolerance_words]
        if candidates:
            remaining.remove(min(candidates, key=lambda position: abs(position - target)))
            hits += 1
    precision = hits / len(pred_boundaries) if pred_boundaries else (1.0 if not projected else 0.0)
    recall = hits / len(projected) if projected else None
    f1 = 2 * precision * recall / (precision + recall) if recall is not None and precision + recall else (0.0 if recall is not None else None)
    time_boundaries = ([float(turn["end"]) for turn in ref_turns[:-1]]
                       if all(turn.get("start") is not None and turn.get("end") is not None
                              for turn in ref_turns) else None)
    return {"reference_turns": len(ref_turns), "predicted_turns": len(pred_turns),
            "reference_boundaries": len(ref_boundaries), "scorable_boundaries": len(projected),
            "predicted_boundaries": len(pred_boundaries), "boundary_hits": hits,
            "boundary_f1": round(f1, 4) if f1 is not None else None,
            "matched_words": len(matches), "reference_words": len(ref_words),
            "speaker_correct_words": correct_speaker_words,
            "speaker_mapping": mapping,
            "reference_time_boundaries": time_boundaries,
            "predicted_time_boundaries": [turn.get("end") for turn in pred_turns[:-1]]}


def score(reference: dict, hypotheses: dict, tolerance_words: int = 3) -> dict:
    ids = [row["id"] for row in reference["dialogues"]]
    if len(ids) != len(set(ids)) or set(ids) != set(hypotheses):
        raise ValueError("Reference and hypotheses must have identical unique IDs")
    rows = {row["id"]: score_dialogue(row, hypotheses[row["id"]], tolerance_words)
            for row in reference["dialogues"]}
    total = lambda key: sum(row[key] for row in rows.values())
    hits, expected, predicted = (total("boundary_hits"), total("scorable_boundaries"),
                                 total("predicted_boundaries"))
    precision = hits / predicted if predicted else None
    recall = hits / expected if expected else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    timed = [row for row in rows.values() if row["reference_time_boundaries"] is not None]
    time_hits = time_ref = time_pred = 0
    for row in timed:
        expected_time = row["reference_time_boundaries"]
        predicted_time = {float(value) for value in row["predicted_time_boundaries"]
                          if isinstance(value, (int, float))}
        time_ref += len(expected_time)
        time_pred += len(predicted_time)
        for boundary in expected_time:
            candidates = [value for value in predicted_time if abs(value - boundary) <= 0.5]
            if candidates:
                predicted_time.remove(min(candidates, key=lambda value: abs(value - boundary)))
                time_hits += 1
    time_precision = time_hits / time_pred if time_pred else None
    time_recall = time_hits / time_ref if time_ref else None
    time_f1 = (2 * time_precision * time_recall / (time_precision + time_recall)
               if time_precision is not None and time_recall is not None
               and time_precision + time_recall else None)
    return {"n_dialogues": len(ids), "reference_turns": total("reference_turns"),
            "predicted_turns": total("predicted_turns"),
            "exact_turn_count_dialogues": sum(row["reference_turns"] == row["predicted_turns"]
                                               for row in rows.values()),
            "collapsed_dialogues": sum(row["reference_turns"] > 1 and row["predicted_turns"] == 1
                                        for row in rows.values()),
            "reference_boundaries": total("reference_boundaries"),
            "scorable_boundaries": expected, "predicted_boundaries": predicted,
            "boundary_hits": hits, "lexical_boundary_precision": round(precision, 4) if precision is not None else None,
            "lexical_boundary_recall": round(recall, 4) if recall is not None else None,
            "lexical_boundary_f1": round(f1, 4) if f1 is not None else None,
            "matched_word_coverage": round(total("matched_words") / total("reference_words"), 4),
            "matched_word_speaker_accuracy": round(total("speaker_correct_words") / total("matched_words"), 4)
            if total("matched_words") else None,
            "timed_dialogues": len(timed), "time_boundary_tolerance_seconds": 0.5,
            "time_boundary_hits": time_hits, "time_boundary_f1": round(time_f1, 4) if time_f1 is not None else None,
            "boundary_tolerance_words": tolerance_words,
            "limitations": "Lexical metrics depend on ASR matched words. Time metric requires synthesis sidecars. No overlap labels or DER/JER. Speaker A/C mapping is optimized per dialogue for audit only.",
            "per_dialogue": rows}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--reference-out", type=Path, required=True)
    parser.add_argument("--turn-labels-dir", type=Path,
                        help="Optional TTS directory with <id>.turns.json timing sidecars")
    parser.add_argument("--hypotheses", type=Path)
    parser.add_argument("--report-out", type=Path)
    parser.add_argument("--tolerance-words", type=int, default=3)
    args = parser.parse_args()
    if (args.hypotheses is None) != (args.report_out is None):
        parser.error("--hypotheses and --report-out must be supplied together")
    if args.tolerance_words < 0:
        parser.error("--tolerance-words must be nonnegative")
    source = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    hypotheses = json.loads(args.hypotheses.read_text(encoding="utf-8")) if args.hypotheses else None
    reference = build_reference(source, set(hypotheses) if hypotheses is not None else None,
                                args.turn_labels_dir)
    if hypotheses is not None:
        result = score(reference, hypotheses, args.tolerance_words)
        write_json(args.report_out, result)
        print(json.dumps({k: v for k, v in result.items() if k != "per_dialogue"}, ensure_ascii=True))
    write_json(args.reference_out, reference)


if __name__ == "__main__":
    main()
