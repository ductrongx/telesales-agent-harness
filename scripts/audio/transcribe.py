"""Transcribe one local audio file without LLM, diarization or API keys."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.audio.rules_v2 import format_normalized_money_v2
from ecommerce_callcenter_agent.perception.audio_text import postprocess_audio_text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--asr-model", default="small",
                        help="small, phowhisper-small, or a local CTranslate2 model directory")
    parser.add_argument("--rules-profile", choices=("legacy", "v2"), default="legacy")
    parser.add_argument("--call-date", help="Business date YYYY-MM-DD for explicit date ITN")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--asr-temperature", type=float,
                        help="Fixed decoding temperature, e.g. 0")
    args = parser.parse_args()
    recognizer = LocalRecognizer(model=args.asr_model, device=args.device,
                                 compute_type=args.compute_type,
                                 temperature=args.asr_temperature)
    try:
        with args.file.open("rb") as stream:
            result = recognizer.transcribe(stream)
    finally:
        recognizer.close()
    lexical = postprocess_transcript(result.text, profile=args.rules_profile)
    normalized = postprocess_audio_text(lexical, args.call_date)
    if args.rules_profile == "v2":
        normalized = format_normalized_money_v2(normalized)
    print(json.dumps({
        "model": args.asr_model, "rules_profile": args.rules_profile,
        "raw_asr_transcript": result.text,
        "lexical_transcript": lexical,
        "normalized_transcript": normalized,
        "audio_seconds": result.duration_seconds, "asr_seconds": result.asr_seconds,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
