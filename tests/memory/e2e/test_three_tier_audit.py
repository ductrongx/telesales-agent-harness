"""Three tiers in one business scenario, through the real runtime.

Call A: the customer chooses a product, confirms a colour, is quoted a price and asks to be
called back. Call B, four days later: a fresh session, and the agent has to know what was
confirmed without asking again, while still asking commerce what the price is today.

Everything else in this directory tests one tier. This test is here to catch the mistakes
that only appear where they meet: a confirmation that never becomes a durable fact, a lookup
that never becomes an episode event, a price carried across a call as though it were still
valid, a brief that recalls the right facts into the wrong session.
"""
import json
import unittest
from types import SimpleNamespace

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.settled import settled
from ecommerce_callcenter_agent.agent.working import quote_status, working_projection
from ecommerce_callcenter_agent.memory.models import CloseMode, EpisodeOutcome
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C001"
PHONE = "0901234567"
SKU = "SKU-AP-X"
PRICE = 4890000
CALL_A = "2026-10-20"
CALL_B = "2026-10-24"


class Commerce:
    """Resolves one phone number and publishes the pricing tool only."""

    def __init__(self):
        self.priced = []
        self.calls = []

    async def list_tools(self):
        return [SimpleNamespace(
            mcp_name="pricing_get_quote", business_name="pricing.get_quote",
            description="Giá một đơn vị theo ngày nghiệp vụ.",
            input_schema={"type": "object", "additionalProperties": False, "properties": {
                "sku": {"type": "string"}, "on": {"type": "string"}},
                "required": ["sku", "on"]})]

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, dict(arguments)))
        if "pricing" not in name:
            # The identity path calls CRM through this same client, and under more than one
            # name; anything that is not pricing is a lookup, not a quote.
            return SimpleNamespace(ok=True, error=None, data={
                "found": True, "customer_id": CUSTOMER,
                "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
                "sessions": []}, as_tool_call=lambda: {
                    "name": "crm.get_customer", "args": dict(arguments)})
        self.priced.append(dict(arguments))
        data = {"sku": arguments["sku"], "list_price_vnd": PRICE,
                "final_price_vnd": PRICE, "applied_promos": [], "expired_promos": [],
                "ineligible_promos": [], "not_applied_exclusive": []}
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": "pricing.get_quote", "args": dict(arguments), "result": data})


class Script:
    """A model driven by a per-turn script of entities and one reply or tool call."""

    def __init__(self, turns):
        self.turns = turns
        self.index = -1
        self.prompts = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            self.index += 1
            step = self.turns[min(self.index, len(self.turns) - 1)]
            entities = [dict(item, source_turn_id=payload["turn_id"])
                        for item in step.get("entities", ())]
            return _reply(json.dumps({"intent": "tu_van", "entities": entities,
                                      "uncertainties": []}, ensure_ascii=False))
        self.prompts.append(messages)
        step = self.turns[min(self.index, len(self.turns) - 1)]
        pending = step.get("calls")
        if pending and not step.get("called"):
            step["called"] = True
            return ModelResponse(choices=[{"message": {
                "role": "assistant", "tool_calls": [{
                    "id": "provider-1", "type": "function",
                    "function": {"name": pending[0],
                                 "arguments": json.dumps(pending[1])}}]}}])
        return _reply(step["reply"])


def _reply(content):
    return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


def ask(message, *, session, turn, call_date, phone=PHONE):
    return AgentRequest(session_id=session, turn_id=turn, message=message,
                        channel="hotline", call_date=call_date,
                        identifiers={"phone": phone} if phone else {})


class ThreeTierAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)
        self.commerce = Commerce()

    def runtime(self, script):
        return settled(AgentRuntime(script, crm_client=self.commerce, memory=self.services,
                                    turn_timeout=60))

    async def _call_a(self):
        """Choose the product, confirm the colour, take a quote, ask for a callback."""
        script = Script([
            {"entities": [{"name": "sku", "value": SKU, "source_text": f"lấy {SKU}",
                           "polarity": "assert"}],
             "reply": "Dạ em ghi nhận máy đó ạ."},
            {"entities": [{"name": "color", "value": "trắng",
                           "source_text": "bản màu trắng", "polarity": "assert"}],
             "reply": "Dạ chị chọn bản màu trắng đúng không ạ?"},
            {"reply": "Dạ vâng, em chốt bản trắng ạ.", "calls": None},
            {"calls": ("pricing_get_quote", {"sku": SKU, "on": CALL_A}),
             "reply": f"Dạ giá bản trắng là {PRICE} đồng ạ."},
            {"reply": "Dạ chị cứ trao đổi thêm, em gọi lại sau ạ."},
        ])
        runtime = self.runtime(script)
        messages = [f"Chị lấy {SKU} nhé.", "Cho chị xem bản màu trắng.", "Đúng rồi em.",
                    "Giá bao nhiêu em?", "Để chị hỏi chồng rồi gọi lại."]
        for index, text in enumerate(messages):
            response = await runtime.run(ask(text, session="call-a", turn=f"a{index}",
                                             call_date=CALL_A))
            self.assertEqual(response.status, "completed", response.error)
        return runtime, script

    # ------------------------------------------------------------------ call A

    async def test_call_a_confirms_a_colour_and_prices_the_chosen_product(self):
        runtime, _ = await self._call_a()
        state = await runtime.session_state("call-a")
        working = working_projection(state)
        self.assertEqual(working["current_product"], SKU)
        # The canonical code, not the spoken word. "color" is a closed vocabulary --
        # COLORS is {den, trang, xam, navy, be}, the official scenarios score
        # "color": "den", and the catalog names variants SKU-SN-CAS-39-TRANG. A value
        # stored with its diacritics would match none of those.
        self.assertEqual(working["confirmed"]["color"], "trang")
        self.assertEqual(working["cart"], [{"sku": SKU, "qty": 1}])
        self.assertEqual(quote_status(state), ("valid", None))
        self.assertEqual(working["quote"]["prices"], {SKU: PRICE})

    async def test_a_confirmed_slot_becomes_a_confirmed_profile_fact(self):
        """The join between working memory and the profile. A merely stated value reaches
        the store as ``stated``; this one was agreed to, and the store has to say so.
        """
        await self._call_a()
        facts = {f.btc_export_key: f for f in
                 self.services.recall_engine(CALL_A).profile_view(CUSTOMER).facts}
        self.assertEqual(facts["color"].value, "trang")
        self.assertEqual(str(facts["color"].confirmation_status), "confirmed")

    async def test_the_lookup_becomes_an_episode_event_without_its_price(self):
        """Episodic keeps the context of the lookup. The figure stays in commerce, or a
        later brief would answer from memory what it must ask pricing again.
        """
        await self._call_a()
        rows = self.store._conn.execute(
            "SELECT kind, payload_json FROM episode_event").fetchall()
        payloads = [json.loads(payload) for _, payload in rows]
        pricing = [p for p in payloads if p.get("tool") == "pricing.get_quote"]
        self.assertTrue(pricing, f"no pricing event among {payloads}")
        self.assertEqual(pricing[0]["checked_on"], CALL_A)
        self.assertNotIn(str(PRICE), json.dumps(pricing, ensure_ascii=False))

    # ------------------------------------------------------------------ call B

    async def _close_a(self, runtime):
        runtime.close_session(await runtime.session_state("call-a"),
                              outcome=EpisodeOutcome.HEN_GOI_LAI,
                              summary_text="Tư vấn máy lọc, khách chốt bản trắng, chờ hỏi chồng.",
                              close_mode=CloseMode.EXPLICIT)

    async def test_call_b_recalls_the_confirmation_and_must_not_ask_it_again(self):
        runtime_a, _ = await self._call_a()
        await self._close_a(runtime_a)

        script = Script([{"reply": "Dạ em chào chị, hôm trước bên em có tư vấn bản trắng ạ."}])
        runtime_b = self.runtime(script)
        response = await runtime_b.run(ask("Alo, chị gọi lại về máy hôm trước.",
                                           session="call-b", turn="b0", call_date=CALL_B))
        self.assertEqual(response.status, "completed", response.error)

        profile = (await runtime_b.session_state("call-b"))["retrieval_context"]["profile"]
        self.assertEqual(profile["customer_ref"], CUSTOMER)
        self.assertEqual(profile["data"]["color"]["value"], "trang")
        self.assertEqual(profile["data"]["color"]["confirmation"], "confirmed")
        self.assertIn("color", profile["must_not_ask"])

    async def test_call_b_is_told_what_happened_in_call_a(self):
        runtime_a, _ = await self._call_a()
        await self._close_a(runtime_a)

        script = Script([{"reply": "Dạ em chào chị ạ."}])
        runtime_b = self.runtime(script)
        await runtime_b.run(ask("Alo chị gọi lại.", session="call-b", turn="b0",
                                call_date=CALL_B))
        episodic = (await runtime_b.session_state("call-b"))["retrieval_context"]["episodic"]
        self.assertEqual([item["session_id"] for item in episodic["items"]], ["call-a"])
        self.assertEqual(episodic["items"][0]["outcome"], "hen_goi_lai")
        self.assertIn("bản trắng", episodic["items"][0]["summary"])

    async def test_call_b_starts_with_no_cart_and_no_current_price(self):
        """The boundary that keeps a quote honest across calls.

        The old figure is not withheld -- BTC grades ``price_quoted_vnd`` as something to
        carry over, and "mỗi người nói một kiểu" is the failure the brief opens with. It is
        carried as *history*, dated, and never as today's offer: a promotion may have ended
        in between. So the figure may appear under ``commerce.quotes_history``, and must not
        appear as a price the agent is cleared to state.
        """
        runtime_a, _ = await self._call_a()
        await self._close_a(runtime_a)

        script = Script([{"reply": "Dạ em kiểm tra lại giá hôm nay cho chị ạ."}])
        runtime_b = self.runtime(script)
        await runtime_b.run(ask("Giá vẫn như hôm trước đúng không em?", session="call-b",
                                turn="b0", call_date=CALL_B))
        state = await runtime_b.session_state("call-b")
        working = working_projection(state)
        self.assertEqual(working["cart"], [])
        # The host may re-quote the product a returning caller was advised (Resume Plan).
        # Then the stated price is today's tool result, never the stored one.
        self.assertIn(working["quote"]["status"], {"none", "valid"})
        if working["quote"]["status"] == "valid":
            self.assertEqual(working["quote"]["quoted_on"], CALL_B)
            self.assertTrue(any(m.type == "tool" and m.name == "pricing_get_quote"
                                for m in state["messages"]))
        else:
            self.assertNotIn(str(PRICE), json.dumps(working, ensure_ascii=False))

        # The figure is in the prompt exactly once, dated, and marked as not current.
        history = state["retrieval_context"]["commerce"]["quotes_history"]
        self.assertEqual([(q["price_quoted_vnd"], q["quoted_on"], q["is_current_price"])
                          for q in history], [(PRICE, CALL_A, False)])
        app_data = json.loads([m["content"] for m in script.prompts[-1]
                               if m["role"] == "system"
                               and "Dữ liệu do ứng dụng cung cấp" in m["content"]
                               ][-1].split("\n", 1)[1])
        # The prompt's working view does not restate the quote; no price from call A is
        # presented as today's anywhere in the data block.
        self.assertNotIn("quote", app_data["working"])
        # Customer memory reaches the prompt through the brief now, not as a raw group.
        self.assertFalse(
            app_data["call_brief"]["products_advised"][0]["is_current_price"])
        self.assertNotIn("commerce", app_data["retrieval_context"])

    async def test_call_b_still_asks_commerce_for_todays_price(self):
        runtime_a, _ = await self._call_a()
        await self._close_a(runtime_a)
        self.commerce.priced.clear()

        script = Script([
            {"calls": ("pricing_get_quote", {"sku": SKU, "on": CALL_B}),
             "reply": "Dạ giá hôm nay em xác nhận lại rồi ạ."}])
        runtime_b = self.runtime(script)
        response = await runtime_b.run(ask("Chị chốt bản trắng, lên đơn giúp chị.",
                                           session="call-b", turn="b0", call_date=CALL_B))
        self.assertEqual(response.status, "completed", response.error)
        # The business date is the host's, not the one the model typed.
        state = await runtime_b.session_state("call-b")
        self.assertEqual(state["quote_snapshot"]["quoted_on"], CALL_B)

    async def test_the_two_calls_are_two_episodes_of_one_customer(self):
        runtime_a, _ = await self._call_a()
        await self._close_a(runtime_a)

        # The quote is a verbatim slice of the message, capital letter included: perception
        # refuses an entity whose evidence is not found in the text it came from.
        script = Script([{"entities": [{"name": "room_area_m2", "value": 25,
                                        "source_text": "Phòng 25 mét vuông", "polarity": "assert"}],
                          "reply": "Dạ em ghi nhận ạ."}])
        runtime_b = self.runtime(script)
        response = await runtime_b.run(ask("Phòng 25 mét vuông em nhé.", session="call-b",
                                           turn="b0", call_date=CALL_B))
        self.assertEqual(response.status, "completed", response.error)
        rows = [tuple(row) for row in self.store._conn.execute(
            "SELECT business_session_ref, customer_ref FROM episode ORDER BY opened_at")]
        self.assertEqual(rows, [("call-a", CUSTOMER), ("call-b", CUSTOMER)])


if __name__ == "__main__":
    unittest.main()
