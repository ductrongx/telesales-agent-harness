"""Guard the known frozen BTC scenarios from accidental feedback/tuning reuse."""
from __future__ import annotations

import json
from pathlib import Path


def validate_development_scenarios(path: str | Path) -> set[str]:
    directory = Path(path).resolve()
    if "test_set" in {part.casefold() for part in directory.parts}:
        raise ValueError("Frozen test-set scenarios cannot be used for development feedback")
    files = [file for file in sorted(directory.glob("*.json")) if not file.name.startswith("_")]
    if not files:
        raise ValueError("Development scenario directory is empty")
    provided = {json.loads(file.read_text(encoding="utf-8"))["scenario_id"] for file in files}
    repo = Path(__file__).resolve().parents[3]
    frozen_dir = repo / "dataset/btc/test_set/public_sample"
    frozen_ids = {json.loads(file.read_text(encoding="utf-8"))["scenario_id"]
                  for file in frozen_dir.glob("*.json") if not file.name.startswith("_")}
    overlap = provided & frozen_ids
    if overlap:
        raise ValueError("Frozen BTC sample scenario ids cannot be used as development feedback: "
                         + ", ".join(sorted(overlap)))
    return provided

