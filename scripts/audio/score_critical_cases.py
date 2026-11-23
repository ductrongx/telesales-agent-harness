"""Score synthetic critical-error text pairs; these are not model outputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.evaluation.entity_metrics import score_entities


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path,
                        default=ROOT / "dataset/generated/asr/critical_error_cases.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = json.loads(args.cases.read_text(encoding="utf-8"))
    ids = [row["id"] for row in source["cases"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Critical case IDs must be unique")
    reference = {"dialogues": [{"id": row["id"], "full_text": row["reference_text"],
                                "entities": row["reference_entities"], "turns": []}
                               for row in source["cases"]]}
    predictions = {row["id"]: {"text": row["hypothesis_text"],
                               "entities": row["hypothesis_entities"], "turns": []}
                   for row in source["cases"]}
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "ground_truth.json").write_text(json.dumps(reference, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")
    (args.out / "hypotheses.json").write_text(json.dumps(predictions, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    text_score = wer_cer(str(args.out))
    entity_score = score_entities(reference, predictions)
    per_case = {identity: {"wer": text_score["per_dialogue"][identity]["wer"],
                           "cer": text_score["per_dialogue"][identity]["cer"],
                           "entity_errors": [error for error in entity_score["errors"]
                                             if error["id"] == identity]}
                for identity in ids}
    report = {"kind": source["kind"], "WER": text_score["WER"], "CER": text_score["CER"],
              "semantic_entity_metrics": entity_score, "per_case": per_case}
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    print(json.dumps({"WER": report["WER"], "CER": report["CER"],
                      "critical": entity_score["critical"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
