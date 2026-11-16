"""Optional, read-only JSON structure check for generated conversations."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset" / "genaration"))
from llm import ROOT
from schemas import GroundTruthDocument
from conversation_store import read_conversations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dataset" / "generated",
                        help="Dataset root containing conversation/conversations.jsonl")
    parser.add_argument("--ground-truth", type=Path, help="Validate this BTC-compatible ground-truth JSON directly")
    args = parser.parse_args()
    try:
        if args.ground_truth:
            if not args.ground_truth.exists():
                raise ValueError(f"Ground-truth file not found: {args.ground_truth}")
            gt = GroundTruthDocument.model_validate_json(args.ground_truth.read_text(encoding="utf-8"))
            print(json.dumps({"valid": True, "dialogues": len(gt.dialogues)}, ensure_ascii=False))
            return 0
        conversations = read_conversations(args.output_dir)
        if not conversations:
            raise ValueError("No scenario records found in conversation/conversations.jsonl")
        customers = {row.customer_id for row in conversations}
        sessions = sum(len(row.sessions) for row in conversations)
        print(json.dumps({"valid": True, "customers": len(customers),
                          "scenarios": len(conversations), "sessions": sessions}, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as error:
        print(f"Invalid dataset structure: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
