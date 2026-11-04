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
import os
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
from ecommerce_callcenter_agent.memory.models import (  # noqa: E402
    AdmissionDecision, EpisodeOutcome,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore  # noqa: E402
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient  # noqa: E402

DEFAULT_DB = ROOT / ".local" / "memory_chat.db"
#: Recall methods whose time counts as "memory read" for a turn.
READ_METHODS = ("call_brief", "profile_view", "recent_episodes", "open_journeys",
                "freshness_audit")
COMMANDS = (
    ("/status", "phiên, ngày nghiệp vụ, định danh, bộ nhớ/commerce có hay không"),
    ("/working", "bộ nhớ trong phiên — đúng thứ model được thấy"),
    ("/memory", "Profile · Episodic · Journey · QuoteHistory của khách đã chốt"),
    ("/trace", "lượt vừa rồi: tool, ghi gì, fact nào agent thực sự nói ra"),
    ("/newcall", "cuộc gọi mới: phiên mới, Working rỗng, SQLite giữ nguyên"),
    ("/brief", "call brief — đúng thứ cuộc gọi sau nhận được"),
    ("/db", "đường dẫn file SQLite và lệnh soi nó"),
    ("/close", "đóng cuộc gọi: chọn kết quả, duyệt tóm tắt, rồi thoát"),
    ("/quit", "thoát — cảnh báo nếu cuộc gọi còn mở"),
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


def status_panel(args, db: Path, state: dict, memory_on: bool, commerce_on: bool) -> Panel:
    """What this session is, without naming anything private.

    The phone number is the one thing a reader might want and must not get: it is in the CRM
    seed, the guard in ``tests/test_evidence_sanitation.py`` scans for it, and a terminal is
    the easiest place for it to end up in a screenshot.
    """
    identity = (state or {}).get("identity") or {}
    return Panel(Group(
        Text.assemble(("chế độ    ", "dim"),
                      ("full (có bộ nhớ)" if memory_on else "baseline (không bộ nhớ)",
                       "bold")),
        Text.assemble(("phiên     ", "dim"), (args.session, "bold"),
                      ("      lượt đã gửi  ", "dim"), (str(args.turns), "bold")),
        Text.assemble(("ngày NV   ", "dim"), (args.date, "bold")),
        Text.assemble(("định danh ", "dim"),
                      (identity.get("status") or "chưa có lượt nào", "bold"),
                      ("   lý do  ", "dim"), (str(identity.get("reason") or "—"), "")),
        Text.assemble(("khách     ", "dim"),
                      (identity.get("customer_ref") or "chưa chốt", "bold")),
        Text.assemble(("bộ nhớ    ", "dim"), ("có" if memory_on else "tắt", "bold"),
                      ("      commerce  ", "dim"),
                      ("có" if commerce_on else "không", "bold")),
        Text.assemble(("SQLite    ", "dim"), (db.name, "")),
    ), title="Trạng thái", border_style="cyan")


def working_panel(state: dict) -> Panel | Table:
    """The session's working memory, as the model is shown it.

    The same projection the orchestrator sends, not the state group: no scope keys, no
    evidence quotes, nothing belonging to a product the conversation moved off.
    """
    from ecommerce_callcenter_agent.agent.working import working_projection

    if not state:
        return Panel("Chưa có lượt nào trong phiên này.", title="Working",
                     border_style="grey37")
    view = working_projection(state)
    table = _table("Working — đúng thứ model được thấy", ("Mục", "cyan"), ("Giá trị", ""))
    table.add_row("sản phẩm hiện tại", str(view["current_product"] or "—"))
    table.add_row("đã xác nhận", json.dumps(view["confirmed"], ensure_ascii=False) or "{}")
    table.add_row("mới nhắc (stated)", json.dumps(view["stated"], ensure_ascii=False))
    table.add_row("đang chờ xác nhận",
                  json.dumps(view["pending_confirmation"], ensure_ascii=False))
    table.add_row("không được hỏi mở lại", ", ".join(view["must_not_ask_open"]) or "—")
    table.add_row("giỏ", json.dumps(view["cart"], ensure_ascii=False))
    table.add_row("báo giá", json.dumps(view["quote"], ensure_ascii=False))
    summary = (state.get("conversation_summary") or "").strip()
    meta = state.get("summary_meta") or {}
    table.add_row("tóm tắt đã gấp",
                  f"{len(meta.get('covers') or [])} message · {meta.get('status') or '—'}"
                  if summary else "chưa gấp")
    return table


def memory_panel(services, args, customer_ref: str | None, identity_status: str) -> Panel | Group:
    """Long-term memory for the verified subject, or a refusal.

    Fail-closed on identity: ``ambiguous`` means the resolver found more than one record and
    chose none, so there is no subject whose memory this would be. Showing a candidate's
    history here is the leak the whole identity boundary exists to prevent -- and it would be
    a leak into a terminal, which is where screenshots come from.
    """
    if services is None:
        return Panel("Chạy ở chế độ baseline: không có bộ nhớ dài hạn để xem.",
                     title="Bộ nhớ", border_style="yellow")
    if identity_status != "resolved" or not customer_ref:
        return Panel(
            f"Định danh đang [bold]{identity_status or 'chưa xác định'}[/bold] — "
            "không hiển thị bộ nhớ riêng.\n\n"
            "[dim]Ambiguous nghĩa là CRM thấy nhiều hồ sơ và chưa chốt hồ sơ nào, nên không "
            "có chủ thể nào để xem ký ức. Hiện lịch sử của một ứng viên ở đây đúng là rò rỉ "
            "mà ranh giới định danh sinh ra để chặn.[/dim]",
            title="Bộ nhớ — từ chối", border_style="yellow")

    recall = services.recall_engine(args.date)
    view = recall.profile_view(customer_ref)
    facts = _table("Profile", ("Khoá", "cyan"), ("Giá trị", ""), ("Vòng đời", ""),
                   ("Xác nhận", ""), ("Hết hạn", "dim"))
    for fact in view.facts:
        facts.add_row(fact.btc_export_key, json.dumps(fact.value, ensure_ascii=False),
                      f"{fact.status}", str(fact.confirmation_status),
                      fact.valid_until.isoformat() if fact.valid_until else "—")
    if not view.facts:
        facts.add_row("—", "chưa có fact nào", "", "", "")

    episodes = _table("Episodic", ("Phiên", "cyan"), ("Ngày", ""), ("Kênh", ""),
                      ("Kết quả", ""), ("Tóm tắt", "dim"))
    for episode in recall.recent_episodes(customer_ref):
        episodes.add_row(episode.business_session_ref, episode.call_date.isoformat(),
                         episode.channel, str(episode.outcome or "—"),
                         (episode.summary_text or "")[:60])

    journeys = _table("Journey", ("Nhu cầu", "cyan"), ("Trạng thái", ""), ("Cuộc", ""),
                      ("Việc tiếp", ""), ("Nguội?", ""))
    for journey in recall.open_journeys(customer_ref):
        journeys.add_row(journey.need_scope, str(journey.status),
                         str(len(journey.episode_ids)),
                         (journey.pending_action or "—")[:40],
                         "có" if recall.journey_is_stale(journey) else "không")

    quotes = _table("QuoteHistory — giá đã báo, KHÔNG phải giá hiện hành",
                    ("SKU", "cyan"), ("Giá đã báo", ""), ("KM", ""), ("Báo ngày", ""))
    for quote in services.store.load_quotes(customer_ref):
        quotes.add_row(quote.sku, f"{quote.price_quoted_vnd:,}".replace(",", "."),
                       quote.promo_code or "—", quote.quoted_on.isoformat())

    return Group(facts, episodes, journeys, quotes)


def trace_panel(last: dict | None, services) -> Panel | Table:
    """What the last turn actually did: tools, memory writes, and facts it surfaced.

    ``facts_used`` is computed the same way the grader computes it -- did the recalled value
    appear in what the agent said or sent -- so this answers "was memory used", not "was
    memory available". The two differ, and the difference is the largest remaining gap in the
    carryover measurement.
    """
    if not last:
        return Panel("Chưa có lượt nào.", title="Trace", border_style="grey37")
    table = _table(f"Trace — lượt {last.get('turn')}", ("Mục", "cyan"), ("Giá trị", ""))
    table.add_row("trạng thái", str(last.get("status")))
    table.add_row("định danh", f"{last.get('identity_status')} · {last.get('customer_ref')}")
    table.add_row("công cụ", ", ".join(last.get("tools") or []) or "không gọi tool nào")
    table.add_row("độ trễ", f"tổng {last.get('total_ms')} ms · đọc "
                            f"{last.get('read_ms')} ms · ghi {last.get('write_ms')} ms")
    writes = last.get("writes") or []
    table.add_row("đã ghi", json.dumps(writes, ensure_ascii=False) if writes
                  else "không ghi gì")
    used = last.get("facts_used")
    table.add_row("fact agent thực sự nói ra",
                  ", ".join(used) if used else "không mục nào"
                  if used is not None else "không đo được ở chế độ này")
    return table


def facts_surfaced(services, args, customer_ref: str | None, reply: str,
                   tool_calls: list) -> list[str] | None:
    """Which recalled facts the reply or a tool argument actually carried.

    Borrowed from the evaluation layer on purpose: a second implementation here would answer
    a slightly different question and the two numbers would disagree for no reason a reader
    could check.
    """
    if services is None or not customer_ref:
        return None
    from ecommerce_callcenter_agent.evaluation.trace import facts_used_for

    recall = services.recall_engine(args.date)
    recalled = (*recall.profile_view(customer_ref).facts,
                *recall.quoted_facts(customer_ref))
    return facts_used_for(recalled, agent_text=reply or "", tool_calls=tool_calls or [])


def _warn_if_open(services, args) -> None:
    """Say what the next call will not inherit, while there is still time to fix it.

    A call left open still counts as a prior contact, so the next call says
    ``is_returning: true`` and then has no summary, no outcome and no blocker to continue
    from. That half-recall reads exactly like memory failing, which is how a hand test comes
    to the wrong conclusion -- so the terminal names it rather than letting the tester find
    out two calls later.
    """
    if services is None:
        return
    episode = services.write_engine(args.date).episodes.current_episode(args.session)
    if episode is None or str(episode.status) != "open":
        return
    console.print(Panel(
        f"Cuộc [bold]{args.session}[/bold] vẫn đang [bold yellow]mở[/bold yellow] — "
        "bạn chưa gõ [cyan]/close[/cyan].\n\n"
        "Cuộc sau vẫn thấy [bold]is_returning: true[/bold], nhưng [bold]không có[/bold] "
        "tóm tắt, kết quả cuộc gọi, hay rào cản để tiếp nối — và thiếu đúng những thứ đó "
        "thì nó trông y như bộ nhớ không hoạt động.\n\n"
        "[dim]Fact trong Profile và quote đã lưu thì vẫn còn.[/dim]",
        title="Chưa khép cuộc gọi", border_style="yellow"))


def trace_file(db: Path) -> Path:
    """Per-turn telemetry, named after the database so each ``--db`` gets its own."""
    return db.with_suffix(".turns.jsonl")


def _write_rows(result) -> list[dict]:
    """The turn's outcomes. From ``TurnWriteResult``, not the ledger: refusals never reach it.

    An event candidate is reported once, by the ``events`` list below. Its entry in
    ``outcomes`` carries neither a receipt nor a decision -- the append is receipted
    separately -- so rendering it as a verdict produced a "refused" line with no reason for
    every tool the turn ran, beside the "committed" line for the same append. A tester
    reading ``ghi=2/3`` was told a write had failed when none had.
    """
    if result is None:
        return []
    rows = [{
        "verdict": "committed" if outcome.committed else "refused",
        "candidate": outcome.candidate_id,
        "op": None if outcome.receipt is None else str(outcome.receipt.op),
        "revision": None if outcome.receipt is None else outcome.receipt.revision,
        "reason": outcome.reason_code,
    } for outcome in result.outcomes
        if not (outcome.receipt is None and outcome.decision is None
                and outcome.admission.decision is AdmissionDecision.ACCEPT)]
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


def _quiet_langsmith(enabled: bool) -> str:
    """Keep the tracing uploader out of the conversation.

    With tracing on and the monthly quota spent, every turn tries to upload, fails, and
    writes the whole batch of ``trace=…,id=…`` pairs to stderr -- into the middle of the
    reply the tester is reading. The uploader has nothing to offer once it cannot upload, and
    this terminal exists to read the conversation, so it is off here unless asked for.

    The logger is quieted either way: with tracing on, a failure should be one line, not a
    few hundred.
    """
    import logging

    for name in ("langsmith", "langsmith.client", "langchain_core.tracers"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    if enabled:
        return os.environ.get("LANGSMITH_TRACING", "false")
    # Set after ``load_dotenv``, which does not override, so the file's value is replaced
    # rather than merely not read.
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return "false"


async def chat(args) -> int:
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    _quiet_langsmith(args.langsmith)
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
    # ``--baseline`` hands the runtime no memory at all, which is the evaluation's control
    # condition and the same switch it uses. The store is still opened so the file is there
    # to compare against afterwards; nothing in this process reads or writes it.
    services = None if args.baseline else WatchedServices(store=store)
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
                Text.assemble(("LangSmith", "dim"),
                              (" bật" if args.langsmith else " tắt", "bold"),
                              ("" if args.langsmith
                               else "  — bật lại bằng --langsmith", "dim")),
                Text.assemble(("Theo dõi", "dim"),
                              ("  python -X utf8 scripts/watch_memory.py", "cyan"),
                              (f" --db {db}", "cyan")),
                Text.assemble(("Lệnh    ", "dim"),
                              ("/help  /status  /working  /memory  /trace  /newcall  "
                               "/brief  /close  /quit", "cyan")),
            ),
            title="Chat có bộ nhớ dài hạn", border_style="cyan"))

        # Keyed by customer_ref, so the number goes through CRM first. Looking the brief up
        # by phone finds nothing, and a returning customer then reads as a new one.
        customer_ref = args.customer or await _resolve(crm, args.phone)
        if services is None:
            # Not a brief with empty fields: the baseline has no memory to read, and
            # printing an empty brief would suggest it looked and found nothing.
            console.print(Panel(
                "Chế độ baseline: runtime không có bộ nhớ dài hạn, nên **không có** call "
                "brief. Identity và commerce vẫn hoạt động như thường.",
                title="Không có bộ nhớ", border_style="yellow"))
        else:
            started = time.perf_counter()
            brief = services.recall_engine(args.date).call_brief(
                customer_ref=customer_ref or args.phone, customer_phone=args.phone,
                customer_name=args.name)
            recall_ms = (time.perf_counter() - started) * 1000
            console.print(brief_table(brief, ("is_returning", "n_previous_sessions",
                                              "must_not_ask", "stale_warnings",
                                              "suggested_opening")))
            console.print(f"[dim]dựng brief mất {recall_ms:.1f} ms[/dim]")
            # Recorded as its own kind of line: it answers "did the second run find the
            # first run's memory", a question about the session, not about any one turn.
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

        def timings() -> dict:
            """Per-layer latency, or nothing to report when memory is off."""
            return {} if services is None else services.timings

        turn_number = 0
        last_turn: dict | None = None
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
            if message == "/status":
                args.turns = turn_number
                console.print(status_panel(
                    args, db, await runtime.session_state(args.session) or {},
                    services is not None, crm is not None))
                continue
            if message == "/working":
                console.print(working_panel(
                    await runtime.session_state(args.session) or {}))
                continue
            if message == "/memory":
                state = await runtime.session_state(args.session) or {}
                identity = (state.get("identity") or {})
                console.print(memory_panel(
                    services, args, identity.get("customer_ref"),
                    identity.get("status") or ""))
                continue
            if message == "/trace":
                console.print(trace_panel(last_turn, services))
                continue
            if message == "/newcall":
                # A new session id means a new checkpoint thread, so Working starts empty and
                # identity is resolved again. The SQLite file is untouched, which is the
                # whole point: this is the cross-call test without leaving the process.
                _warn_if_open(services, args)
                args.session = f"call-{uuid4().hex[:8]}"
                args.date = next_date(args.date, args.date)
                turn_number, last_turn = 0, None
                customer_ref = await _resolve(crm, args.phone)
                console.print(Panel(
                    f"Phiên mới [bold]{args.session}[/bold], ngày nghiệp vụ "
                    f"[bold]{args.date}[/bold].\n"
                    "Working rỗng; Profile/Episodic/Journey trong SQLite giữ nguyên.\n\n"
                    "[dim]Episode của cuộc trước chỉ đóng nếu bạn đã gõ /close — nếu "
                    "chưa, nó vẫn đang mở.[/dim]",
                    title="Cuộc gọi mới", border_style="cyan"))
                if services is not None:
                    console.print(brief_table(
                        services.recall_engine(args.date).call_brief(
                            customer_ref=customer_ref or args.phone,
                            customer_phone=args.phone, customer_name=args.name),
                        ("is_returning", "n_previous_sessions", "must_not_ask",
                         "stale_warnings")))
                continue
            if message == "/quit":
                _warn_if_open(services, args)
                break
            if message == "/db":
                console.print(Panel(
                    f"{db}\n\n[dim]soi bằng tay:[/dim]\n"
                    f'sqlite3 "{db}" "SELECT btc_export_key, value_json, lifecycle_status, '
                    'confirmation_status FROM profile_fact;"',
                    title="File SQLite", border_style="grey37"))
                continue
            if message == "/brief":
                if services is None:
                    console.print("[yellow]Baseline: không có bộ nhớ nên không có "
                                  "brief.[/yellow]")
                    continue
                console.print(brief_table(services.recall_engine(args.date).call_brief(
                    customer_ref=customer_ref or args.phone, customer_phone=args.phone,
                    customer_name=args.name)))
                continue
            if message == "/close":
                state = await runtime.session_state(args.session)
                # Asked before closing: afterwards there is no episode either way, so the
                # two outcomes would be indistinguishable.
                if services is None:
                    console.print("[yellow]Baseline: không có episode nào để đóng.[/yellow]")
                    break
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
            if services is not None:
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
            last_turn = {
                "turn": turn_number, "status": response.status,
                "identity_status": identity.get("status"),
                "customer_ref": customer_ref,
                "tools": [call["name"] for call in response.tool_calls],
                "total_ms": round(total, 1),
                "read_ms": round(sum(ms for name, ms in timings().items()
                                     if name in READ_METHODS), 1),
                "write_ms": round(timings().get("write", 0.0), 1),
                "writes": [] if services is None
                          else _write_rows(services.last_result),
                "facts_used": facts_surfaced(services, args, customer_ref,
                                             response.reply or "", response.tool_calls),
            }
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
                "read_ms": round(sum(ms for name, ms in timings().items()
                                     if name in READ_METHODS), 1),
                "write_ms": round(timings().get("write", 0.0), 1),
                "writes": [] if services is None
                          else _write_rows(services.last_result),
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
    parser.add_argument("--langsmith", action="store_true",
                        help="bật LangSmith tracing. Mặc định TẮT: hết hạn mức tháng thì "
                             "uploader đổ hàng trăm dòng trace id vào giữa hội thoại")
    parser.add_argument("--baseline", action="store_true",
                        help="chạy không bộ nhớ dài hạn — điều kiện đối chứng của bài đánh "
                             "giá. Dùng chính cờ của runtime, không che output")
    parser.add_argument("--no-menu", action="store_true",
                        help="bỏ qua menu, dùng thẳng --session và --date")
    args = parser.parse_args()
    if args.phone is None:
        args.phone = _seeded_phone()
    return asyncio.run(chat(args))


if __name__ == "__main__":
    raise SystemExit(main())
