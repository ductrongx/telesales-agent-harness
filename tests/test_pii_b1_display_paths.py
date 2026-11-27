"""B1: no internal PII token ever reaches a customer screen, a workspace or an API body.

The bug was reported as "[[PHONE_1]], [[ADDR_2]] shown to the customer". These tests pin
the display policy on every path a chat payload can leave the backend by -- history, the
POST receipt, a retry, the conversation preview, staff context, a handoff brief and the
SSE feed -- and they pin it as *rendering*: an identifier stops at its last four digits,
a name or address comes back only from the vault of the conversation it belongs to, and
anything unresolvable reads as "[thông tin đã ẩn]". Nothing here changes storage.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from tests.test_harness import ScriptedClient

NAME = "Nguyễn Văn An"
OTHER_NAME = "Trần Thị Bình"
ADDRESS = "12 Lê Lợi Q1"
PHONE = "0912345678"
BANK = "123456789012"
HIDDEN = "[thông tin đã ẩn]"
MASKED_PHONE = "******5678"
#: Semicolons so each labelled value ends where the next begins.
TURN = f"Tôi tên là {NAME}; sđt của tôi là {PHONE}; địa chỉ: {ADDRESS}"
TOKEN_SYNTAX = ("[[PHONE_", "[[ADDR_", "[[NAME_", "[[ID_", "[[BANK_")


def _frames(text):
    """Parse an SSE payload into [{'id','event','data'}], ignoring comments/heartbeats."""
    frames = []
    for block in text.split("\n\n"):
        frame = {}
        for line in block.splitlines():
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(": ")
            frame[field] = value
        if frame.get("event"):
            frame["data"] = json.loads(frame.get("data") or "null")
            frames.append(frame)
    return frames


class RendererPolicyTests(unittest.TestCase):
    """The policy itself, at the one function that writes it."""

    def setUp(self):
        self.vault = PIIVault()
        self.name = self.vault.token(NAME, "NAME")
        self.address = self.vault.token(ADDRESS, "ADDR")
        self.phone = self.vault.token(PHONE, "PHONE")
        self.bank = self.vault.token(BANK, "BANK")

    def _shown(self, text, vault=None):
        payload = {"sender_type": "customer", "content": text}
        return render_chat_payload(payload, vault)["content"]

    def test_the_customers_own_words_come_back_whole_except_the_account_number(self):
        """Lời khách hiện như họ gõ; riêng STK và CCCD dừng ở bốn số cuối."""
        shown = self._shown(f"{self.name} ở {self.address}, gọi {self.phone}, STK {self.bank}",
                            self.vault)
        self.assertEqual(shown, f"{NAME} ở {ADDRESS}, gọi {PHONE}, STK ********9012")
        self.assertNotIn(BANK, shown)

    def test_what_the_shop_says_back_still_stops_at_four_digits(self):
        for sender in ("agent", "staff"):
            with self.subTest(sender=sender):
                payload = {"sender_type": sender, "content": f"Em gọi lại {self.phone} nhé"}
                shown = render_chat_payload(payload, self.vault)["content"]
                self.assertEqual(shown, f"Em gọi lại {MASKED_PHONE} nhé")

    def test_a_token_nothing_can_restore_is_hidden_not_printed(self):
        self.assertEqual(self._shown("[[PHONE_999]]", self.vault), HIDDEN)
        # No vault: a conversation this process holds no session for.
        self.assertEqual(self._shown(self.name), HIDDEN)
        self.assertEqual(self._shown(self.name, PIIVault()), HIDDEN)

    def test_a_stale_token_cannot_borrow_a_value_minted_beside_it(self):
        """Token numbers restart per vault, so the same number means different people.

        Rendering raw text mints tokens of its own; if those minted numbers were visible
        to a stale token in the same payload, one customer's number would be shown under
        another's token. The field order below is exactly that trap.
        """
        payload = {"first": {"sender_type": "customer", "content": f"sđt của tôi là {PHONE}"},
                   "second": {"sender_type": "customer", "content": "số cũ [[PHONE_1]]"}}
        shown = render_chat_payload(payload)
        self.assertEqual(shown["first"]["content"], f"sđt của tôi là {PHONE}")
        self.assertEqual(shown["second"]["content"], f"số cũ {HIDDEN}")

    def test_every_display_surface_of_one_payload_is_rendered(self):
        payload = {
            "last_message": {"sender_type": "customer", "content": self.phone},
            "brief_snapshot": {"customer_name": self.name,
                               "notes": [self.address, "[[PHONE_999]]"]},
            "memory": {"data": {"profile": {"phone": self.phone}}},
            "customer_ref": self.name,
            "transcript": f"Khách nói: {self.phone}",
            "preview": self.address,
            "text": self.name,
        }
        shown = render_chat_payload(payload, self.vault)
        flat = json.dumps(shown, ensure_ascii=False)
        for fragment in TOKEN_SYNTAX:
            self.assertNotIn(fragment, flat)
        self.assertNotIn(PHONE, flat)
        self.assertEqual(shown["last_message"]["content"], MASKED_PHONE)
        self.assertEqual(shown["brief_snapshot"]["customer_name"], NAME)
        self.assertEqual(shown["brief_snapshot"]["notes"], [ADDRESS, HIDDEN])
        self.assertEqual(shown["memory"]["data"]["profile"]["phone"], MASKED_PHONE)
        self.assertEqual(shown["customer_ref"], NAME)
        self.assertEqual(shown["preview"], ADDRESS)
        self.assertEqual(shown["text"], NAME)

    def test_display_never_writes_into_the_conversation_vault(self):
        before = self.vault.token(PHONE, "PHONE")
        self._shown(f"gọi lại {PHONE}; địa chỉ: 99 Trần Phú nhé", self.vault)
        self.assertEqual(self.vault.token(PHONE, "PHONE"), before)
        self.assertIsNone(self.vault.resolve("[[ADDR_5]]", "ADDR"))
        self.assertNotIn("99 Trần Phú", json.dumps(
            [self.vault.resolve(f"[[ADDR_{n}]]", "ADDR") for n in range(1, 9)],
            ensure_ascii=False))

    def test_rendering_a_rendered_payload_changes_nothing(self):
        payload = {"sender_type": "agent",
                   "content": f"Em gửi tới {self.address}, gọi {self.phone} ạ."}
        once = render_chat_payload(payload, self.vault)
        self.assertEqual(render_chat_payload(once, self.vault), once)
        self.assertEqual(render_chat_payload(once), once)

    def test_commerce_numbers_are_not_mistaken_for_identifiers(self):
        payload = {"memory": {"data": {"commerce": {"price_quoted_vnd": 890000},
                                       "order": {"code": "DH123456"}}}}
        shown = render_chat_payload(payload)
        self.assertEqual(shown["memory"]["data"]["commerce"]["price_quoted_vnd"], 890000)
        self.assertEqual(shown["memory"]["data"]["order"]["code"], "DH123456")


class ChatPathTests(unittest.IsolatedAsyncioTestCase):
    """Every path a chat payload leaves the backend by, over the real app."""

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = AgentRuntime(ScriptedClient(*[f"Em gọi lại số {PHONE} nhé ạ."] * 4))
        self.chat = ChatService(self.store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=self.chat)
            finally:
                self.store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")
        self.cid = await self._conversation()

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def _conversation(self):
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})
        self.assertEqual(created.status_code, 201, created.text)
        return created.json()["conversation"]["id"]

    async def _send(self, text, *, conversation=None, turn="turn-1"):
        response = await asyncio.wait_for(self.http.post(
            f"/conversations/{conversation or self.cid}/messages",
            json={"client_message_id": turn, "content": text}), timeout=20)
        self.assertIn(response.status_code, (200, 202), response.text)
        return response.json()

    @staticmethod
    def _without_customer_words(value):
        """Bỏ nội dung do khách viết ra khỏi payload, giữ nguyên phần còn lại.

        Lời của khách hiện đúng như họ gõ trên mọi bề mặt chat, nên không soát số trong
        đó nữa; cái cần soát là mọi chỗ KHÁC — câu của trợ lý, dòng xem trước, brief,
        bộ nhớ — nơi một con số phải dừng ở bốn số cuối.
        """
        if isinstance(value, list):
            return [ChatPathTests._without_customer_words(item) for item in value]
        if not isinstance(value, dict):
            return value
        if value.get("sender_type") == "customer" and "content" in value:
            value = {**value, "content": ""}
        return {key: ChatPathTests._without_customer_words(item) for key, item in value.items()}

    def _assert_clean(self, payload, *, allow=()):
        flat = json.dumps(payload, ensure_ascii=False)
        for fragment in TOKEN_SYNTAX:
            self.assertNotIn(fragment, flat, "internal token syntax reached a surface")
        elsewhere = json.dumps(self._without_customer_words(payload), ensure_ascii=False)
        for secret in (PHONE, BANK):
            if secret not in allow:
                self.assertNotIn(secret, elsewhere)
        # Số tài khoản thì không mở ở đâu cả, kể cả trong chính câu khách viết.
        if BANK not in allow:
            self.assertNotIn(BANK, flat)

    async def _read(self, target, *, minimum=1, timeout=8.0):
        """Open an event stream, collect frames, then hang up.

        httpx's ASGI transport buffers a response until the app finishes, which a stream
        never does, so the app is driven directly; routing and middleware still run.
        """
        path, _, query = target.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                 "http_version": "1.1", "method": "GET", "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": query.encode(),
                 "root_path": "", "client": ("test", 1234), "server": ("test", 80),
                 "headers": [(b"host", b"test"), (b"accept", b"text/event-stream")]}
        buffer, start, hang_up = "", {}, asyncio.Event()
        requested = False

        async def receive():
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await hang_up.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal buffer
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                buffer += message.get("body", b"").decode("utf-8")
                if len(_frames(buffer)) >= minimum:
                    hang_up.set()

        try:
            await asyncio.wait_for(self.app(scope, receive, send), timeout)
        except asyncio.TimeoutError:
            pass
        finally:
            hang_up.set()
        self.assertEqual(start.get("status"), 200)
        return _frames(buffer)

    async def test_1_history_shows_the_turn_as_the_customer_typed_it(self):
        await self._send(TURN)
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        self._assert_clean(messages)
        customer = next(m for m in messages if m["sender_type"] == "customer")
        self.assertIn(NAME, customer["content"])
        self.assertIn(ADDRESS, customer["content"])
        self.assertIn(PHONE, customer["content"])
        self.assertNotIn(MASKED_PHONE, customer["content"])

    async def test_2_the_agent_repeating_the_number_is_masked_too(self):
        await self._send(TURN)
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        agent = next(m for m in messages if m["sender_type"] == "agent")
        self.assertIn(MASKED_PHONE, agent["content"])
        self.assertNotIn(PHONE, agent["content"])

    async def test_3_the_receipt_and_a_retry_carry_the_same_rendered_text(self):
        first = await self._send(TURN)
        self._assert_clean(first)
        again = await self._send(TURN)
        self.assertEqual(again, first, "a retry must not re-render differently")

    async def test_4_the_workspace_surfaces_agree_with_history(self):
        await self._send(TURN)
        brief = {"customer_name": NAME, "phone": PHONE, "address": ADDRESS,
                 "note": "[[PHONE_999]]"}
        handoff = self.store.start_handoff(self.cid, turn_id="turn-1", call_id="state",
                                           provider="agent-state", brief=brief)
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
        inbox = (await self.http.get("/conversations")).json()
        context = (await self.http.get(
            f"/staff/conversations/{self.cid}/context")).json()
        queue = (await self.http.get("/staff/handoffs")).json()
        single = (await self.http.get(f"/staff/handoffs/{handoff['id']}")).json()
        for payload in (inbox, context, queue, single):
            self._assert_clean(payload)
        self.assertEqual(single["brief_snapshot"]["phone"], MASKED_PHONE)
        self.assertEqual(single["brief_snapshot"]["note"], HIDDEN)
        self.assertEqual(self.store.get_handoff(handoff["id"])["brief_snapshot"]["phone"],
                         PHONE, "display must not rewrite what is stored")

    async def test_5_realtime_renders_exactly_as_history_does(self):
        await self._send(TURN)
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        history = {message["id"]: message["content"] for message in messages}
        frames = await self._read(f"/conversations/{self.cid}/events?after_id=0", minimum=3)
        self._assert_clean(frames)
        created = [frame["data"]["message"] for frame in frames
                   if frame["event"] == "message.created"]
        self.assertTrue(created, frames)
        for message in created:
            self.assertEqual(message["content"], history[message["id"]])

    async def test_5b_the_customer_reads_their_own_message_as_they_typed_it(self):
        """Lời của khách hiện đúng như họ gõ, trên trang khách lẫn màn nhân viên.

        Che một con số ngay trong câu khách vừa viết không giấu được gì với ai và đọc
        như một lỗi. Ngược lại, câu trợ lý nhắc lại con số đó, dòng xem trước trong hộp
        thư và brief vẫn dừng ở bốn số cuối: ở đó nó là thông tin được chép lại, không
        phải lời của người sở hữu nó.
        """
        await self._send(f"Hãy gọi lại số {PHONE} giúp tôi nhé")
        own = (await self.http.get(
            f"/conversations/{self.cid}/messages?viewer=customer")).json()["messages"]
        mine = next(m for m in own if m["sender_type"] == "customer")
        self.assertIn(PHONE, mine["content"])
        self.assertNotIn(MASKED_PHONE, mine["content"])
        for fragment in TOKEN_SYNTAX:
            self.assertNotIn(fragment, json.dumps(own, ensure_ascii=False))
        # The agent repeating it is not the customer's own words, so it stays masked.
        agent = next(m for m in own if m["sender_type"] == "agent")
        self.assertIn(MASKED_PHONE, agent["content"])
        self.assertNotIn(PHONE, agent["content"])
        # Màn nhân viên đọc cùng một câu đó: lời khách không đổi theo người xem.
        workspace = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        self._assert_clean(workspace)
        self.assertEqual(next(m["content"] for m in workspace if m["sender_type"] == "customer"),
                         mine["content"])
        # Những bề mặt tổng hợp của màn nhân viên thì vẫn không mang số.
        self._assert_clean((await self.http.get("/conversations")).json())
        self._assert_clean((await self.http.get(
            f"/staff/conversations/{self.cid}/context")).json())

    async def test_6_one_conversation_is_never_rendered_with_another_s_vault(self):
        """Customer A's value cannot surface in customer B's payload.

        Token numbers come from a per-vault counter, so both conversations below mint
        ``[[NAME_1]]`` for different people. What protects them is scope: each payload is
        rendered with the vault of the conversation it belongs to, and one carried into
        the other resolves inside *that* conversation or not at all -- never into A's
        customer. (A token a customer types is stripped at input; this writes one past
        that guard on purpose, to exercise the display rule alone.)
        """
        other = await self._conversation()
        await self._send(f"Tôi tên là {NAME}")
        await self._send(f"Tôi tên là {OTHER_NAME}", conversation=other, turn="turn-2")
        mine = self.runtime.display_vault(self.cid).token(NAME, "NAME")
        theirs = self.runtime.display_vault(other).token(OTHER_NAME, "NAME")
        self.assertEqual(mine, theirs, "token numbers are vault-local, hence the risk")
        self.store.begin_message(other, client_message_id="carry",
                                 content=f"Người trước: {mine}",
                                 sender_type="customer", sender_id=other)
        rows = (await self.http.get(f"/conversations/{other}/messages")).json()["messages"]
        flat = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn(NAME, flat, "the other conversation's customer must not appear")
        for fragment in TOKEN_SYNTAX:
            self.assertNotIn(fragment, flat)
        # And with no vault for that conversation, nothing is guessed at at all.
        detached = render_chat_payload(
            {"sender_type": "customer", "content": f"Người trước: {mine}"}, None)
        self.assertEqual(detached["content"], f"Người trước: {HIDDEN}")

    async def test_7_no_session_no_guessing(self):
        """A conversation this process holds no session for shows tokens as hidden."""
        await self._send(TURN)
        restarted = ChatService(self.store, AgentRuntime(ScriptedClient()))
        rows = render_chat_payload(await restarted.list_messages(self.cid),
                                   restarted.display_vault(self.cid))
        self._assert_clean(rows)

    async def test_8_the_database_keeps_no_identifier_or_account_number(self):
        """What the write path guarantees, pinned at the file itself.

        The WAL holds rows the main file has not absorbed yet, so both are read. Every
        personal value is a token on disk; the value behind it lives encrypted in the
        vault, which is what lets the same bytes render for a person later.
        """
        await self._send(f"{TURN}; STK {BANK}")
        raw = b""
        for suffix in ("", "-wal"):
            path = Path(self.store.path + suffix)
            if path.exists():
                raw += path.read_bytes()
        for secret in (BANK, PHONE, NAME, ADDRESS):
            self.assertNotIn(secret.encode(), raw, f"{secret[:4]} must not be stored")
        self.assertIn(b"[[PHONE_", raw, "it is stored as a token instead")


if __name__ == "__main__":
    unittest.main()
