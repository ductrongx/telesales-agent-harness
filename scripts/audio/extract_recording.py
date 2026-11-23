"""Process one recording through the offline audio flow and save what it produced.

    uv run python scripts/audio/extract_recording.py --file path.wav --recording-id rec-001 \
        --call-date 2026-10-15 --out runs/audio/rec-001

Writes two files into ``--out`` (which must not exist yet):

* ``response.json``   -- the PII-safe response the HTTP API returns.
* ``hypothesis.json`` -- the trusted-local prediction (text before ITN, entities after ITN, per-turn text).
  It contains raw evaluation data and is never exposed over HTTP; keep it out of version control.

Runs ASR, diarization and audio extraction only. No sales graph, tools, sessions or memory.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.api.settings import Settings  # noqa: E402
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata  # noqa: E402
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline  # noqa: E402
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer  # noqa: E402
from ecommerce_callcenter_agent.audio.service import AudioService  # noqa: E402
from ecommerce_callcenter_agent.llm.client import LLMClient  # noqa: E402


def write_json(path: Path, value: object) -> None:
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


async def run(args: argparse.Namespace) -> dict:
    if not args.file.is_file():
        raise SystemExit(f"--file is not an existing file: {args.file}")
    settings = Settings.from_env()
    metadata = AudioMetadata(recording_id=args.recording_id, channel=args.channel,
                             call_date=args.call_date)
    # Never overwrite an earlier run.
    args.out.mkdir(parents=True, exist_ok=False)
    recognizer = LocalRecognizer(
        model=args.asr_model or settings.asr_model, device=args.device or settings.asr_device,
        compute_type=args.compute_type or settings.asr_compute_type,
        max_duration_seconds=settings.audio_max_duration_seconds)
    try:
        service = AudioService(AudioPipeline(
            recognizer, client=LLMClient(args.model_config or settings.model_config_path),
            model=args.model or settings.model,
            corrections_path=settings.asr_corrections_path,
            diarization_config=settings.audio_diarization_config(),
            extraction_batch_size=settings.extraction_batch_size,
            rules_profile=args.rules_profile or settings.asr_rules_profile))
        with args.file.open("rb") as stream:
            result = await service.process(stream, metadata)
    finally:
        recognizer.close()
    response = result.response.model_dump(mode="json")
    write_json(args.out / "response.json", response)
    write_json(args.out / "hypothesis.json", result.hypothesis.model_dump(mode="json"))
    return response["timing"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--file", type=Path, required=True, help="Audio file to process")
    parser.add_argument("--recording-id", required=True, help="Opaque recording ID")
    parser.add_argument("--call-date", required=True, help="Business date YYYY-MM-DD")
    parser.add_argument("--channel", default="hotline", help="Channel of the call (default: hotline)")
    parser.add_argument("--out", type=Path, required=True,
                        help="New output directory; must not already exist")
    parser.add_argument("--asr-model", help="Whisper model name or local model directory")
    parser.add_argument("--rules-profile", choices=("legacy", "v2"),
                        help="Lexical ASR rules; default API_ASR_RULES_PROFILE or legacy")
    parser.add_argument("--device", help="Whisper device (default: API_ASR_DEVICE or cpu)")
    parser.add_argument("--compute-type", help="Whisper compute type (default: API_ASR_COMPUTE_TYPE or int8)")
    parser.add_argument("--model", help="Extraction model alias (default: API_MODEL or fast)")
    parser.add_argument("--model-config", type=Path, help="Extraction model configuration YAML")
    args = parser.parse_args()
    timing = asyncio.run(run(args))
    print(json.dumps({"out": str(args.out), "timing": timing}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
