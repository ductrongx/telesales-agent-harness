"""Offline ablation: remove only implausibly timed final ASR segments, then rescore.

The timing filter never reads GT. It is opt-in and does not change live ASR defaults.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.audio.corrections import ProductNameCorrector
from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text
from scripts.audio.audit_asr_segments import impossible_timing_tail


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("--out must be a new directory")
    manifest = json.loads((args.run / "run.json").read_text(encoding="utf-8"))
    segments = json.loads((args.run / "raw/segments.json").read_text(encoding="utf-8"))
    reference = json.loads((args.run / "ground_truth.json").read_text(encoding="utf-8"))
    corrector = ProductNameCorrector.from_json(Path(manifest["corrections"]))
    predictions, flagged = {}, {}
    for row in reference["dialogues"]:
        identity = row["id"]
        item = segments.get(identity)
        if not item:
            predictions[identity] = {"text": "", "entities": {}, "turns": []}
            continue
        pieces = item["segments"]
        finding = impossible_timing_tail(pieces, item["duration_seconds"])
        if finding:
            flagged[identity] = {"start": finding["start"], "end": finding["end"],
                                 "words": finding["words"]}
            pieces = pieces[:-1]
        raw = "".join(piece["text"] for piece in pieces).strip()
        corrected = postprocess_transcript(raw, corrector=corrector,
                                           profile=manifest["rules_profile"])
        predictions[identity] = {"text": normalize_asr_text(corrected),
                                 "entities": {}, "turns": []}
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "ground_truth.json").write_text(json.dumps(reference, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")
    (args.out / "hypotheses.json").write_text(json.dumps(predictions, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    result = wer_cer(str(args.out))
    result["source_run"] = str(args.run.resolve())
    result["filter"] = "only final segment with >=8 words in <=0.3 s within 0.5 s of audio end"
    result["flagged"] = flagged
    result["interpretation"] = "dev-only offline ablation; no ASR default changed"
    (args.out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    print(json.dumps({"WER": result["WER"], "CER": result["CER"],
                      "flagged_ids": sorted(flagged)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
