#!/usr/bin/env python
"""Soát những hội thoại đang có nhiều hơn một lịch gọi lại cùng mở.

Vì sao cần: trước khi bất biến "một hội thoại một lịch đang mở" được đưa vào, một lần khách
đổi giờ có thể sinh thêm hàng mới thay vì dời hàng cũ. Những hàng sinh ra trong giai đoạn đó
vẫn nằm trong sổ lịch, và nhân viên vẫn thấy một cuộc hẹn mà khách đã bỏ.

Công cụ này CHỈ ĐỌC. Nó không xóa, không sửa, không gọi API. Với mỗi hội thoại có nhiều lịch
mở, nó in bằng chứng của từng hàng rồi nêu đề xuất; việc quyết định là của người vận hành, và
thao tác đóng một lịch đã dùng đúng endpoint sẵn có:

    POST /staff/callbacks/{id}/outcome
    {"staff_id": "<người quyết định>", "outcome": "cancelled",
     "note": "Khách đã đổi sang <giờ mới>; lịch này là bản bị thay thế."}

Cố ý không xóa theo ``customer_ref``: một khách có thể có hai cuộc hẹn hợp lệ ở hai hội thoại
khác nhau, và một lịch do nhân viên đặt thêm cũng là lịch thật.

Dùng:  python scripts/dev/callback_duplicates.py <đường dẫn chat.sqlite3>
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

OPEN = ("scheduled", "noanswer")


def report(path: Path) -> int:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in connection.execute(
            "SELECT id, conversation_id, callback_at, moved_from, move_reason, status, attempts,"
            " external_callback_id, turn_id, source, created_at, updated_at"
            f" FROM callbacks WHERE status IN {OPEN} ORDER BY conversation_id, created_at")]
    except sqlite3.OperationalError as error:
        print(f"Không đọc được bảng callbacks: {error}")
        return 2
    finally:
        connection.close()

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["conversation_id"], []).append(row)
    duplicates = {cid: items for cid, items in grouped.items() if len(items) > 1}

    print(f"Lịch đang mở: {len(rows)} · hội thoại có nhiều hơn một: {len(duplicates)}")
    if not duplicates:
        print("Không có gì phải xử lý.")
        return 0

    for conversation_id, items in duplicates.items():
        items.sort(key=lambda row: (row["created_at"], row["callback_at"]))
        newest = items[-1]
        print(f"\nHội thoại {conversation_id} · {len(items)} lịch đang mở")
        for row in items:
            mark = "giữ " if row is newest else "xem "
            print(f"  [{mark}] {row['id']}  {row['callback_at']}  status={row['status']}"
                  f"  attempts={row['attempts']}")
            print(f"          tạo lúc {row['created_at']} · lượt {row['turn_id']}"
                  f" · nguồn {row['source']} · mã {row['external_callback_id']}")
            if row["moved_from"]:
                print(f"          đã dời từ {row['moved_from']}"
                      f"{' · ' + row['move_reason'] if row['move_reason'] else ''}")
        # Bằng chứng nghiệp vụ: hàng được tạo sau là hàng khách chốt sau cùng, và nếu nó
        # mang moved_from thì chính nó đã là bản dời. Những hàng trước đó, nếu chưa từng
        # được dời và chưa có lần gọi nào, là ứng viên của một lần đặt trùng.
        superseded = [row for row in items[:-1]
                      if not row["moved_from"] and row["attempts"] == 0]
        if superseded:
            print(f"  → đề xuất: giữ {newest['callback_at']} ({newest['id']}),"
                  f" đóng {len(superseded)} lịch bị thay thế:")
            for row in superseded:
                print(f"      POST /staff/callbacks/{row['id']}/outcome"
                      f'  {{"outcome":"cancelled","staff_id":"<bạn>",'
                      f'"note":"Khách đã đổi sang {newest["callback_at"]}."}}')
        else:
            print("  → đề xuất: không tự quyết. Mỗi lịch ở đây đều có dấu vết đã dời hoặc"
                  " đã gọi, nên cần người đọc hội thoại rồi mới đóng.")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(report(Path(sys.argv[1])))
