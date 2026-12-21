"""Thread-safe generation progress for the dataset CLI."""
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.progress_bar import ProgressBar
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


@dataclass
class _Worker:
    customer_id: str
    session_id: str = ""
    stage: str = "queued"
    started: float = 0.0


class GenerationProgress(AbstractContextManager):
    """Render actual generated/saved counts and current customer work."""

    def __init__(self, total: int, workers: int, customer_ids: list[str]):
        self.total = max(0, int(total))
        self.workers = max(1, int(workers))
        self.customer_ids = list(customer_ids)
        self._lock = threading.RLock()
        self._generated: set[str] = set()
        self._saved: set[str] = set()
        self._finished: dict[str, str] = {}
        self._active: dict[str, _Worker] = {}
        self._events: deque[str] = deque(maxlen=5)
        self._stopping = False
        self._tty = bool(sys.stderr.isatty())
        self._console = Console(file=sys.stderr, force_terminal=self._tty, no_color=not self._tty)
        self._live: Live | None = None
        self._started = time.monotonic()

    @property
    def generated_count(self) -> int:
        with self._lock:
            return len(self._generated)

    @property
    def saved_count(self) -> int:
        with self._lock:
            return len(self._saved)

    @property
    def customer_counts(self) -> dict[str, int]:
        with self._lock:
            counts = {"saved": 0, "failed": 0, "stopped": 0}
            for status in self._finished.values():
                for name in status.split(" / "):
                    counts[name] += 1
            return counts

    def __enter__(self) -> "GenerationProgress":
        if self._tty:
            self._live = Live(get_renderable=self._render, console=self._console, refresh_per_second=4,
                              transient=False, vertical_overflow="ellipsis")
            self._live.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        live, self._live = self._live, None
        if live is not None:
            live.stop()
        with self._lock:
            generated, saved = len(self._generated), len(self._saved)
            counts = self.customer_counts
        if not self._tty:
            self._console.print(
                f"Progress: {generated}/{self.total} generated; {saved}/{self.total} saved; "
                f"{counts['failed']} failed; {counts['stopped']} stopped."
            )
        return False

    def report(self, cid: str, sid: str, stage: str, turns: int | None = None,
               score: int | None = None) -> None:
        now = time.monotonic()
        with self._lock:
            worker = self._active.get(cid)
            if worker is None:
                worker = _Worker(cid, started=now)
                self._active[cid] = worker
            if worker.stage != stage or worker.session_id != sid:
                worker.stage, worker.session_id, worker.started = stage, sid, now
            if stage == "done":
                self._generated.add(sid)
                self._events.append(self._event_text("Generated", cid, sid, turns, score) + " (awaiting save)")
                worker.started = now
            event = self._event_text(stage, cid, sid, turns, score)
        if not self._tty:
            self._console.print(Text(event))

    def finish_customer(self, cid: str, session_ids: list[str], status: str,
                        error: str | None = None) -> None:
        valid_status = status if status in {"saved", "failed", "stopped", "saved / failed"} else "failed"
        with self._lock:
            if "saved" in valid_status.split(" / "):
                self._saved.update(session_ids)
            self._finished[cid] = valid_status
            self._active.pop(cid, None)
            detail = f"{valid_status}: {cid}"
            if session_ids:
                detail += f" ({len(session_ids)} sessions)"
            if error:
                detail += f" — {error}"
            self._events.append(detail)
        if error or not self._tty:
            self._console.print(Text(detail, style="red" if error else ""))

    def stopping(self) -> None:
        with self._lock:
            self._stopping = True
            self._events.append("Stopping: waiting for active customers and saves to finish")
        if not self._tty:
            self._console.print("Stopping: waiting for active customers and saves to finish")

    @staticmethod
    def _event_text(stage: str, cid: str, sid: str, turns: int | None,
                    score: int | None) -> str:
        text = f"{stage}: {cid}"
        if sid:
            text += f" / {sid}"
        if turns is not None:
            text += f" · {turns} turns"
        if score is not None:
            text += f" · judge {score}"
        return text

    def _render(self) -> Panel:
        with self._lock:
            generated, saved = len(self._generated), len(self._saved)
            finished = dict(self._finished)
            active = [_Worker(w.customer_id, w.session_id, w.stage, w.started)
                      for w in self._active.values()]
            events = list(self._events)
            stopping = self._stopping
            counts = self.customer_counts
        queued = max(0, len(self.customer_ids) - len(finished) - len(active))
        header = Text(
            f"Customers  queued {queued}  active {len(active)}/{self.workers}  completed {counts['saved']}  "
            f"failed {counts['failed']}  stopped {counts['stopped']}  "
            f"elapsed {int(time.monotonic() - self._started)}s"
            + ("   STOPPING — waiting for active work and saves" if stopping else ""),
            style="bold yellow" if stopping else "bold",
        )
        bars = Table.grid(expand=True, padding=(0, 1))
        bars.add_column(width=10, no_wrap=True)
        bars.add_column(ratio=1)
        bars.add_column(width=19, justify="right")
        for name, count, color in (("Generated", generated, "cyan"), ("Saved", saved, "green")):
            width = max(8, self._console.width - 44)
            bar = ProgressBar(total=self.total, completed=count, width=width, pulse=False,
                              style="grey23", complete_style=color)
            percent = 100 * count / self.total if self.total else 0
            bars.add_row(name, bar, f"{count}/{self.total} {percent:.0f}%")
        table = Table(expand=True, show_header=True, header_style="bold")
        table.add_column("Worker / customer", ratio=2, no_wrap=True)
        table.add_column("Session", ratio=2, no_wrap=True)
        table.add_column("Stage", ratio=2, no_wrap=True)
        table.add_column("Age", width=7, justify="right")
        now = time.monotonic()
        for slot, worker in enumerate(active, 1):
            age = max(0, int(now - worker.started))
            table.add_row(f"{slot}: {worker.customer_id}", worker.session_id or "—", worker.stage,
                          f"{age // 60}:{age % 60:02d}")
        if not active:
            table.add_row("No active workers", "—", "—", "—")
        recent = Text("\n".join(events) if events else "No completed events yet", style="dim")
        return Panel(Group(header, bars, table, Text("Recent events", style="bold"), recent),
                     title="Dataset generation", border_style="blue")
