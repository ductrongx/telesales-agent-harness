"""Load the spoken turns without interpreting or changing entity annotations."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Turn:
    idx: int
    speaker: str
    text: str


@dataclass(frozen=True)
class Dialogue:
    id: str
    customer_gender: str
    agent_gender: str
    turns: tuple[Turn, ...]
    customer_region: str | None = None


def load_data(path: Path, dialogue_ids: list[str] | None = None) -> list[Dialogue]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = document.get("dialogues")
    if not isinstance(rows, list):
        raise ValueError(f"{path}: expected an object containing dialogues[]")
    selected = set(dialogue_ids) if dialogue_ids else None
    result = []
    seen = set()
    for row in rows:
        identifier = row.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", identifier):
            raise ValueError(f"Unsafe or missing dialogue id: {identifier!r}")
        if identifier in seen:
            raise ValueError(f"Duplicate dialogue id: {identifier}")
        seen.add(identifier)
        if selected is not None and identifier not in selected:
            continue
        genders = [row.get("customer_gender"), row.get("agent_gender")]
        if any(gender not in ("m", "f", "u") for gender in genders):
            raise ValueError(f"{identifier}: gender must be m, f, or u")
        region = row.get("customer_region")
        if region not in (None, "bac", "trung", "nam"):
            raise ValueError(f"{identifier}: customer_region must be bac, trung, nam, or null")
        turns = []
        for index, turn in enumerate(row.get("turns", []), start=1):
            text = turn.get("text")
            speaker = turn.get("speaker")
            if turn.get("idx") != index or speaker not in ("C", "A") or not isinstance(text, str) or not text.strip():
                raise ValueError(f"{identifier}: invalid turn {index}")
            turns.append(Turn(index, speaker, text))
        if not turns:
            raise ValueError(f"{identifier}: no spoken turns")
        result.append(Dialogue(identifier, *genders, tuple(turns), region))
    if selected is not None and selected - seen:
        raise ValueError(f"Unknown dialogue ids: {', '.join(sorted(selected - seen))}")
    return result

