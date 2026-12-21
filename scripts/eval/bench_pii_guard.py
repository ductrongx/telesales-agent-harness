"""Measure what the PII guard adds to a chat write.

Two numbers matter and they are different questions. ``detect`` is the regex pass alone,
which is what a message costs even when it carries nothing to protect. ``guard+store``
is the whole write as the service performs it: tokenise, encrypt, and persist the
message and its mapping in one transaction, against the same work without the guard.

Run: ``.venv/Scripts/python.exe -X utf8 scripts/eval/bench_pii_guard.py``
Synthetic data only -- the numbers come out the same, and a benchmark is no place for a
real customer's details.
"""
from __future__ import annotations

import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ecommerce_callcenter_agent.chat.store import ChatStore  # noqa: E402
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, protect_for_storage  # noqa: E402

NAME = "Nguyễn Văn An"
ADDRESS = "25 Nguyễn Trãi, Quận 1"
ROUNDS = 400

#: Zero through ten protected values in one short message, which is the range a real
#: turn covers: most carry none, a few carry a name and a number, an identity check
#: carries several at once.
CASES = {
    0: "Máy lọc không khí cho phòng 25m2 thì mẫu nào phù hợp ạ",
    1: f"Anh tên {NAME}, cho anh xem máy lọc không khí",
    5: (f"Anh tên {NAME}; số điện thoại 0901234567; giao đến {ADDRESS}; "
        "CCCD: 012345678901; số tài khoản: 123456789012"),
    10: ("; ".join(f"số điện thoại 09012345{index:02d}" for index in range(5))
         + f"; anh tên {NAME}; giao đến {ADDRESS}; CCCD: 012345678901; "
           "số tài khoản: 123456789012; email: khach@example.com"),
}


def _percentiles(samples: list[float]) -> tuple[float, float]:
    ordered = sorted(samples)
    p50 = statistics.median(ordered)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    return p50 * 1000, p95 * 1000


def _time(call, rounds: int = ROUNDS) -> tuple[float, float]:
    samples = []
    for index in range(rounds):
        start = time.perf_counter()
        call(index)
        samples.append(time.perf_counter() - start)
    return _percentiles(samples)


def detect_only() -> None:
    print("detect only (regex + RAM vault, no I/O)")
    for count, text in CASES.items():
        vault = PIIVault()
        p50, p95 = _time(lambda _: protect_for_storage(vault, text))
        print(f"  {count:2d} PII  p50 {p50:6.3f} ms   p95 {p95:6.3f} ms")


def guard_and_store(sessions: int) -> None:
    print(f"guard + store, {sessions} conversation(s) interleaved")
    with tempfile.TemporaryDirectory() as temp:
        store = ChatStore(Path(temp) / "bench.sqlite3")
        store.migrate()
        ids = []
        for _ in range(sessions):
            ids.append(store.create_conversation(
                channel="web_chat", call_date="2026-10-20", identifiers={})["id"])
        for count, text in CASES.items():
            def write(index: int, text=text) -> None:
                conversation = ids[index % len(ids)]
                with store.transaction():
                    safe, _ = store.protect(conversation, text)
                    store.begin_message(conversation, client_message_id=f"{count}-{index}",
                                        content=safe, sender_type="customer",
                                        sender_id=conversation)

            def plain(index: int, text=text) -> None:
                conversation = ids[index % len(ids)]
                store.begin_message(conversation, client_message_id=f"plain-{count}-{index}",
                                    content=text, sender_type="customer",
                                    sender_id=conversation)

            guarded = _time(write)
            baseline = _time(plain)
            print(f"  {count:2d} PII  guarded p50 {guarded[0]:6.3f} p95 {guarded[1]:6.3f} ms"
                  f"   | unguarded p50 {baseline[0]:6.3f} p95 {baseline[1]:6.3f} ms"
                  f"   | overhead p95 {guarded[1] - baseline[1]:+6.3f} ms")
        store.close()


if __name__ == "__main__":
    detect_only()
    for count in (1, 2, 8):
        guard_and_store(count)
