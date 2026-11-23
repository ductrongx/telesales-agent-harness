"""Inspect ASR timing and WAV energy without ground-truth-assisted clipping."""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import wave


def acoustic_activity(path: Path) -> dict:
    import numpy as np

    with wave.open(str(path), "rb") as stream:
        rate, channels, width, frames = (stream.getframerate(), stream.getnchannels(),
                                          stream.getsampwidth(), stream.getnframes())
        if width != 2:
            return {"status": "unsupported_sample_width", "sample_width_bytes": width}
        raw = stream.readframes(frames)
    samples = np.frombuffer(raw, dtype="<i2").reshape(-1, channels).astype(np.float32)
    mono = samples.mean(axis=1) / 32768
    hop = max(1, round(rate * 0.02))
    powers = np.array([np.sqrt(np.mean(mono[start:start + hop] ** 2))
                       for start in range(0, len(mono), hop)])
    # Energy is a diagnostic proxy, not the actual Silero/faster-whisper VAD mask.
    threshold = max(0.008, float(np.percentile(powers, 20) * 4)) if len(powers) else 0.008
    active = np.flatnonzero(powers >= threshold)
    return {"status": "measured", "duration_seconds": round(len(mono) / rate, 3),
            "sample_rate": rate, "channels": channels,
            "energy_threshold_rms": round(threshold, 5),
            "energy_active_start_seconds": round(int(active[0]) * hop / rate, 3) if len(active) else None,
            "energy_active_end_seconds": round(min(len(mono), (int(active[-1]) + 1) * hop) / rate, 3)
            if len(active) else None,
            "energy_silent_fraction": round(1 - len(active) / len(powers), 3) if len(powers) else None}


def similar_segment_starts(segments: list[dict]) -> list[list[float]]:
    """Flag adjacent repeated ASR segments for review; never delete speech."""
    repeats = []
    for left, right in zip(segments, segments[1:]):
        a = re.sub(r"\W+", " ", left["text"].casefold()).strip()
        b = re.sub(r"\W+", " ", right["text"].casefold()).strip()
        if len(a) >= 15 and len(b) >= 15 and SequenceMatcher(None, a, b).ratio() >= 0.85:
            repeats.append([left["start"], right["start"]])
    return repeats


def impossible_timing_tail(segments: list[dict], duration: float) -> dict | None:
    """Flag words compressed into an implausibly short final segment."""
    if len(segments) < 2:
        return None
    last = segments[-1]
    n_words = len(last["text"].split())
    span = last["end"] - last["start"]
    if (n_words >= 8 and 0 <= span <= 0.3 and
            duration - 0.5 <= last["start"] <= duration + 0.2 and
            last["start"] - segments[-2]["end"] <= 0.2):
        return {"start": last["start"], "end": last["end"],
                "words": n_words, "seconds": round(span, 3),
                "text": last["text"]}
    return None


def audit(run_dir: Path, audio_dir: Path, ids: list[str] | None) -> dict:
    raw = json.loads((run_dir / "raw/segments.json").read_text(encoding="utf-8"))
    selected = ids or sorted(raw)
    if not set(selected) <= set(raw):
        raise ValueError("Requested ID has no saved raw ASR segments")
    rows = {}
    for identity in selected:
        files = [path for path in audio_dir.glob(f"{identity}.*") if path.suffix.lower() == ".wav"]
        if len(files) != 1:
            raise ValueError(f"Expected one WAV for {identity}")
        activity = acoustic_activity(files[0])
        row = raw[identity]
        segments, words = row["segments"], row["words"]
        adjacent_repeats = similar_segment_starts(segments)
        first_word = min((word["start"] for word in words), default=None)
        acoustic_start = activity.get("energy_active_start_seconds")
        rows[identity] = {
            "wav": activity, "decoder_duration_seconds": row["duration_seconds"],
            "first_segment_start": segments[0]["start"] if segments else None,
            "first_word_start": first_word,
            "last_segment_end": segments[-1]["end"] if segments else None,
            "last_word_end": max((word["end"] for word in words), default=None),
            "adjacent_similar_segment_starts": adjacent_repeats,
            "impossible_timing_tail": impossible_timing_tail(segments, row["duration_seconds"]),
            "possible_missing_initial_speech": (acoustic_start is not None and first_word is not None
                                                 and first_word - acoustic_start > 1.0),
        }
    return {"status": "diagnostic_only", "ids": selected,
            "limitations": "Energy threshold is not the ASR VAD mask; repeats may be legitimate speech. Review audio manually before editing decoder rules.",
            "per_dialogue": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--audio-dir", type=Path, required=True)
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("--out must be a new file")
    result = audit(args.run, args.audio_dir, args.ids)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({identity: {"first_word_start": row["first_word_start"],
                                 "possible_missing_initial_speech": row["possible_missing_initial_speech"],
                                 "adjacent_similar_segments": len(row["adjacent_similar_segment_starts"]),
                                 "impossible_timing_tail": row["impossible_timing_tail"] is not None}
                      for identity, row in result["per_dialogue"].items()}, ensure_ascii=True))


if __name__ == "__main__":
    main()
