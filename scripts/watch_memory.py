"""Watch what long-term memory is doing, in a second terminal, while you chat in the first.

    python -X utf8 scripts/watch_memory.py

Run ``chat_memory.py`` in one terminal and this in another. The chat shows the conversation
and nothing else; this shows what the conversation did to memory: the rows now stored, the
writes and refusals of the last turn, where the file is, and how long each layer took.

Two sources, on purpose:

* the **SQLite file**, opened read-only, for anything that is actually stored. It is the
  system of record, so a watcher that re-derived state from a log would be able to disagree
  with it.
* the **turn sidecar** ``<db>.turns.jsonl``, written by the chat, for what the database does
  not hold: per-turn latency, and the candidates that were refused and so never reached the
  ledger.

Read-only throughout: it opens the database with ``mode=ro`` and never writes, so it cannot
disturb the run it is watching.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from rich.columns import Columns  # noqa: E402
from rich.console import Console, Group  # noqa: E402
from rich.live import Live  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402
from rich.text import Text  # noqa: E402

DEFAULT_DB = ROOT / ".local" / "memory_chat.db"
console = Console()


def _table(title: str, *columns: tuple[str, str]) -> Table:
    table = Table(title=title, title_justify="left", title_style="bold",
                  header_style="dim", border_style="grey37", expand=False)
    for header, justify in columns:
        table.add_column(header, justify=justify, overflow="fold")
    return table


def read_only(db: Path) -> sqlite3.Connection | None:
    """Open read-only, or ``None`` if the file is absent.

    ``mode=ro`` also stops SQLite creating an empty database for a wrong ``--db``, which
    would read as "no facts yet" rather than "wrong path".
    """
    if not db.exists():
        return None
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def facts_panel(connection: sqlite3.Connection) -> Table | Text:
    rows = connection.execute(
        "SELECT btc_export_key, value_json, lifecycle_status, confirmation_status, "
        "valid_until, revision, customer_ref FROM profile_fact "
        "WHERE lifecycle_status IN ('active', 'stale') "
        "ORDER BY btc_export_key").fetchall()
    if not rows:
        return Text("  chưa có fact nào", style="dim")
    table = _table("ĐANG LƯU — hàng hiện hành", ("khoá BTC", "left"), ("giá trị", "left"),
                   ("rev", "right"), ("vòng đời", "left"), ("xác nhận", "left"),
                   ("hết hiệu lực", "left"))
    for row in rows:
        table.add_row(
            row["btc_export_key"], str(json.loads(row["value_json"])), str(row["revision"]),
            Text(row["lifecycle_status"],
                 style="green" if row["lifecycle_status"] == "active" else "yellow"),
            Text(row["confirmation_status"],
                 style="green" if row["confirmation_status"] == "confirmed" else ""),
            row["valid_until"] or "—")
    return table


def history_panel(connection: sqlite3.Connection) -> Table | Text:
    rows = connection.execute(
        "SELECT btc_export_key, value_json, lifecycle_status, revision FROM profile_fact "
        "WHERE lifecycle_status NOT IN ('active', 'stale') "
        "ORDER BY btc_export_key, revision").fetchall()
    if not rows:
        return Text("  chưa có hàng nào bị thay thế", style="dim")
    table = _table("LỊCH SỬ — đã bị thay thế", ("khoá BTC", "left"), ("giá trị cũ", "left"),
                   ("rev", "right"), ("vòng đời", "left"))
    for row in rows:
        table.add_row(row["btc_export_key"], str(json.loads(row["value_json"])),
                      str(row["revision"]), Text(row["lifecycle_status"], style="dim"))
    return table


def episodes_panel(connection: sqlite3.Connection) -> Table | Text:
    rows = connection.execute(
        "SELECT business_session_ref, call_date, status, summary_state, outcome "
        "FROM episode ORDER BY opened_at").fetchall()
    # Orphans sit beside real calls: a session that stored nothing leaves no episode, and a
    # missing row is the hardest thing to notice in a list.
    try:
        orphans = connection.execute(
            "SELECT business_session_ref, call_date, identity_status_final, turn_count "
            "FROM orphan_episode ORDER BY recorded_at").fetchall()
    except sqlite3.Error:
        orphans = []
    if not rows and not orphans:
        return Text("  chưa có cuộc gọi nào", style="dim")
    table = _table("CUỘC GỌI", ("phiên", "left"), ("ngày", "left"), ("trạng thái", "left"),
                   ("tóm tắt", "left"), ("kết quả", "left"))
    for row in rows:
        table.add_row(row["business_session_ref"], row["call_date"],
                      Text(row["status"],
                           style="green" if row["status"] == "closed" else "yellow"),
                      row["summary_state"] or "—", row["outcome"] or "—")
    for row in orphans:
        table.add_row(Text(row["business_session_ref"], style="yellow"), row["call_date"],
                      Text("không xác định", style="yellow"),
                      Text(f"{row['turn_count']} lượt, không lưu gì", style="dim"),
                      Text(row["identity_status_final"], style="dim"))
    return table


def ledger_panel(connection: sqlite3.Connection, limit: int) -> Table | Text:
    rows = connection.execute(
        "SELECT op, commit_status, revision, reason_code, recorded_at FROM operation_ledger "
        "ORDER BY recorded_at DESC, operation_id DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        return Text("  nhật ký ghi còn trống", style="dim")
    table = _table(f"NHẬT KÝ GHI — {limit} dòng gần nhất", ("lúc", "left"), ("op", "left"),
                   ("rev", "right"), ("trạng thái", "left"), ("lý do", "left"))
    for row in rows:
        table.add_row(str(row["recorded_at"])[11:19], row["op"], str(row["revision"] or "—"),
                      Text(row["commit_status"],
                           style="green" if row["commit_status"] == "committed" else "yellow"),
                      row["reason_code"] or "—")
    return table


def read_turns(path: Path) -> list[dict]:
    """Every recorded turn. The chat appends while this reads, so a half-written last line
    is skipped and reappears complete on the next refresh.
    """
    if not path.exists():
        return []
    turns = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                turns.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return turns


def recall_panel(records: list[dict]) -> Panel:
    """What this run found before it said anything. The latest session only: a cumulative
    count would read as success even when the current run recalled nothing.
    """
    recalls = [record for record in records if record.get("kind") == "recall"]
    if not recalls:
        return Panel("[dim]chưa có lần gọi nào[/dim]", title="LẤY ĐƯỢC GÌ TỪ BỘ NHỚ CŨ",
                     border_style="grey37", title_align="left")
    last = recalls[-1]
    returning = bool(last["is_returning"])
    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim", justify="right")
    table.add_column()
    table.add_row("phiên này", f"{last['session']}   [dim]ngày[/dim] {last['call_date']}")
    table.add_row("khách cũ?", Text("CÓ — đã từng gọi" if returning else "KHÔNG — khách mới",
                                    style="bold green" if returning else "yellow"))
    table.add_row("số cuộc trước", str(last["n_previous_sessions"]))
    table.add_row("không được hỏi lại",
                  ", ".join(last["must_not_ask"]) if last["must_not_ask"]
                  else "[dim]trống[/dim]")
    facts = last.get("profile_facts") or {}
    table.add_row("fact mang sang",
                  ", ".join(f"{key}={value}" for key, value in facts.items()) if facts
                  else "[dim]trống[/dim]")
    table.add_row("cảnh báo quá hạn",
                  ", ".join(last["stale_warnings"]) if last["stale_warnings"]
                  else "[dim]trống[/dim]")
    table.add_row("độ trễ đọc", f"[bold]{last['recall_ms']:.2f} ms[/bold]")
    if len(recalls) > 1:
        earlier = ", ".join(f"{r['session']}:{r['recall_ms']:.1f}ms" for r in recalls[:-1])
        table.add_row("các lần trước", f"[dim]{earlier}[/dim]")
    return Panel(table, title="LẤY ĐƯỢC GÌ TỪ BỘ NHỚ CŨ",
                 border_style="green" if returning else "grey37", title_align="left")


def schema_panel(connection: sqlite3.Connection) -> Table:
    """Every table, its row count, and its column names -- a reader checking provenance
    wants to see ``source_turn_ref`` by name, not a count of columns.
    """
    names = [row["name"] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    table = _table("CẤU TRÚC DATABASE", ("bảng", "left"), ("hàng", "right"), ("cột", "left"))
    for name in names:
        try:
            rows = connection.execute(
                f"SELECT count(*) AS n FROM {name}").fetchone()["n"]  # noqa: S608
            columns = [row["name"] for row in connection.execute(f"PRAGMA table_info({name})")]
        except sqlite3.Error:
            rows, columns = "?", []
        style = "bold" if rows else "dim"
        table.add_row(Text(name, style=style), Text(str(rows), style=style),
                      Text(", ".join(columns), style="" if rows else "dim"))
    return table


def writes_panel(turns: list[dict]) -> Table | Text:
    turns = [turn for turn in turns if turn.get("kind", "turn") == "turn"]
    if not turns:
        return Text("  chưa có lượt nào", style="dim")
    last = turns[-1]
    if not last["writes"]:
        return Text(f"  lượt {last['turn']}: không sinh candidate nào — memory không được gọi",
                    style="dim")
    table = _table(f"LƯỢT {last['turn']} GHI GÌ", ("", "left"), ("candidate", "left"),
                   ("chi tiết", "left"))
    for row in last["writes"]:
        committed = row["verdict"] == "committed"
        detail = (f"op={row['op']}  rev{row['revision']}" if committed
                  else (row["reason"] or "không nêu lý do"))
        table.add_row(Text("GHI" if committed else "TỪ CHỐI",
                           style="bold green" if committed else "bold yellow"),
                      row["candidate"],
                      Text(detail, style="" if committed else "yellow"))
    return table


def latency_panel(turns: list[dict]) -> Table | Text:
    turns = [turn for turn in turns if turn.get("kind", "turn") == "turn"]
    if not turns:
        return Text("  chưa đo được gì", style="dim")
    table = _table("ĐỘ TRỄ", ("phiên", "left"), ("lượt", "right"), ("tổng", "right"),
                   ("mem đọc", "right"), ("mem ghi", "right"), ("model+tool", "right"),
                   ("mem %", "right"))
    for turn in turns[-8:]:
        total, read, write = turn["total_ms"], turn["read_ms"], turn["write_ms"]
        share = f"{(read + write) / total * 100:.2f}%" if total else "—"
        # Turn numbers restart each call, so two rows labelled "1" are two calls.
        table.add_row(turn.get("session", "—"), str(turn["turn"]), f"{total:,.0f}",
                      f"{read:.1f}", f"{write:.1f}", f"{total - read - write:,.0f}", share)
    if len(turns) > 1:
        totals = sorted(turn["total_ms"] for turn in turns)
        memory = [turn["read_ms"] + turn["write_ms"] for turn in turns]
        table.add_section()
        # Nearest rank: interpolating between two measurements would invent precision.
        rank = max(0, (len(totals) * 95 + 99) // 100 - 1)
        table.add_row(Text("tổng", style="dim"),
                      Text(f"{len(turns)}", style="dim"),
                      Text(f"p95 {totals[rank]:,.0f}", style="dim"),
                      Text(f"{sum(turn['read_ms'] for turn in turns) / len(turns):.1f}",
                           style="dim"),
                      Text(f"{sum(turn['write_ms'] for turn in turns) / len(turns):.1f}",
                           style="dim"),
                      Text("tb", style="dim"),
                      Text(f"{max(memory) / max(totals) * 100:.2f}% xấu nhất", style="dim"))
    return table


def file_panel(db: Path, connection: sqlite3.Connection) -> Panel:
    def size(path: Path) -> str:
        return f"{path.stat().st_size / 1024:,.1f} KB" if path.exists() else "—"

    counts = {}
    for name in ("profile_fact", "episode", "episode_event", "orphan_episode",
                 "operation_ledger", "admission_audit", "deletion_marker"):
        try:
            counts[name] = connection.execute(
                f"SELECT count(*) AS n FROM {name}").fetchone()["n"]  # noqa: S608 - fixed list
        except sqlite3.Error:
            counts[name] = "?"
    rows = "   ".join(f"[dim]{name}[/dim] {value}" for name, value in counts.items())
    return Panel(
        f"{db}\n"
        f"[dim]db[/dim] {size(db)}   "
        f"[dim]-wal[/dim] {size(db.with_name(db.name + '-wal'))}   "
        f"[dim]-shm[/dim] {size(db.with_name(db.name + '-shm'))}\n{rows}",
        title="LƯU Ở ĐÂU", border_style="grey37", title_align="left")


def render(db: Path, trace: Path, ledger_rows: int, show_schema: bool = False):
    connection = read_only(db)
    if connection is None:
        return Panel(
            f"Chưa có file: {db}\n\n[dim]Nó được tạo khi chat_memory.py chạy lần đầu. "
            "Sai đường dẫn thì truyền --db.[/dim]",
            title="Đang chờ", border_style="yellow")
    try:
        turns = read_turns(trace)
        panels = [
            file_panel(db, connection),
            recall_panel(turns),
            writes_panel(turns),
            facts_panel(connection),
            Columns([history_panel(connection), episodes_panel(connection)], padding=(0, 3)),
            latency_panel(turns),
            ledger_panel(connection, ledger_rows),
        ]
        if show_schema:
            panels.append(schema_panel(connection))
        return Group(
            *panels,
            Text(f"cập nhật {time.strftime('%H:%M:%S')} · Ctrl+C để thoát", style="dim"),
        )
    finally:
        # Closed every refresh: a long-lived reader blocks WAL checkpointing, so watching
        # would quietly change what it watches.
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="file SQLite mà chat_memory.py đang dùng")
    parser.add_argument("--interval", type=float, default=1.0, help="giây giữa hai lần đọc")
    parser.add_argument("--ledger", type=int, default=8, help="số dòng nhật ký ghi hiển thị")
    parser.add_argument("--once", action="store_true",
                        help="in một lần rồi thoát, không theo dõi liên tục")
    parser.add_argument("--schema", action="store_true",
                        help="hiện thêm bảng cấu trúc database (tên bảng, số hàng, các cột)")
    args = parser.parse_args()

    db = Path(args.db).resolve()
    trace = db.with_suffix(".turns.jsonl")
    if args.once:
        console.print(render(db, trace, args.ledger, args.schema))
        return 0
    try:
        with Live(render(db, trace, args.ledger, args.schema), console=console,
                  refresh_per_second=4, screen=False) as live:
            while True:
                time.sleep(args.interval)
                live.update(render(db, trace, args.ledger, args.schema))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
