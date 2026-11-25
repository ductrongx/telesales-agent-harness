"""Repeatable two-process CPU throughput benchmark on the fixed ASR v2 IDs."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "runs/asr-v2/main-abd4b97-small-random10-seed20261124"
RUN_NAME = "small-concurrency2-repeat-abd4b97"
IDS = json.loads((BASELINE / "manifest.json").read_text(encoding="utf-8"))["ids"]
MODEL = ROOT / "models/asr/faster-whisper-small-536b066"
REVISION = "536b0662742c02347bc0e980a01041f333bce120"
OUT = ROOT / "runs/asr-v2" / RUN_NAME


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    if len(IDS) != 10:
        raise RuntimeError(f"Expected fixed 10 IDs, got {len(IDS)}")
    if OUT.exists():
        raise FileExistsError(OUT)
    OUT.mkdir(parents=True)
    buckets = [IDS[:5], IDS[5:]]
    processes = []
    log_streams = []
    timer = time.perf_counter()
    peak_rss = 0

    try:
        for index, ids in enumerate(buckets, 1):
            worker_out = OUT / f"worker{index}"
            log_stream = (OUT / f"worker{index}.log").open("wb")
            log_streams.append(log_stream)
            command = [
                sys.executable,
                str(ROOT / "scripts/asr_v2_baseline.py"),
                "--model-path", str(MODEL),
                "--revision", REVISION,
                "--cpu-threads", "2",
                "--ids", *ids,
                "--out", str(worker_out),
            ]
            processes.append(subprocess.Popen(
                command, cwd=ROOT, stdout=log_stream, stderr=subprocess.STDOUT,
            ))

        while any(process.poll() is None for process in processes):
            current_total = 0
            for process in processes:
                if process.poll() is not None:
                    continue
                try:
                    parent = psutil.Process(process.pid)
                    current_total += parent.memory_info().rss
                    current_total += sum(
                        child.memory_info().rss
                        for child in parent.children(recursive=True)
                        if child.is_running()
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            peak_rss = max(peak_rss, current_total)
            time.sleep(0.5)

        elapsed = time.perf_counter() - timer
        return_codes = [process.wait() for process in processes]
        if any(code != 0 for code in return_codes):
            raise RuntimeError(f"Worker failed; exit codes: {return_codes}; see {OUT}")
    finally:
        for stream in log_streams:
            stream.close()

    subruns = [OUT / "worker1", OUT / "worker2"]
    metrics = [read_json(path / "metrics.json") for path in subruns]
    manifests = [read_json(path / "manifest.json") for path in subruns]
    normalized = {
        key: sum(result["normalized"][key] for result in metrics)
        for key in ("word_errors", "words", "char_errors", "chars")
    }
    normalized["wer"] = normalized["word_errors"] / normalized["words"]
    normalized["cer"] = normalized["char_errors"] / normalized["chars"]
    all_ids = manifests[0]["ids"] + manifests[1]["ids"]
    audio_dir = ROOT / "dataset/generated/audio_zerotts/cloned"
    audio_seconds = 0.0
    for identity in all_ids:
        with wave.open(str(audio_dir / f"{identity}.wav"), "rb") as audio:
            audio_seconds += audio.getnframes() / audio.getframerate()
    baseline_latency = read_json(BASELINE / "latency.json")
    serial_seconds = sum(row["total_seconds"] for row in baseline_latency.values())

    raw = {}
    per_audio = {}
    for path in subruns:
        raw.update(read_json(path / "raw_transcripts.json"))
        per_audio.update(read_json(path / "per_audio_metrics.json"))
    baseline_raw = read_json(BASELINE / "raw_transcripts.json")
    summary = {
        "completed": sum(result["completed"] for result in metrics),
        "total": len(all_ids),
        "ids": all_ids,
        "normalized": normalized,
        "wall_seconds": elapsed,
        "audio_seconds": audio_seconds,
        "wall_rtf": elapsed / audio_seconds,
        "serial_baseline_seconds": serial_seconds,
        "serial_baseline_rtf": serial_seconds / audio_seconds,
        "speedup_vs_serial": serial_seconds / elapsed,
        "peak_concurrent_worker_rss_bytes_sampled": peak_rss,
        "raw_transcripts_match_baseline": raw == baseline_raw,
    }
    for name, value in (
        ("metrics.json", summary),
        ("raw_transcripts.json", raw),
        ("per_audio_metrics.json", per_audio),
    ):
        (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps({
        "ids": all_ids,
        "reference_sha256": manifests[0]["reference_sha256"],
        "audio_sha256": {**manifests[0]["audio_sha256"], **manifests[1]["audio_sha256"]},
        "model_bin_sha256": manifests[0]["model_bin_sha256"],
        "git_commit": manifests[0]["git_commit"],
        "workers": 2,
        "cpu_threads_each": 2,
        "worker_runs": ["worker1", "worker2"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
