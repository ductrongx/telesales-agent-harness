"""Create deterministic paired noisy audio; clean WAVs and ground truth are read-only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import av
import numpy as np
import soundfile as sf


NOISE_COUNTS = {"street": 15, "fan": 15, "cafe": 15, "static": 10}
SNR_COUNTS = {25: 20, 20: 25, 15: 10}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_noise(path: Path, sample_rate: int) -> np.ndarray:
    container = av.open(str(path))
    stream = next(s for s in container.streams if s.type == "audio")
    resampler = av.AudioResampler(format="flt", layout="mono", rate=sample_rate)
    chunks = []
    for frame in container.decode(stream):
        chunks.extend(np.asarray(out.to_ndarray(), dtype=np.float32).reshape(-1)
                      for out in resampler.resample(frame))
    chunks.extend(np.asarray(out.to_ndarray(), dtype=np.float32).reshape(-1)
                  for out in resampler.resample(None))
    container.close()
    audio = np.concatenate(chunks)
    if not len(audio) or not np.isfinite(audio).all() or not np.any(audio):
        raise ValueError(f"Invalid/silent noise input: {path}")
    return audio


def speech_mask(clean: np.ndarray, sample_rate: int) -> np.ndarray:
    """Audio-only 20 ms RMS gate on the clean recording; no transcript/turn labels used."""
    frame = max(1, round(sample_rate * 0.020))
    count = len(clean) // frame
    if count < 2:
        raise ValueError("Audio too short for active-speech RMS analysis")
    rms = np.sqrt(np.mean(clean[:count * frame].reshape(count, frame).astype(np.float64) ** 2, axis=1))
    nonzero = rms[rms > 1e-5]
    if nonzero.size < 2:
        raise ValueError("Clean recording has no detectable speech activity")
    threshold = max(0.002, float(np.percentile(nonzero, 35)) * 1.8)
    active_frames = rms >= threshold
    # Bridge isolated 20 ms dips; retain original recording and only adjust the measuring mask.
    for i in range(1, len(active_frames) - 1):
        if not active_frames[i] and active_frames[i - 1] and active_frames[i + 1]:
            active_frames[i] = True
    mask = np.zeros(len(clean), dtype=bool)
    for i, active in enumerate(active_frames):
        if active:
            mask[i * frame:min(len(clean), (i + 1) * frame)] = True
    if mask.mean() < 0.05:
        raise ValueError("Speech activity gate found less than 5% active audio")
    return mask


def mix(clean: np.ndarray, noise: np.ndarray, mask: np.ndarray,
        target_snr: int, seed: int) -> tuple[np.ndarray, float, float, int]:
    rng = np.random.default_rng(seed)
    offset = int(rng.integers(0, len(noise)))
    tiled = np.resize(np.roll(noise, -offset), len(clean)).astype(np.float32, copy=False)
    speech_rms = float(np.sqrt(np.mean(clean[mask].astype(np.float64) ** 2)))
    noise_rms = float(np.sqrt(np.mean(tiled[mask].astype(np.float64) ** 2)))
    if speech_rms <= 1e-7 or noise_rms <= 1e-8:
        raise ValueError("Invalid active-speech/noise RMS")
    scaled = tiled * (speech_rms / (10 ** (target_snr / 20)) / noise_rms)
    measured = float(20 * np.log10(
        np.sqrt(np.mean(clean[mask].astype(np.float64) ** 2)) /
        np.sqrt(np.mean(scaled[mask].astype(np.float64) ** 2))))
    mixed = clean.astype(np.float32, copy=False) + scaled
    peak = float(np.max(np.abs(mixed)))
    gain = min(1.0, 0.999 / peak) if peak > 0 else 1.0
    mixed = (mixed * gain).astype(np.float32)
    if not np.isfinite(mixed).all() or np.max(np.abs(mixed)) > 1.0:
        raise ValueError("Noise mix clipping/non-finite check failed")
    if len(mixed) != len(clean):
        raise AssertionError("Noise mix changed sample count")
    return mixed, measured, float(gain), offset


def deterministic_assignments(ids: list[str]) -> dict[str, tuple[str, int]]:
    ranked = sorted(ids, key=lambda sid: hashlib.sha256(("sudo-220:" + sid).encode()).hexdigest())
    if len(ranked) != 55:
        raise ValueError(f"Expected exactly 55 selected dialogue IDs, got {len(ranked)}")
    types = [name for name, count in NOISE_COUNTS.items() for _ in range(count)]
    snrs = [value for value, count in SNR_COUNTS.items() for _ in range(count)]
    assignments = {}
    for i, sid in enumerate(ranked):
        assignments[sid] = (types[i % len(types)], snrs[i])
    return assignments


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clean-dir", type=Path, required=True)
    parser.add_argument("--noise-dir", type=Path, required=True,
                        help="Directory with street/fan/cafe/static MP3 or WAV files")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--dialogue-ids", type=Path, required=True,
                        help="Exactly 55 IDs, one per line; selected by caller")
    parser.add_argument("--metadata", type=Path, required=True,
                        help="Noise source metadata JSON from preflight")
    args = parser.parse_args()
    ids = [x.strip() for x in args.dialogue_ids.read_text(encoding="utf-8").splitlines() if x.strip()]
    assign = deterministic_assignments(ids)
    srcs = {name: next((p for p in args.noise_dir.glob(f"{name}.*") if p.suffix.lower() in {".wav", ".mp3"}), None)
            for name in NOISE_COUNTS}
    if any(path is None for path in srcs.values()):
        raise FileNotFoundError("Missing one of street/fan/cafe/static noise source files")
    source_metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    source_metadata = {row["noise_type"]: row for row in source_metadata["noise_sources"]}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    progress_path = args.output_dir / "noise_progress.jsonl"
    completed = {}
    if progress_path.exists():
        for line in progress_path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            completed[row["dialogue_id"]] = row
    records = []
    for index, sid in enumerate(sorted(ids)):
        clean_path = args.clean_dir / f"{sid}.wav"
        if not clean_path.is_file():
            raise FileNotFoundError(clean_path)
        name, snr = assign[sid]
        noise_path = srcs[name]
        dest = args.output_dir / f"{sid}.wav"
        existing = completed.get(sid)
        if existing is not None:
            if not dest.is_file() or sha256(dest) != existing.get("noisy_sha256"):
                raise RuntimeError(f"Completed noise checkpoint is missing/changed; refusing to regenerate {sid}")
            if (existing.get("clean_sha256") != sha256(clean_path)
                    or existing.get("noise_type") != name
                    or existing.get("target_snr_db") != snr
                    or existing.get("noise_source_sha256") != source_metadata[name]["source_sha256"]):
                raise RuntimeError(f"Input or deterministic noise assignment changed; refusing to overwrite {sid}")
            records.append(existing)
            print(f"Resume skip: {sid} already has a valid noise checkpoint", flush=True)
            continue
        if dest.exists():
            raise RuntimeError(f"Uncheckpointed output exists; preserving for inspection: {dest}")
        clean, sr = sf.read(clean_path, dtype="float32")
        if clean.ndim != 1 or sr != 48000 or not np.isfinite(clean).all():
            raise ValueError(f"Expected finite mono 48 kHz clean WAV: {clean_path}")
        mask = speech_mask(clean, sr)
        noise = decode_noise(noise_path, sr)
        noisy, measured, gain, offset = mix(clean, noise, mask, snr, 220000 + index)
        tmp = dest.with_suffix(".tmp.wav")
        tmp.unlink(missing_ok=True)
        sf.write(tmp, noisy, sr, subtype="PCM_16")
        check, check_sr = sf.read(tmp, dtype="float32")
        if check_sr != sr or len(check) != len(clean) or not np.isfinite(check).all():
            tmp.unlink(missing_ok=True)
            raise ValueError(f"Output validation failed: {sid}")
        tmp.replace(dest)
        actual_noise = check - clean
        measured_saved = float(20 * np.log10(
            np.sqrt(np.mean(clean[mask].astype(np.float64) ** 2)) /
            np.sqrt(np.mean(actual_noise[mask].astype(np.float64) ** 2))))
        record = {
            "dialogue_id": sid, "clean_file": clean_path.as_posix(),
            "clean_sha256": sha256(clean_path), "noisy_file": dest.as_posix(),
            "noisy_sha256": sha256(dest), "noise_type": name,
            "noise_source_file": noise_path.name,
            "noise_source_sha256": source_metadata[name]["source_sha256"],
            "noise_source_metadata": source_metadata[name],
            "target_snr_db": snr, "measured_snr_db_before_pcm16": round(measured, 4),
            "measured_snr_db_after_pcm16": round(measured_saved, 4),
            "noise_offset_samples": offset, "common_gain": round(gain, 8),
            "active_speech_method": "20ms audio-only RMS gate on clean waveform; threshold max(0.002, p35(nonzero RMS)*1.8)",
            "sample_rate": sr, "sample_count_clean": len(clean),
            "sample_count_noisy": len(check), "duration_seconds": len(clean) / sr,
            "ground_truth_changed": False,
        }
        records.append(record)
        with progress_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
        print(f"{sid}: {name} target={snr}dB measured={measured_saved:.2f}dB peak={np.max(np.abs(check)):.3f}", flush=True)
    manifest = {
        "status": "PASS", "algorithm": "active speech RMS additive noise; common gain preserves ratio and prevents clipping",
        "clean_audio_modified": False, "ground_truth_modified": False,
        "counts_by_noise": NOISE_COUNTS, "counts_by_target_snr_db": {str(k): v for k, v in SNR_COUNTS.items()},
        "records": records,
    }
    if len(records) != 55:
        raise RuntimeError(f"Noise stage checkpoint coverage is {len(records)}/55")
    if {r["target_snr_db"]: sum(1 for x in records if x["target_snr_db"] == r["target_snr_db"])
            for r in records} != {25: 20, 20: 25, 15: 10}:
        raise RuntimeError("Final noise SNR counts differ from requested 20/25/10 distribution")
    output_manifest = args.output_dir / "noise_manifest.json"
    tmp = output_manifest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(output_manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
