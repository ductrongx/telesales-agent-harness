"""Facts said before a chat customer is identified are kept once they are.

Two equal quotes told in two turns before the phone number arrives used to collide on one
quote id when replayed together, and the collision rolled back the whole write: nothing
from before the identification survived. Real runtime, real commerce MCP, scripted model.
"""
import asyncio
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[1]
CRM = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
DATE = "2026-10-16"


class Script:
    def __init__(self):
        self.turn = 0
        self.called = set()

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            text = payload.get("text") or payload.get("message") or ""
            entities = []
            if "[[PHONE_" in json.dumps(payload, ensure_ascii=False):
                import re
                tok = re.findall(r"\[\[PHONE_\d+\]\]", json.dumps(payload, ensure_ascii=False))[-1]
                entities = [{"name": "phone_ref", "value": tok, "source_text": tok,
                             "source_turn_id": payload["turn_id"]}]
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps(
                {"intent": "tu_van", "entities": entities, "uncertainties": []})}}])
        turn = kwargs.get("_turn")
        last_user = [m for m in messages if m["role"] == "user"]
        key = len(last_user)
        if key in (1, 2) and f"q{key}" not in self.called:
            self.called.add(f"q{key}")
            return ModelResponse(choices=[{"message": {"role": "assistant", "tool_calls": [{
                "id": f"p{key}", "type": "function", "function": {
                    "name": "pricing_get_quote", "arguments": json.dumps({"sku": "SKU-SN-RUN1"})}}]}}])
        replies = {1: "Dạ RunLite 1 hôm nay giá 1.161.000đ ạ.",
                   2: "Dạ đang giảm 10% còn 1.161.000đ ạ.",
                   3: "Dạ em ghi nhận số của anh ạ."}
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": replies.get(key, "Dạ.")}}])



class DeferredReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_quotes_told_before_identification_survive_it(self):
        phone = next(c for c in CRM if c["customer_id"] == "C018")["phone"]
        tmp = Path(tempfile.mkdtemp())
        store = SqliteMemoryStore(tmp / "m.sqlite3")
        store.migrate()
        self.addCleanup(store.close)
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as commerce:
            runtime = AgentRuntime(Script(), crm_client=commerce,
                                   memory=MemoryServices(store=store), turn_timeout=60)
            turns = ["giay RunLite 1 gia sao", "dang co giam gi ko", f"sdt {phone} nha"]
            for index, text in enumerate(turns, 1):
                response = await runtime.run(AgentRequest(
                    session_id="s1", turn_id=f"t{index}", message=text,
                    channel="chat_fanpage", call_date=DATE,
                    identifiers={"fb_id": "fb.unknown.test"} if index == 1 else {}))
                self.assertEqual(response.status, "completed", response.error)
            state = await runtime.session_state("s1")
            self.assertEqual(state.get("deferred_candidates") or [], [])
        db = sqlite3.connect(tmp / "m.sqlite3")
        self.addCleanup(db.close)
        facts = dict(db.execute("select canonical_key, value_json from profile_fact"))
        self.assertEqual(json.loads(facts["need.product_interest"]), "SKU-SN-RUN1")
        quotes = list(db.execute("select sku, price_quoted_vnd from quote_history"))
        self.assertEqual(len(quotes), 2)


if __name__ == "__main__":
    unittest.main()
