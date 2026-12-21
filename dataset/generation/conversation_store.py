"""One JSONL record per (customer_id, journey_id); no per-customer file storage."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Iterable

from schemas import ScenarioConversation

CONVERSATIONS_FILE = "conversation/conversations.jsonl"


def _checked_rows(rows: Iterable[dict | ScenarioConversation], location: str) -> list[ScenarioConversation]:
    result = []
    scenarios, session_ids = set(), set()
    for line, raw in enumerate(rows, 1):
        try:
            row = ScenarioConversation.model_validate(raw)
            key = (row.customer_id, row.journey_id)
            if key in scenarios:
                raise ValueError(f"Duplicate scenario identity: {key}")
            scenarios.add(key)
            for session in row.sessions:
                if session.session_id in session_ids:
                    raise ValueError(f"Duplicate session ID: {session.session_id}")
                session_ids.add(session.session_id)
        except ValueError as error:
            raise ValueError(f"{location}:{line}: {error}") from error
        result.append(row)
    return result


def read_conversations(output_dir: Path) -> list[ScenarioConversation]:
    path = output_dir / CONVERSATIONS_FILE
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8-sig") as stream:
        for line, text in enumerate(stream, 1):
            try:
                rows.append(json.loads(text))
            except ValueError as error:
                raise ValueError(f"{path}:{line}: invalid JSON: {error}") from error
    return _checked_rows(rows, str(path))


def write_conversations(output_dir: Path, conversations: Iterable[dict | ScenarioConversation]) -> None:
    path = output_dir / CONVERSATIONS_FILE
    rows = _checked_rows(conversations, str(path))
    rows.sort(key=lambda row: (row.customer_id, row.journey_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False,
                                         prefix=".conversations-", suffix=".tmp") as stream:
            temporary = Path(stream.name)
            for row in rows:
                stream.write(json.dumps(row.model_dump(), ensure_ascii=False, allow_nan=False) + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
