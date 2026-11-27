"""Staff on a voice call: takeover (one staff only), typed replies through the copilot, the bot staying silent."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.copilot import Copilot, catalog_products, mcp_quote_source
from ecommerce_callcenter_agent.voice.service import VoiceError, VoiceService

QUOTE = {"sku": "SKU-AP-X", "final_price_vnd": 4890000, "list_price_vnd": 5290000}


class Runtime:
    def __init__(self):
        self.requests = []

    async def session_state(self, _session_id):
        return None

    async def set_owner(self, _session_id, _owner):
        return None

    async def _play(self, request, text):
        self.requests.append(request)
        yield {"type": "sentence", "text": text}
        yield {"type": "final", "response": SimpleNamespace(status="completed", reply=text, error=None)}

    def open_call_stream(self, request):
        return self._play(request, "Dạ em chào chị ạ.")

    def run_stream(self, request):
        return self._play(request, "Dạ em chuyển máy cho nhân viên nhé.")


async def quote(sku, _date):
    return dict(QUOTE) if sku == "SKU-AP-X" else None


class StaffTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = Runtime()
        self.chat = ChatService(self.store, self.runtime)
        self.voice = VoiceService(self.chat, load_voice_config(), audio_ready=False, copilot=Copilot(quote))
        self.call = await self.voice.start_call(call_date="2026-10-20", phone="0901234567")
        await self.voice.idle(self.call.call_id)

    async def asyncTearDown(self):
        await self.voice.aclose()
        self.store.close()
        self.temp.cleanup()

    async def hand_over(self):
        handoff = self.store.start_handoff(self.call.conversation_id, turn_id="t-h", call_id="state",
                                           brief={"summary": "khách đòi gặp người"}, provider="agent-state")
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
        await self.voice.utterance(self.call.call_id, "cho chị gặp nhân viên")
        await self.voice.idle(self.call.call_id)

    def types(self):
        return [e["type"] for e in self.call.bus.history()]

    async def test_takeover_needs_a_handoff_first(self):
        with self.assertRaises(VoiceError) as caught:
            await self.voice.takeover(self.call.call_id, "staff-1")
        self.assertEqual(caught.exception.code, "not_waiting")

    async def test_the_first_staff_takes_the_call_and_a_second_is_refused(self):
        await self.hand_over()
        self.assertEqual(self.call.state, "handoff_pending")
        await self.voice.takeover(self.call.call_id, "staff-1")
        self.assertEqual((self.call.state, self.call.staff_id), ("staff_active", "staff-1"))
        await self.voice.takeover(self.call.call_id, "staff-1")             # the same staff again: no harm
        with self.assertRaises(VoiceError) as caught:
            await self.voice.takeover(self.call.call_id, "staff-2")
        self.assertEqual(caught.exception.code, "already_assigned")
        self.assertEqual(self.store.get_conversation(self.call.conversation_id)["owner_type"], "staff")

    async def test_the_bot_is_silent_while_staff_hold_the_call(self):
        await self.hand_over()
        await self.voice.takeover(self.call.call_id, "staff-1")
        agent_runs = len(self.runtime.requests)
        sentences = self.types().count("agent.sentence")
        await self.voice.utterance(self.call.call_id, "alo anh ơi")
        await self.voice.idle(self.call.call_id)
        self.assertEqual(len(self.runtime.requests), agent_runs, "the agent was run for a staff-held call")
        self.assertEqual(self.types().count("agent.sentence"), sentences)
        heard = [e["text"] for e in self.call.bus.history() if e["type"] == "transcript.final"]
        self.assertIn("alo anh ơi", heard)                                   # staff still see the customer
        self.assertEqual(self.call.state, "staff_active")

    async def test_a_wrong_price_is_held_with_the_right_one_and_can_be_sent_anyway(self):
        await self.hand_over()
        await self.voice.takeover(self.call.call_id, "staff-1")
        said = "Dạ máy lọc không khí AirPure X bên em đang giá 3.500.000đ ạ."
        result = await self.voice.staff_say(self.call.call_id, "staff-1", said)
        self.assertFalse(result["sent"])
        self.assertEqual(len(result["alerts"]), 1)
        self.assertIn("4.890.000", result["alerts"][0]["expected"])
        alerts = [e for e in self.call.bus.history() if e["type"] == "guard.alert"]
        self.assertEqual((alerts[0]["speaker"], alerts[0]["sku"]), ("staff", "SKU-AP-X"))
        self.assertFalse(any(e["type"] == "transcript.final" and e.get("speaker") == "staff"
                             for e in self.call.bus.history()), "held text must not reach the customer")
        forced = await self.voice.staff_say(self.call.call_id, "staff-1", said, force=True)
        self.assertTrue(forced["sent"])
        await self.voice.idle(self.call.call_id)
        spoken = [e for e in self.call.bus.history() if e["type"] == "transcript.final" and e["speaker"] == "staff"]
        self.assertEqual([e["text"] for e in spoken], [said])
        self.assertEqual(len([e for e in self.call.bus.history() if e["type"] == "guard.alert"]), 1,
                         "sending anyway does not raise the same alert twice")

    async def test_a_right_price_or_an_unrelated_number_raises_nothing(self):
        await self.hand_over()
        await self.voice.takeover(self.call.call_id, "staff-1")
        for text in ("Dạ máy lọc không khí AirPure X bên em đang giá 4.890.000đ ạ.",
                     "Dạ phí giao hàng là 30.000đ ạ.", "Dạ em kiểm tra giúp chị nhé."):
            result = await self.voice.staff_say(self.call.call_id, "staff-1", text)
            self.assertEqual(result, {"sent": True, "alerts": []}, text)
        await self.voice.idle(self.call.call_id)
        self.assertNotIn("guard.alert", self.types())

    async def test_only_the_staff_holding_the_call_may_speak(self):
        with self.assertRaises(VoiceError) as caught:
            await self.voice.staff_say(self.call.call_id, "staff-1", "alo")
        self.assertEqual(caught.exception.code, "not_staff_active")
        await self.hand_over()
        await self.voice.takeover(self.call.call_id, "staff-1")
        with self.assertRaises(VoiceError) as caught:
            await self.voice.staff_say(self.call.call_id, "staff-2", "alo")
        self.assertEqual(caught.exception.code, "already_assigned")

    async def test_a_quote_that_cannot_be_read_raises_no_alert(self):
        async def broken(_sku, _date):
            return None

        copilot = Copilot(broken)
        self.assertEqual(await copilot.check("AirPure X giá 1.000.000đ", call_date="2026-10-20"), [])

    async def test_spoken_price_uses_previous_product_only_for_explicit_references(self):
        copilot = Copilot(quote)
        kwargs = {"call_date": "2026-10-20", "context_sku": "SKU-AP-X"}
        alerts = await copilot.check("Máy này bên em giá ba triệu đồng ạ", **kwargs)
        self.assertEqual([(a.sku, a.said) for a in alerts], [("SKU-AP-X", 3_000_000)])
        self.assertEqual(await copilot.check("Máy lọc hãng khác giá ba triệu đồng", **kwargs), [])
        self.assertEqual(await copilot.check("Máy này phí lắp ba trăm nghìn đồng", **kwargs), [])
        suggestions = await copilot.price_suggestions("Giá máy lọc mẫu ABC bao nhiêu tiền?", **kwargs)
        self.assertEqual(suggestions[0][0], None)
        self.assertIn("tên mẫu", suggestions[0][1])
        alerts = await copilot.check("Giá ba triệu đồng", **kwargs, report_unverified=True)
        self.assertEqual([(a.sku, a.status) for a in alerts], [("SKU-AP-X", "mismatch")])
        alerts = await copilot.check("Giá ba triệu đồng", call_date=kwargs["call_date"], report_unverified=True)
        self.assertEqual([(a.sku, a.status) for a in alerts], [(None, "needs_product")])
        alerts = await copilot.check("Máy hãng khác giá ba triệu đồng", **kwargs, report_unverified=True)
        self.assertEqual([(a.sku, a.status) for a in alerts], [(None, "needs_product")])

    async def test_the_mcp_quote_source_swallows_tool_errors(self):
        class Client:
            async def call_tool(self, name, arguments):
                raise RuntimeError("down")

        self.assertIsNone(await mcp_quote_source(Client())("SKU-AP-X", "2026-10-20"))

        class Ok:
            async def call_tool(self, name, arguments):
                return SimpleNamespace(ok=True, data={"final_price_vnd": 1})

        self.assertEqual(await mcp_quote_source(Ok())("SKU-AP-X", "2026-10-20"), {"final_price_vnd": 1})

    def test_the_product_matcher_finds_catalog_products(self):
        self.assertEqual(catalog_products("Máy lọc không khí AirPure X giá 4.890.000đ"), ["SKU-AP-X"])
        self.assertEqual(catalog_products("Tui muốn tìm hiểu AirPure X"), ["SKU-AP-X"])
        self.assertEqual(catalog_products("Dạ em chào chị"), [])


if __name__ == "__main__":
    unittest.main()
