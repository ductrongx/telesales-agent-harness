"""Small UI state helpers; the backend owns conversations and message receipts."""
from __future__ import annotations

from uuid import uuid4


def new_message(content: str) -> dict:
    content = content.strip()
    if not content or len(content) > 16000:
        raise ValueError("Message must contain 1–16000 characters")
    return {"client_message_id": str(uuid4()), "content": content}


def merge_messages(existing: list[dict], incoming: list[dict]) -> list[dict]:
    rows = {row["id"]: row for row in existing}
    rows.update({row["id"]: row for row in incoming})
    return sorted(rows.values(), key=lambda row: row["sequence"])


def receipt_final(result) -> bool:
    """Only a definitive, protocol-consistent receipt may release a pending send."""
    data = result.data
    if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
        return False
    status = data.get("status")
    code = result.status_code
    if status in {"completed", "queued", "staff_owned", "closed"}:
        return code is not None and 200 <= code < 300
    if status == "failed":
        return code == 502
    if status == "interrupted":
        return code == 409
    return False


def refresh_messages(client, conversation_id: str, existing: list[dict]) -> tuple[list[dict], str | None]:
    """Fetch only new rows, exhausting pages; never drop cached rows on a poll error."""
    rows = list(existing)
    cursor = max((row["sequence"] for row in rows), default=0)
    while True:
        result = client.messages(conversation_id, after_sequence=cursor, limit=100)
        if not result.ok:
            return rows, result.error_message or "Chưa cập nhật được lịch sử."
        page = result.data["messages"]
        if not page:
            return rows, None
        next_cursor = max(row["sequence"] for row in page)
        if next_cursor <= cursor:
            return rows, "Lịch sử chưa đúng thứ tự. Dữ liệu đã tải vẫn được giữ lại."
        rows = merge_messages(rows, page)
        cursor = next_cursor
        if len(page) < 100:
            return rows, None
