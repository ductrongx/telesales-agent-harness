"""Demo: a customer says something in one call and the agent remembers it in the next.

    python scripts/demo_memory.py

Prints both calls, the store contents between them, and the call brief the second call was
built from. Needs no credentials: the model is scripted, because the demo is about whether the
*system* carries a value across a restart, and a sampled model would make the two calls two
different conversations.

The second call runs on a **new** ``AgentRuntime``. The graph's checkpointer is in memory, so
that runtime starts with no conversation state at all — anything it knows came out of the
SQLite file and nowhere else. That is the whole claim, and the printout is the evidence.

What this demo is not: it is not the BTC benchmark. Running the scenarios with a live model is
``run_eval.py`` and needs credentials.
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# A Windows console defaults to cp1252, which cannot encode Vietnamese; without this the
# demo dies on its first heading instead of running.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from litellm import ModelResponse  # noqa: E402

from ecommerce_callcenter_agent.agent.contracts import AgentRequest  # noqa: E402
from ecommerce_callcenter_agent.agent.memory import MemoryServices  # noqa: E402
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime  # noqa: E402
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome  # noqa: E402
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore  # noqa: E402

CUSTOMER = "C001"
PHONE = "0901234567"
DAY_ONE = "2026-10-15"
DAY_TWO = "2026-10-18"

AREA = {"name": "room_area_m2", "value": 22, "source_text": "phòng em 22 mét vuông"}


class ScriptedModel:
    """Reports the room area when it hears it, then answers from whatever it was given."""

    def __init__(self, *replies, entity=None):
        self.replies = list(replies)
        self.entity = entity

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            found = []
            if self.entity and self.entity["source_text"] in payload["text"]:
                found = [dict(self.entity, source_turn_id=payload["turn_id"])]
            return ModelResponse(choices=[{"message": {"role": "assistant",
                "content": json.dumps({"intent": "tu_van", "entities": found,
                                        "uncertainties": []})}}])
        reply = self.replies.pop(0) if self.replies else "Dạ em đã ghi nhận ạ."
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": reply}}])


class SeedCRM:
    """Resolves this one phone number, so the demo needs no MCP subprocess."""

    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        return SimpleNamespace(ok=True, data={
            "found": True, "customer_id": CUSTOMER,
            "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
            "sessions": []})


def heading(text: str) -> None:
    print(f"\n{'=' * 72}\n{text}\n{'=' * 72}")


def turn(label: str, text: str) -> None:
    print(f"  {label:9} {text}")


async def call_one(db: Path) -> None:
    heading("CUỘC 1 — 2026-10-15 — khách nói phòng 22m2")
    store = SqliteMemoryStore(db)
    store.migrate()
    services = MemoryServices(store=store)
    runtime = AgentRuntime(
        ScriptedModel("Dạ phòng 22m2 thì em gợi ý bản 1HP ạ.", entity=AREA),
        crm_client=SeedCRM(), memory=services, turn_timeout=30)

    message = "phòng em 22 mét vuông, tư vấn giúp em"
    turn("Khách:", message)
    response = await runtime.run(AgentRequest(
        session_id="cuoc-1", turn_id="t1", message=message, channel="hotline",
        call_date=DAY_ONE, identifiers={"phone": PHONE}))
    turn("Agent:", response.reply or f"[{response.status}]")

    runtime.close_session(
        await runtime.session_state("cuoc-1"),
        summary_text="Khách hỏi điều hòa cho phòng ngủ 22m2, đã tư vấn bản 1HP, hẹn gọi lại.",
        outcome=EpisodeOutcome.HEN_GOI_LAI)

    heading("ĐÃ LƯU GÌ")
    for fact in services.recall_engine(DAY_ONE).profile_view(CUSTOMER).facts:
        print(f"  {fact.btc_export_key:18} = {fact.value!r:8} "
              f"({fact.status}, {fact.confirmation_status}, "
              f"hết hiệu lực {fact.valid_until})")
    episode = store.load_episode_by_session("cuoc-1")
    print(f"  episode           : {episode.business_session_ref} "
          f"[{episode.status}/{episode.summary_state}] outcome={episode.outcome}")

    # Everything this process held goes away with it.
    store.close()
    print("\n  → tiến trình kết thúc, chỉ còn lại file SQLite")


async def call_two(db: Path) -> None:
    heading("CUỘC 2 — 2026-10-18 — RUNTIME MỚI, KHÔNG CÒN STATE HỘI THOẠI")
    store = SqliteMemoryStore(db)
    store.migrate()
    services = MemoryServices(store=store)
    runtime = AgentRuntime(
        ScriptedModel("Dạ vẫn phòng 22 mét vuông của chị đúng không ạ? Em gợi ý bản 1HP."),
        crm_client=SeedCRM(), memory=services, turn_timeout=30)

    print(f"  checkpoint cuộc 1 trong runtime mới: "
          f"{await runtime.session_state('cuoc-1') or '{} (rỗng)'}")

    brief = services.recall_engine(DAY_TWO).call_brief(
        customer_ref=CUSTOMER, customer_phone=PHONE, customer_name="Khách A")
    heading("CALL BRIEF dựng cho cuộc 2")
    for field in ("is_returning", "n_previous_sessions", "must_not_ask",
                  "stale_warnings"):
        print(f"  {field:21} = {brief[field]!r}")
    # Labelled, because a bare 0 reads as "not measured". It is measured, and building a
    # brief from one fact genuinely takes under a millisecond; the budget the design sets is
    # for the whole path from recognising the phone number, which a demo does not exercise.
    print(f"  {'latency_ms':21} = {brief['latency_ms']!r}  "
          f"(chỉ phần dựng brief, chưa gồm nhận diện)")
    print(f"  {'last_session':21} = {brief['last_session']}")
    print(f"  {'suggested_opening':21} = {brief['suggested_opening']}")

    heading("HỘI THOẠI")
    message = "chị gọi lại về cái hôm trước"
    turn("Khách:", message)
    response = await runtime.run(AgentRequest(
        session_id="cuoc-2", turn_id="t1", message=message, channel="hotline",
        call_date=DAY_TWO, identifiers={"phone": PHONE}))
    turn("Agent:", response.reply or f"[{response.status}]")

    state = await runtime.session_state("cuoc-2")
    profile = state["retrieval_context"]["profile"]
    heading("AGENT ĐÃ NHẬN ĐƯỢC GÌ TỪ MEMORY")
    print(f"  customer_ref  = {profile['customer_ref']}")
    print(f"  must_not_ask  = {profile['must_not_ask']}")
    for key, item in profile["data"].items():
        print(f"  {key:18} = {item['value']!r} ({item['status']})")
    store.close()


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "memory.sqlite3"
        await call_one(db)
        await call_two(db)
        heading("KẾT LUẬN")
        print("  Cuộc 2 chạy trên một AgentRuntime khác, checkpoint rỗng.")
        print("  Mọi thứ nó biết về khách đến từ file SQLite, không từ đâu khác.")
        print("  Chạy lại bộ nghiệm thu: "
              "python -m unittest tests.memory.e2e.test_acceptance")


if __name__ == "__main__":
    asyncio.run(main())
