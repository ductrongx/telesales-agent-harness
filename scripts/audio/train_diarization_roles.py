"""Fit a local speaker role model while excluding evaluation scenario families."""
import argparse
import json
from pathlib import Path
import re

from ecommerce_callcenter_agent.audio.role_model import role_features


def read(path):
    return json.loads(path.read_bytes())["dialogues"]


def family(row):
    return row["id"].split("-", 1)[0]


def normalize(text):
    return re.sub(r"\W+", " ", text.casefold()).strip()


def main():
    from sklearn.linear_model import LogisticRegression

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--exclude", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    held_out = [row for path in args.exclude for row in read(path)]
    families = {family(row) for row in held_out}
    scenarios = {row["scenario_ref"] for row in held_out if row.get("scenario_ref")}
    excluded_text = {normalize(turn["text"]) for row in held_out for turn in row.get("turns", [])}
    rows = [row for row in read(args.source)
            if family(row) not in families and row.get("scenario_ref") not in scenarios]
    turns = [turn for row in rows for turn in row.get("turns", [])
             if turn["speaker"] in {"A", "C"} and normalize(turn["text"]) not in excluded_text]
    features = role_features().transform([turn["text"] for turn in turns])
    classifier = LogisticRegression(C=4).fit(features, [turn["speaker"] for turn in turns])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump({"version": 1, "weights": classifier.coef_[0].tolist(),
                   "intercept": float(classifier.intercept_[0]),
                   "training_turns": len(turns), "training_families": len({family(row) for row in rows})}, stream)
    print(f"Fit {len(turns)} turns from {len(rows)} dialogue rows.")


if __name__ == "__main__":
    main()
