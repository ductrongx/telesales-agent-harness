"""Chat by hand against a real model, with long-term memory on.

    python -X utf8 scripts/chat_memory.py

``agent.cli`` builds its runtime with no memory, which is the evaluation's baseline. This is
the other condition: same runtime, same graph, same CRM MCP server, plus a ``MemoryServices``
on a SQLite file that outlives the process.

This terminal shows the conversation. What memory stored, in what shape, and how long each
layer took goes to ``<db>.turns.jsonl`` for ``watch_memory.py`` to display in a second
terminal.

Needs credentials and the ``commerce`` MCP server. For a scripted version that needs neither,
see ``demo_memory.py``.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from collections import Counter
from contextlib import AsyncExitStack
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# A Windows console defaults to cp1252, which cannot encode Vietnamese.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402
from rich.console import Console, Group  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.prompt import Prompt  # noqa: E402
from rich.table import Table  # noqa: E402
from rich.text import Text  # noqa: E402

from ecommerce_callcenter_agent.agent.contracts import AgentRequest  # noqa: E402
from ecommerce_callcenter_agent.agent.memory import MemoryServices  # noqa: E402
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime  # noqa: E402
from ecommerce_callcenter_agent.identity.resolver import resolve_identity  # noqa: E402
from ecommerce_callcenter_agent.llm.client import LLMClient  # noqa: E402
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH  # noqa: E402
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome  # noqa: E402
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore  # noqa: E402
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient  # noqa: E402

DEFAULT_DB = ROOT / ".local" / "memory_chat.db"
#: Recall methods whose time counts as "memory read" for a turn.
READ_METHODS = ("call_brief", "profile_view", "recent_episodes", "open_journeys",
                "freshness_audit")
COMMANDS = (
    ("/brief", "call brief — đúng thứ cuộc gọi sau nhận được"),
    ("/db", "đường dẫn file SQLite và lệnh soi nó"),
    ("/close", "đóng cuộc gọi: chọn kết quả, duyệt tóm tắt, rồi thoát"),
    ("/quit", "thoát, không đóng cuộc gọi"),
)
console = Console()


class _Timed:
    """Times every call to ``inner``. A wrapper, so the timed path stays the real one."""

    def __init__(self, inner, log: dict[str, float]) -> None:
        self._inner, self._log = inner, log

    def __getattr__(self, name: str):
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute

        def timed(*args, **kwargs):
            started = time.perf_counter()
            try:
                return attribute(*args, **kwargs)
            finally:
                elapsed = (time.perf_counter() - started) * 1000
                self._log[name] = self._log.get(name, 0.0) + elapsed

        return timed


class WatchedServices(MemoryServices):
    """``MemoryServices`` that records the last turn's write result and its timings."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.timings: dict[str, float] = {}
        self.last_result = None

    def write_engine(self, call_date):
        engine = super().write_engine(call_date)
        watcher = self

        class _Watched(_Timed):
            def write_turn(self, **kwargs):
                started = time.perf_counter()
                result = engine.write_turn(**kwargs)
                watcher.timings["write"] = (time.perf_counter() - started) * 1000
                watcher.last_result = result
                return result

        return _Watched(engine, self.timings)

    def recall_engine(self, call_date):
        return _Timed(super().recall_engine(call_date), self.timings)


def _table(title: str, *columns: tuple[str, str]) -> Table:
    table = Table(title=title, title_justify="left", title_style="bold",
                  header_style="dim", border_style="grey37", expand=False)
    for header, justify in columns:
        table.add_column(header, justify=justify, overflow="fold")
    return table


def brief_table(brief: dict, fields: tuple[str, ...] | None = None) -> Table:
    table = _table("CALL BRIEF", ("trường", "left"), ("giá trị", "left"))
    for field in fields or tuple(brief):
        value = brief[field]
        table.add_row(field, Text(str(value), style="" if value not in ([], {}, None, False)
                                  else "dim"))
    return table


def help_table() -> Table:
    table = _table("LỆNH", ("gõ", "left"), ("làm gì", "left"))
    for command, description in COMMANDS:
        table.add_row(Text(command, style="cyan"), description)
    return table


MODES = (
    ("1", "Cuộc gọi ĐẦU TIÊN",
     "Xoá sạch file bộ nhớ rồi bắt đầu từ trắng. Dùng khi muốn thấy memory ghi lần đầu."),
    ("2", "Khách GỌI LẠI",
     "Giữ nguyên bộ nhớ, mở phiên mới với ngày muộn hơn. Đây là bài kiểm tra "
     "'lần 2 có lấy được thông tin cũ không'."),
    ("3", "Tiếp tục phiên đang mở",
     "Nói thêm trong một cuộc gọi chưa đóng."),
    ("0", "Thoát", ""),
)


def db_snapshot(db: Path) -> dict:
    """What the file already holds. Read-only, and an absent file is an empty start."""
    empty = {"exists": False, "facts": 0, "episodes": 0, "open_sessions": (),
             "last_date": None, "customers": ()}
    if not db.exists():
        return empty
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
    except sqlite3.Error:
        return empty
    try:
        facts = connection.execute(
            "SELECT count(*) AS n FROM profile_fact "
            "WHERE lifecycle_status IN ('active', 'stale')").fetchone()["n"]
        rows = connection.execute(
            "SELECT business_session_ref, call_date, status, customer_ref FROM episode "
            "ORDER BY call_date, opened_at").fetchall()
    except sqlite3.Error:
        return empty
    finally:
        connection.close()
    return {
        "exists": True, "facts": facts, "episodes": len(rows),
        "open_sessions": tuple(row["business_session_ref"] for row in rows
                               if row["status"] == "open"),
        "last_date": rows[-1]["call_date"] if rows else None,
        "customers": tuple({row["customer_ref"] for row in rows}),
    }


def menu_panel(db: Path, snapshot: dict) -> Panel:
    table = Table.grid(padding=(0, 2))
    table.add_column(justify="right", style="bold cyan")
    table.add_column()
    for key, title, detail in MODES:
        table.add_row(key, Text.assemble((title, "bold"),
                                         ("\n" + detail if detail else "", "dim")))
    if snapshot["exists"]:
        state = (f"Bộ nhớ hiện có: [bold]{snapshot['facts']}[/bold] fact · "
                 f"[bold]{snapshot['episodes']}[/bold] cuộc gọi")
        if snapshot["last_date"]:
            state += f" · cuộc gần nhất ngày [bold]{snapshot['last_date']}[/bold]"
        if snapshot["open_sessions"]:
            state += f" · phiên đang mở: {', '.join(snapshot['open_sessions'])}"
    else:
        state = "[dim]Chưa có file bộ nhớ — lần chạy đầu tiên.[/dim]"
    return Panel(Group(table, Text(""), Text.from_markup(state),
                       Text.from_markup(f"[dim]File:[/dim] {db}")),
                 title="CHỌN VIỆC CẦN LÀM", border_style="cyan", title_align="left")


def steps_panel(mode: str, session: str, date: str) -> Panel:
    common = [
        "Mở terminal thứ hai và chạy:",
        "    python -X utf8 scripts/watch_memory.py",
        "",
    ]
    if mode == "1":
        steps = common + [
            "1. Gõ một câu có thông tin về khách, ví dụ: phòng em 22 mét vuông",
            "2. Terminal 2: xem dòng GHI xuất hiện, fact vào bảng profile_fact",
            "3. Gõ: à nhầm, phòng em 28 mét vuông",
            "4. Terminal 2: fact cũ chuyển sang LỊCH SỬ, hàng mới rev2",
            "5. Gõ /close để kết thúc cuộc gọi",
            "6. Chạy lại script, chọn [bold]2[/bold] để xem nó có nhớ không",
        ]
    elif mode == "2":
        steps = common + [
            f"1. Khung CALL BRIEF ngay dưới đây là thứ memory lấy được từ các cuộc trước",
            "   - is_returning phải là True",
            "   - must_not_ask là những thứ KHÔNG được hỏi lại",
            "2. Gõ: chị gọi lại về cái hôm trước — xem agent có nhắc đúng không",
            "3. Terminal 2: khung LẤY ĐƯỢC GÌ TỪ BỘ NHỚ CŨ cho biết độ trễ đọc",
            "4. Gõ /close khi xong",
        ]
    elif mode == "3":
        steps = common + [
            f"Đang nói tiếp trong phiên [bold]{session}[/bold], ngày [bold]{date}[/bold].",
            "Episode cũ được dùng lại, không tạo cuộc gọi mới.",
        ]
    else:
        steps = ["Chỉ đọc, không ghi gì."]
    return Panel(Group(*[Text.from_markup(line) for line in steps]),
                 title="QUY TRÌNH", border_style="grey37", title_align="left")


def next_date(last: str | None, fallback: str) -> str:
    """Three days on, so freshness rules are actually exercised instead of trivially passing."""
    if not last:
        return fallback
    try:
        return (date.fromisoformat(last) + timedelta(days=3)).isoformat()
    except ValueError:
        return fallback


def choose_mode(args, db: Path) -> tuple[str, dict] | None:
    """The mode and the settings it implies; ``None`` means the answer was "thoát"."""
    snapshot = db_snapshot(db)
    console.print(menu_panel(db, snapshot))
    mode = Prompt.ask("Chọn", choices=[key for key, _, _ in MODES], default="1",
                      console=console)
    if mode == "0":
        return None
    if mode == "1":
        # The file, not the erasure API: "start from nothing" is not a deletion request.
        for path in (db, trace_file(db), db.with_name(db.name + "-wal"),
                     db.with_name(db.name + "-shm")):
            path.unlink(missing_ok=True)
        return mode, {"session": Prompt.ask("Tên phiên", default="cuoc-1", console=console),
                      "date": Prompt.ask("Ngày nghiệp vụ", default=args.date,
                                         console=console)}
    if mode == "2":
        if not snapshot["exists"] or snapshot["episodes"] == 0:
            console.print("[yellow]Chưa có cuộc gọi nào trong bộ nhớ — "
                          "chạy mục 1 trước, rồi /close.[/yellow]")
            return choose_mode(args, db)
        suggested = f"cuoc-{snapshot['episodes'] + 1}"
        return mode, {"session": Prompt.ask("Tên phiên mới", default=suggested,
                                            console=console),
                      "date": Prompt.ask("Ngày nghiệp vụ",
                                         default=next_date(snapshot["last_date"], args.date),
                                         console=console)}
    if mode == "3":
        if not snapshot["open_sessions"]:
            console.print("[yellow]Không có phiên nào đang mở.[/yellow]")
            return choose_mode(args, db)
        return mode, {"session": Prompt.ask("Phiên", choices=list(snapshot["open_sessions"]),
                                            default=snapshot["open_sessions"][0],
                                            console=console),
                      "date": Prompt.ask("Ngày nghiệp vụ",
                                         default=snapshot["last_date"] or args.date,
                                         console=console)}
    return mode, {"session": args.session, "date": args.date}


def trace_file(db: Path) -> Path:
    """Per-turn telemetry, named after the database so each ``--db`` gets its own."""
    return db.with_suffix(".turns.jsonl")


def _write_rows(result) -> list[dict]:
    """The turn's outcomes. From ``TurnWriteResult``, not the ledger: refusals never reach it."""
    if result is None:
        return []
    rows = [{
        "verdict": "committed" if outcome.committed else "refused",
        "candidate": outcome.candidate_id,
        "op": None if outcome.receipt is None else str(outcome.receipt.op),
        "revision": None if outcome.receipt is None else outcome.receipt.revision,
        "reason": outcome.reason_code,
    } for outcome in result.outcomes]
    rows += [{
        "verdict": "committed" if getattr(event, "appended", False) else "refused",
        "candidate": "event", "op": "append", "revision": None,
        "reason": getattr(event, "reason_code", None),
    } for event in result.events]
    return rows


def _record_turn(path: Path, record: dict) -> None:
    """Append one turn. The sidecar only observes the run, so a write failure is reported."""
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as error:  # noqa: BLE001 - telemetry must not break the conversation
        console.print(f"[yellow]không ghi được trace:[/yellow] {error}")


async def chat(args) -> int:
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    db = Path(args.db).resolve()
    db.parent.mkdir(parents=True, exist_ok=True)
    if not args.no_menu:
        chosen = choose_mode(args, db)
        if chosen is None:
            return 0
        mode, settings = chosen
        args.session, args.date = settings["session"], settings["date"]
        console.print(steps_panel(mode, args.session, args.date))
    store = SqliteMemoryStore(db)
    store.migrate()
    services = WatchedServices(store=store)
    trace_path = trace_file(db)
    try:
        return await _loop(args, db, services, trace_path)
    finally:
        # In a finally: on Windows a held handle makes the next run open a locked database.
        store.close()
        console.print(f"\n[dim]File vẫn còn:[/dim] {db}")


OUTCOMES = (
    ("1", EpisodeOutcome.HEN_GOI_LAI, "khách hẹn gọi lại"),
    ("2", EpisodeOutcome.CHOT_DON, "đã chốt đơn"),
    ("3", EpisodeOutcome.TU_CHOI, "khách từ chối"),
    ("4", EpisodeOutcome.CHUYEN_MAY, "chuyển máy cho người khác"),
    ("5", EpisodeOutcome.KHAC, "khác"),
)

SUMMARY_PROMPT = (
    "Tóm tắt cuộc gọi chăm sóc khách hàng dưới đây thành 2-4 câu tiếng Việt, "
    "từ 20 đến 800 ký tự. Chỉ nêu điều đã xảy ra trong hội thoại: khách hỏi gì, "
    "đã tư vấn gì, còn vướng gì. Không suy đoán, không thêm giá hay mã sản phẩm "
    "không có trong hội thoại. Trả về đúng phần tóm tắt, không thêm tiêu đề."
)


async def _summarise(client, state) -> str | None:
    """Ask the ``summary`` model alias to write this call's summary.

    ``None`` when there is nothing to summarise or the model could not be reached; the caller
    then asks for the text rather than inventing one, which is what a default flag value was.
    """
    # The checkpoint holds LangChain message objects, not dicts, and a host that built the
    # state itself may hold dicts -- so both shapes are read rather than assumed.
    lines = []
    for message in state.get("messages") or []:
        if isinstance(message, dict):
            content, role = message.get("content"), message.get("role", "")
        else:
            content, role = getattr(message, "content", None), getattr(message, "type", "")
        if content:
            speaker = "Khách" if role in ("user", "human") else "Agent"
            lines.append(f"{speaker}: {content}")
    if not lines:
        return None
    transcript = "\n".join(lines)
    try:
        response = await client.acompletion(
            model="summary",
            messages=[{"role": "system", "content": SUMMARY_PROMPT},
                      {"role": "user", "content": transcript}])
    except Exception as error:  # noqa: BLE001 - a summary is not worth failing a close over
        console.print(f"[yellow]không gọi được model summary:[/yellow] {error}")
        return None
    text = (response.choices[0].message.content or "").strip()
    # 20..800 is Episode's bound. Checked here so a terse model becomes a question.
    return text if 20 <= len(text) <= 800 else None


async def _closing_record(client, state, args) -> tuple[str | None, EpisodeOutcome]:
    """The summary and outcome to close with: both appear in the next call's brief."""
    if args.summary is not None:
        # The non-interactive path. Length checked here so the failure names the bound.
        if not 20 <= len(args.summary) <= 800:
            console.print(f"[yellow]--summary dài {len(args.summary)} ký tự[/yellow] — "
                          "Episode chỉ nhận 20–800.")
            return None, EpisodeOutcome.KHAC
        return args.summary, EpisodeOutcome.KHAC
    table = Table.grid(padding=(0, 2))
    table.add_column(justify="right", style="bold cyan")
    table.add_column()
    for key, _, label in OUTCOMES:
        table.add_row(key, label)
    console.print(Panel(table, title="KẾT QUẢ CUỘC GỌI", border_style="cyan",
                        title_align="left"))
    choice = Prompt.ask("Chọn", choices=[key for key, _, _ in OUTCOMES], default="5",
                        console=console)
    outcome = next(value for key, value, _ in OUTCOMES if key == choice)

    with console.status("[dim]đang tóm tắt cuộc gọi…[/dim]"):
        summary = await _summarise(client, state)
    if summary:
        console.print(Panel(summary, title="TÓM TẮT (model summary viết)",
                            border_style="grey37", title_align="left"))
        if Prompt.ask("Dùng tóm tắt này?", choices=["y", "n"], default="y",
                      console=console) == "y":
            return summary, outcome
    while True:
        text = Prompt.ask("Tóm tắt (20–800 ký tự, /huy để quay lại)",
                          console=console).strip()
        if text == "/huy":
            return None, outcome
        if 20 <= len(text) <= 800:
            return text, outcome
        console.print(f"[yellow]Dài {len(text)} ký tự[/yellow] — Episode chỉ nhận 20–800, "
                      "vì call brief của cuộc sau trích nguyên văn nó.")


async def _resolve(crm, phone: str) -> str | None:
    """The one customer this phone belongs to. ``None`` covers both nobody and several --
    reading an ambiguous number as its first match hands one person's memory to another.
    """
    try:
        result = await resolve_identity({"phone": phone}, None, crm)
    except Exception as error:  # noqa: BLE001 - a lookup failure is not a crash
        console.print(f"[yellow]không tra được CRM:[/yellow] {error}")
        return None
    if result.identity_status != "resolved":
        console.print(f"[yellow]định danh {result.identity_status}[/yellow] "
                      f"({result.reason}) — brief mở màn sẽ trống")
        return None
    return result.customer_ref


async def _loop(args, db, services, trace_path: Path) -> int:
    async with AsyncExitStack() as resources:
        crm = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json")
        await resources.enter_async_context(crm)
        try:
            client = LLMClient()
        except KeyError as error:
            # The router names the variable it wants; say which one rather than letting a
            # raw KeyError traceback stand in for "you have no .env".
            console.print(Panel(
                f"Thiếu biến môi trường: [bold red]{error.args[0]}[/bold red]\n\n"
                "Chép [cyan].env.example[/cyan] thành [cyan].env[/cyan] rồi điền khoá, "
                "hoặc đặt biến đó trong shell.\n"
                f"File .env được đọc từ: {DEFAULT_CONFIG_PATH.parents[1] / '.env'}",
                title="Không khởi tạo được LLM", border_style="red"))
            return 1
        runtime = AgentRuntime(client, crm_client=crm, memory=services,
                               turn_timeout=args.turn_timeout)

        console.print(Panel(
            Group(
                Text.assemble(("Phiên   ", "dim"), (args.session, "bold"),
                              ("      ngày nghiệp vụ  ", "dim"), (args.date, "bold"),
                              ("      SĐT  ", "dim"), (args.phone, "bold")),
                Text.assemble(("DB      ", "dim"), (str(db), "")),
                Text.assemble(("Theo dõi", "dim"),
                              ("  python -X utf8 scripts/watch_memory.py", "cyan"),
                              (f" --db {db}", "cyan")),
                Text.assemble(("Lệnh    ", "dim"),
                              ("/help  /brief  /db  /close  /quit", "cyan")),
            ),
            title="Chat có bộ nhớ dài hạn", border_style="cyan"))

        # Keyed by customer_ref, so the number goes through CRM first. Looking the brief up
        # by phone finds nothing, and a returning customer then reads as a new one.
        customer_ref = args.customer or await _resolve(crm, args.phone)
        started = time.perf_counter()
        brief = services.recall_engine(args.date).call_brief(
            customer_ref=customer_ref or args.phone, customer_phone=args.phone,
            customer_name=args.name)
        recall_ms = (time.perf_counter() - started) * 1000
        console.print(brief_table(brief, ("is_returning", "n_previous_sessions",
                                          "must_not_ask", "stale_warnings",
                                          "suggested_opening")))
        console.print(f"[dim]dựng brief mất {recall_ms:.1f} ms[/dim]")
        # Recorded as its own kind of line: it answers "did the second run find the first
        # run's memory", which is a question about the session, not about any one turn.
        _record_turn(trace_path, {
            "kind": "recall", "session": args.session, "call_date": args.date,
            "asked_at": datetime.now().isoformat(timespec="seconds"),
            "is_returning": brief["is_returning"],
            "n_previous_sessions": brief["n_previous_sessions"],
            "must_not_ask": brief["must_not_ask"],
            "stale_warnings": brief["stale_warnings"],
            "profile_facts": brief["profile_facts"],
            "last_session": brief["last_session"],
            "customer_ref": customer_ref,
            "recall_ms": round(recall_ms, 2),
        })

        turn_number = 0
        while True:
            try:
                message = Prompt.ask("\n[bold cyan]Bạn[/bold cyan]", console=console).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not message:
                continue
            if message in ("/help", "/?"):
                console.print(help_table())
                continue
            if message == "/quit":
                break
            if message == "/db":
                console.print(Panel(
                    f"{db}\n\n[dim]soi bằng tay:[/dim]\n"
                    f'sqlite3 "{db}" "SELECT btc_export_key, value_json, lifecycle_status, '
                    'confirmation_status FROM profile_fact;"',
                    title="File SQLite", border_style="grey37"))
                continue
            if message == "/brief":
                console.print(brief_table(services.recall_engine(args.date).call_brief(
                    customer_ref=customer_ref or args.phone, customer_phone=args.phone,
                    customer_name=args.name)))
                continue
            if message == "/close":
                state = await runtime.session_state(args.session)
                # Asked before closing: afterwards there is no episode either way, so the
                # two outcomes would be indistinguishable.
                had_episode = services.write_engine(args.date).episodes.current_episode(
                    args.session) is not None
                if state:
                    summary, outcome = await _closing_record(client, state, args)
                    if summary is None:
                        continue
                    try:
                        runtime.close_session(
                            state, summary_text=summary, outcome=outcome)
                    except Exception as error:  # noqa: BLE001 - report, do not crash a chat
                        console.print(Panel(str(error), title="Không đóng được episode",
                                            border_style="red"))
                        break
                    if had_episode:
                        console.print("[green]Episode đã đóng[/green] — lần chạy sau sẽ "
                                      "thấy nó trong call brief.")
                    else:
                        # Saying "closed" here would be false: with nothing stored there was
                        # no episode to close, and the session is filed as unidentified
                        # instead. A reader needs to know which of the two happened.
                        console.print(
                            "[yellow]Không có episode để đóng[/yellow] — lượt nào cũng "
                            "không sinh fact, nên phiên này được ghi là phiên không xác "
                            "định (orphan) và [bold]sẽ không[/bold] xuất hiện trong call "
                            "brief lần sau.")
                break

            if message.startswith("/"):
                # Last, after every real command: placed first it swallowed /close itself.
                # Without it a mistyped "/clone" went to the model as if a customer said it.
                console.print(f"[yellow]Không có lệnh {message}[/yellow] — "
                              "gõ /help để xem danh sách. Chưa gửi gì cho model.")
                continue

            turn_number += 1
            services.timings.clear()
            services.last_result = None
            started = time.perf_counter()
            with console.status("[dim]đang gọi model…[/dim]"):
                response = await runtime.run(AgentRequest(
                    session_id=args.session, turn_id=f"t{turn_number}-{uuid4().hex[:6]}",
                    message=message, channel="hotline", call_date=args.date,
                    identifiers={"phone": args.phone}))
            total = (time.perf_counter() - started) * 1000

            console.print(Panel(response.reply or f"[{response.status}]",
                                title="Agent", border_style="green" if response.reply
                                else "red", title_align="left"))
            if response.error is not None:
                console.print(f"[red]lỗi:[/red] {response.error.code}")

            state = await runtime.session_state(args.session) or {}
            identity = state.get("identity") or {}
            customer_ref = identity.get("customer_ref") or customer_ref
            # To the sidecar, not this console: the conversation is what is read here.
            _record_turn(trace_path, {
                "kind": "turn",
                "session": args.session,
                "turn": turn_number,
                "asked_at": datetime.now().isoformat(timespec="seconds"),
                "message": message,
                "reply": response.reply or f"[{response.status}]",
                "status": response.status,
                "error": None if response.error is None else response.error.code,
                "identity_status": identity.get("status"),
                "identity_reason": identity.get("reason"),
                "customer_ref": customer_ref,
                "total_ms": round(total, 1),
                "read_ms": round(sum(ms for name, ms in services.timings.items()
                                     if name in READ_METHODS), 1),
                "write_ms": round(services.timings.get("write", 0.0), 1),
                "writes": _write_rows(services.last_result),
            })

    return 0


def _seeded_phone() -> str:
    """A phone the CRM resolves to exactly one customer. A shared number goes to
    ``ambiguous`` and memory then refuses to write -- worth seeing, but by choice.
    """
    seed = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
        encoding="utf-8"))["customers"]
    counts = Counter(customer["phone"] for customer in seed)
    for customer in seed:
        if counts[customer["phone"]] == 1:
            return customer["phone"]
    raise SystemExit("crm_seed.json has no customer with a phone number of their own")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="file SQLite; mặc định .local/memory_chat.db (ngoài git)")
    # No literal: a seeded phone is a CRM identifier the repo guard keeps out of the tree.
    parser.add_argument("--phone", default=None,
                        help="SĐT tra CRM; bỏ trống thì lấy một số duy nhất từ crm_seed.json")
    parser.add_argument("--customer", default=None,
                        help="customer_ref dùng cho call brief trước khi lượt đầu resolve")
    parser.add_argument("--name", default="Khách", help="tên hiển thị trong call brief")
    parser.add_argument("--session", default="chat-tay", help="session_id")
    parser.add_argument("--date", default="2026-10-15",
                        help="ngày nghiệp vụ; đổi nó để thử fact hết hiệu lực")
    # No default: the next call's brief would quote it as if it described the call.
    parser.add_argument("--summary", default=None,
                        help="bỏ trống: /close tự tóm tắt bằng model rồi hỏi ông duyệt")
    parser.add_argument("--turn-timeout", type=float, default=60.0)
    parser.add_argument("--no-menu", action="store_true",
                        help="bỏ qua menu, dùng thẳng --session và --date")
    args = parser.parse_args()
    if args.phone is None:
        args.phone = _seeded_phone()
    return asyncio.run(chat(args))


if __name__ == "__main__":
    raise SystemExit(main())
