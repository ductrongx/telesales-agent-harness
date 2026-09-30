"""Optional, read-only JSON structure check for generated conversations."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset" / "genaration"))
from llm import ROOT
from schemas import CustomerConversation, GroundTruthDocument


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dataset" / "generated")
    args = parser.parse_args()
    try:
        files = list((args.output_dir / "conversations").glob("*.json"))
        if not files:
            raise ValueError("No conversation files found")
        gt_path = args.output_dir / "asr" / "ground_truth.json"
        gt = GroundTruthDocument.model_validate_json(gt_path.read_text(encoding="utf-8")) if gt_path.exists() else None
        transcripts = {d.id for d in gt.dialogues} if gt else set()
        if gt and len(transcripts) != len(gt.dialogues):
            raise ValueError("Duplicate hotline transcript IDs")
        session_ids = set()
        for file in files:
            conversation = CustomerConversation.model_validate_json(file.read_text(encoding="utf-8"))
            for session in conversation.sessions:
                if session.session_id in session_ids:
                    raise ValueError(f"Duplicate session ID: {session.session_id}")
                session_ids.add(session.session_id)
                if session.channel == "hotline" and session.session_id not in transcripts:
                    raise ValueError(f"Missing transcript for {session.session_id}")
                if session.channel != "hotline" and [t.idx for t in session.turns] != list(range(1, len(session.turns) + 1)):
                    raise ValueError(f"Invalid turn indices: {session.session_id}")
        print(json.dumps({"valid": True, "customers": len(files), "sessions": len(session_ids)}, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as error:
        print(f"Invalid dataset structure: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
