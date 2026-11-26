"""One PII display policy for every chat surface: HTTP history, previews and SSE.

The vault lives in the runtime, keyed by session, and the session ID of a persisted
conversation is its conversation ID. These tests pin what a UI is allowed to receive:
a name or an address restored from *that* conversation's vault, an identifier cut to its
last four digits, and ``[thông tin đã ẩn]`` wherever nothing in scope can restore a
token. They also pin that the surfaces agree -- the customer page reading one
conversation's feed and the staff workspace reading the global one must render the same
message the same way, as must history and realtime.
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
from tests.test_harness import ScriptedClient, WAIT_S

NAME = "Nguyễn Văn An"
OTHER_NAME = "Trần Thị Bình"
ADDRESS = "12 Lê Lợi"
PHONE = "0912345678"
NATIONAL_ID = "012345678901"
BANK_ACCOUNT = "123456789012"
HIDDEN = "[thông tin đã ẩn]"

#: Semicolons so each labelled value ends where the next begins: the tokenizer takes a
#: label's value up to the next clause boundary, and these tests name the exact values.
CUSTOMER_TURN = f"Tôi tên là {NAME}; số điện thoại {PHONE}; địa chỉ: {ADDRESS}"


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


class VaultRenderingTests(unittest.TestCase):
    """Tests A-D at the renderer, which is the only place this policy is written."""

    def setUp(self):
        self.vault = PIIVault()
        self.tokens = {
            "NAME": self.vault.token(NAME, "NAME"),
            "ADDR": self.vault.token(ADDRESS, "ADDR"),
            "PHONE": self.vault.token(PHONE, "PHONE"),
            "ID": self.vault.token(NATIONAL_ID, "ID"),
            "BANK": self.vault.token(BANK_ACCOUNT, "BANK"),
        }

    def _content(self, text, vault=None, sender="customer"):
        payload = {"sender_type": sender, "content": text}
        return render_chat_payload(payload, vault)["content"]

    def test_a_name_and_address_are_restored_from_the_vault(self):
        displayed = self._content(
            f"{self.tokens['NAME']} đang ở {self.tokens['ADDR']}", self.vault)
        self.assertEqual(displayed, f"{NAME} đang ở {ADDRESS}")

    def test_b_a_phone_opens_in_the_customers_words_and_closes_in_the_shops(self):
        """Cùng một con số, hai cách hiển thị, quyết định bởi ai đã viết câu đó."""
        self.assertEqual(self._content(self.tokens["PHONE"], self.vault), PHONE)
        for sender in ("agent", "staff"):
            with self.subTest(sender=sender):
                displayed = self._content(self.tokens["PHONE"], self.vault, sender=sender)
                self.assertEqual(displayed, "******5678")
                self.assertNotIn(PHONE, displayed)

    def test_c_national_id_and_bank_account_keep_only_their_last_four(self):
        displayed = self._content(
            f"CCCD {self.tokens['ID']}, STK {self.tokens['BANK']}", self.vault)
        self.assertIn("********8901", displayed)
        self.assertIn("********9012", displayed)
        self.assertNotIn(NATIONAL_ID, displayed)
        self.assertNotIn(BANK_ACCOUNT, displayed)

    def test_d_a_token_with_nothing_to_restore_it_is_hidden(self):
        self.assertEqual(self._content("[[PHONE_999]]", self.vault), HIDDEN)
        # No vault at all -- a conversation this process no longer holds a session for.
        self.assertEqual(self._content(self.tokens["NAME"]), HIDDEN)
        self.assertEqual(self._content(self.tokens["NAME"], PIIVault()), HIDDEN)

    def test_a_minted_token_cannot_collide_with_an_unrestorable_one(self):
        """A stale token is hidden before redaction mints anything over its number.

        Token numbers come from one counter per vault, so a historical ``[[NAME_1]]`` and
        a token minted for raw text in the same message can claim the same number. Hiding
        what this vault cannot restore, before any minting, is what stops the stale token
        from resolving to the value beside it.
        """
        displayed = self._content(f"[[NAME_1]], tôi tên là {NAME}", PIIVault())
        self.assertNotIn("[[", displayed)
        self.assertTrue(displayed.startswith(HIDDEN), displayed)
        self.assertIn(NAME, displayed)

    def test_rendering_a_rendered_payload_changes_nothing(self):
        payload = {"sender_type": "customer",
                   "content": f"{self.tokens['NAME']}, {self.tokens['PHONE']}, "
                              f"{self.tokens['ADDR']}"}
        once = render_chat_payload(payload, self.vault)
        self.assertEqual(render_chat_payload(once, self.vault), once)
        self.assertEqual(render_chat_payload(once), once)

    def test_display_never_writes_into_the_session_vault(self):
        self._content(f"Gọi lại {PHONE} nhé; địa chỉ: 99 Trần Phú", self.vault)
        self.assertEqual(self.vault.resolve(self.tokens["PHONE"], "PHONE"), PHONE)
        self.assertEqual(self.vault.token(PHONE, "PHONE"), self.tokens["PHONE"])
        # The address the projection saw was never minted into trusted state.
        self.assertNotIn("99 Trần Phú", json.dumps(
            {token: self.vault.resolve(token, kind)
             for token, kind in (("[[ADDR_6]]", "ADDR"), ("[[ADDR_7]]", "ADDR"))},
            ensure_ascii=False))

    def test_every_display_surface_of_a_payload_is_rendered(self):
        payload = {
            "last_message": {"sender_type": "customer", "content": self.tokens["PHONE"]},
            "brief_snapshot": {"customer_name": self.tokens["NAME"],
                               "notes": [self.tokens["ADDR"], "[[PHONE_999]]"]},
            "memory": {"data": {"profile": {"phone": self.tokens["PHONE"]}}},
            "customer_ref": self.tokens["NAME"],
            "transcript": f"Khách nói: {self.tokens['PHONE']}",
            "preview": self.tokens["ADDR"],
            "text": self.tokens["NAME"],
        }
        displayed = render_chat_payload(payload, self.vault)
        flat = json.dumps(displayed, ensure_ascii=False)
        self.assertNotIn("[[", flat)
        self.assertNotIn(PHONE, flat)
        self.assertEqual(displayed["last_message"]["content"], "******5678")
        self.assertEqual(displayed["brief_snapshot"]["customer_name"], NAME)
        self.assertEqual(displayed["brief_snapshot"]["notes"], [ADDRESS, HIDDEN])
        self.assertEqual(displayed["memory"]["data"]["profile"]["phone"], "******5678")
        self.assertEqual(displayed["customer_ref"], NAME)
        self.assertEqual(displayed["preview"], ADDRESS)
        self.assertEqual(displayed["text"], NAME)
        self.assertEqual(payload["customer_ref"], self.tokens["NAME"], "storage untouched")


class ChatSurfaceTests(unittest.IsolatedAsyncioTestCase):
    """Tests E-H over the real API: history, a stored brief, SSE and both feeds."""

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = AgentRuntime(ScriptedClient(*["Em đã ghi nhận ạ."] * 4))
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
            json={"client_message_id": turn, "content": text}), timeout=WAIT_S)
        self.assertIn(response.status_code, (200, 202), response.text)
        return response.json()

    def _tokens(self, conversation=None):
        """The tokens this conversation's own vault holds, read from a detached copy."""
        vault = self.runtime.display_vault(conversation or self.cid)
        self.assertIsNotNone(vault, "the turn should have filled this session's vault")
        return {kind: vault.token(value, kind) for kind, value in
                (("NAME", NAME), ("ADDR", ADDRESS), ("PHONE", PHONE))}

    def _queued_handoff(self, conversation, brief):
        handoff = self.store.start_handoff(
            conversation, turn_id="turn-1", call_id="state", provider="agent-state",
            brief=brief)
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
        return handoff["id"]

    async def _read(self, target, *, minimum=1, timeout=8.0):
        """Open a stream, collect frames until `minimum` arrive, then hang up.

        httpx's ASGI transport buffers a response until the app finishes, which an event
        stream never does, so the app is driven directly -- the same approach as the SSE
        feed tests, and it exercises routing and middleware all the same.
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

    async def test_e_history_restores_from_the_vault_and_display_never_writes(self):
        await self._send(CUSTOMER_TURN)
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        customer = next(m for m in messages if m["sender_type"] == "customer")
        self.assertIn(NAME, customer["content"])
        self.assertIn(ADDRESS, customer["content"])
        # Lời của khách đọc lại đúng như họ gõ; số chỉ bị che khi shop nhắc lại.
        self.assertIn(PHONE, customer["content"])
        self.assertNotIn("******5678", customer["content"])
        agent = next(m for m in messages if m["sender_type"] == "agent")
        self.assertNotIn(PHONE, agent["content"])
        self.assertNotIn("[[", json.dumps(messages, ensure_ascii=False))
        # What the database holds is the tokenised form, and reading it does not change
        # it: the same bytes before and after a render.
        stored = next(m["content"] for m in self.store.list_messages(self.cid)
                      if m["sender_type"] == "customer")
        self.assertNotIn(PHONE, stored)
        self.assertNotIn(NAME, stored)
        self.assertNotIn(ADDRESS, stored)
        self.assertRegex(stored, r"\[\[PHONE_\d+\]\]")
        await self.http.get(f"/conversations/{self.cid}/messages")
        self.assertEqual(next(m["content"] for m in self.store.list_messages(self.cid)
                              if m["sender_type"] == "customer"), stored)

    async def test_e_a_stored_brief_is_restored_and_a_stale_token_is_hidden(self):
        await self._send(CUSTOMER_TURN)
        tokens = self._tokens()
        handoff_id = self._queued_handoff(self.cid, {
            "customer_name": tokens["NAME"], "address": tokens["ADDR"],
            "phone": tokens["PHONE"], "previous_phone": "[[PHONE_999]]"})
        brief = (await self.http.get(
            f"/staff/handoffs/{handoff_id}")).json()["brief_snapshot"]
        self.assertEqual(brief["customer_name"], NAME)
        self.assertEqual(brief["address"], ADDRESS)
        self.assertEqual(brief["phone"], "******5678")
        self.assertEqual(brief["previous_phone"], HIDDEN)
        self.assertEqual(self.store.get_handoff(handoff_id)["brief_snapshot"]["phone"],
                         tokens["PHONE"], "storage untouched")

    async def test_each_conversation_is_rendered_with_its_own_vault(self):
        other = await self._conversation()
        # A name only, so each vault mints the same number for a different person.
        await self._send(f"Tôi tên là {NAME}")
        await self._send(f"Tôi tên là {OTHER_NAME}", conversation=other, turn="turn-2")
        mine = self.runtime.display_vault(self.cid).token(NAME, "NAME")
        theirs = self.runtime.display_vault(other).token(OTHER_NAME, "NAME")
        # Token numbers are vault-local: the same token means two different people here.
        self.assertEqual(mine, theirs)
        first = self._queued_handoff(self.cid, {"customer_name": mine})
        second = self._queued_handoff(other, {"customer_name": theirs})
        for handoff_id, expected, forbidden in ((first, NAME, OTHER_NAME),
                                                (second, OTHER_NAME, NAME)):
            with self.subTest(handoff=handoff_id):
                brief = (await self.http.get(
                    f"/staff/handoffs/{handoff_id}")).json()["brief_snapshot"]
                self.assertEqual(brief["customer_name"], expected)
                self.assertNotIn(forbidden, json.dumps(brief, ensure_ascii=False))

    async def test_e_a_restarted_process_restores_from_the_stored_vault(self):
        await self._send(CUSTOMER_TURN)
        tokens = self._tokens()
        handoff_id = self._queued_handoff(
            self.cid, {"customer_name": tokens["NAME"], "phone": tokens["PHONE"],
                       "never_minted": "[[PHONE_999]]"})
        # A process that has restarted: the same rows, no session vault, and a vault
        # loaded from the database -- which is what the mapping was always kept for.
        restarted = ChatService(self.store, AgentRuntime(ScriptedClient()))
        brief = (await restarted.get_handoff(handoff_id))["brief_snapshot"]
        self.assertEqual(brief["customer_name"], NAME)
        self.assertEqual(brief["phone"], "******5678")
        # A token this conversation never minted is still never guessed at.
        self.assertEqual(brief["never_minted"], HIDDEN)
        # Brief che (ở trên), còn chính câu của khách thì mở lại được từ vault.
        customer = next(m for m in await restarted.list_messages(self.cid)
                        if m["sender_type"] == "customer")
        self.assertIn(NAME, customer["content"])
        self.assertIn(PHONE, customer["content"])

    async def test_the_customer_and_the_workspace_read_the_same_sentence(self):
        """Lời của khách hiện như họ gõ, và giống nhau ở cả hai màn.

        Che một con số ngay trong câu khách vừa viết không giấu được gì với ai và đọc
        như một lỗi. Những gì vẫn che: câu trợ lý nhắc lại con số đó, dòng xem trước
        trong hộp thư, brief và bộ nhớ.
        """
        await self._send(f"Thôi, hãy gọi số {PHONE} này giúp tôi nhé")
        own = (await self.http.get(
            f"/conversations/{self.cid}/messages?viewer=customer")).json()["messages"]
        customer = next(m for m in own if m["sender_type"] == "customer")
        self.assertIn(PHONE, customer["content"])
        self.assertNotIn("******5678", customer["content"])

        staff = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        same = next(m for m in staff if m["sender_type"] == "customer")
        self.assertEqual(same["content"], customer["content"],
                         "lời của khách không đổi theo người đang đọc")
        # Nhưng hộp thư, nơi nhìn nhiều khách cùng lúc, vẫn chỉ có bốn số cuối.
        inbox = json.dumps((await self.http.get("/conversations")).json(), ensure_ascii=False)
        self.assertNotIn(PHONE, inbox)

    async def test_the_agent_repeating_a_number_stays_masked_for_everyone(self):
        await self._send(f"Số của tôi là {PHONE}", turn="turn-1")
        # An agent sentence quoting the number back, stored the way a reply is stored.
        with self.store.transaction():
            reply, _ = self.store.protect(self.cid, f"Em gọi lại số {PHONE} ạ")
            self.store.begin_message(self.cid, client_message_id="staff-1", content=reply,
                                     sender_type="customer", sender_id=self.cid)
        rows = (await self.http.get(
            f"/conversations/{self.cid}/messages?viewer=customer")).json()["messages"]
        self.assertTrue(any(PHONE in row["content"] for row in rows))
        # And on the staff feed the same conversation is masked throughout.
        feed = json.dumps((await self.http.get("/conversations")).json(), ensure_ascii=False)
        self.assertNotIn(PHONE, feed)

    async def test_an_owner_view_never_reveals_a_brief_or_another_surface(self):
        await self._send(CUSTOMER_TURN)
        tokens = self._tokens()
        handoff_id = self._queued_handoff(self.cid, {"phone": tokens["PHONE"]})
        brief = (await self.http.get(
            f"/staff/handoffs/{handoff_id}")).json()["brief_snapshot"]
        self.assertEqual(brief["phone"], "******5678")
        context = (await self.http.get(
            f"/staff/conversations/{self.cid}/context")).json()
        self.assertNotIn(PHONE, json.dumps(context, ensure_ascii=False))

    async def test_f_realtime_renders_exactly_as_history_does(self):
        await self._send(CUSTOMER_TURN)
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        history = {message["id"]: message["content"] for message in messages}
        for feed in (f"/conversations/{self.cid}/events?after_id=0", "/events?after_id=0"):
            with self.subTest(feed=feed):
                frames = await self._read(feed, minimum=4)
                flat = json.dumps(frames, ensure_ascii=False)
                self.assertNotIn("[[", flat)
                # Realtime khớp đúng lịch sử: lời khách mở, lời trợ lý che. Soát phần
                # của trợ lý thôi, vì phần của khách bây giờ mang số thật.
                for frame in frames:
                    message = (frame.get("data") or {}).get("message") or {}
                    if message.get("sender_type") == "agent":
                        self.assertNotIn(PHONE, message.get("content", ""))
                created = [frame["data"]["message"] for frame in frames
                           if frame["event"] == "message.created"]
                self.assertEqual(len(created), 2, frames)
                for message in created:
                    self.assertEqual(message["content"], history[message["id"]])
                customer = next(m for m in created if m["sender_type"] == "customer")
                self.assertIn(NAME, customer["content"])
                self.assertIn(PHONE, customer["content"])

    async def test_g_the_customer_page_and_the_workspace_agree(self):
        await self._send(CUSTOMER_TURN)
        # /chat reads its own conversation's messages; /workspace reads the inbox list and
        # the staff context on top of the same messages.
        messages = (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
        customer = next(m for m in messages if m["sender_type"] == "customer")
        conversations = (await self.http.get("/conversations")).json()["conversations"]
        row = next(item for item in conversations if item["id"] == self.cid)
        context = (await self.http.get(f"/staff/conversations/{self.cid}/context")).json()
        # Dòng xem trước là một bề mặt khác với khung chat: nó tóm tắt nhiều hội thoại
        # trên một màn, nên vẫn che, kể cả khi tin cuối là lời của khách.
        last = max(messages, key=lambda m: m["sequence"])
        if last["sender_type"] == "customer":
            self.assertNotIn(PHONE, row["last_message"]["content"])
        else:
            self.assertEqual(row["last_message"]["content"], last["content"])
        for surface in (messages, row, context):
            flat = json.dumps(surface, ensure_ascii=False)
            self.assertNotIn("[[", flat)
        # Số chỉ được phép xuất hiện trong chính câu khách viết, không ở hộp thư hay
        # ngữ cảnh nhân viên.
        self.assertIn(PHONE, customer["content"])
        for surface in (row, context):
            self.assertNotIn(PHONE, json.dumps(surface, ensure_ascii=False))
        self.assertEqual(
            [m["content"] for m in messages if m["sender_type"] != "customer"
             and PHONE in m["content"]], [])
        self.assertIn(NAME, customer["content"])

    async def test_h_handoff_and_a_staff_reply_still_work_and_are_rendered(self):
        await self._send(CUSTOMER_TURN)
        handoff_id = self._queued_handoff(
            self.cid, {"escalation_reason": "khách yêu cầu gặp người thật"})
        queue = (await self.http.get("/staff/handoffs")).json()["handoffs"]
        self.assertIn(handoff_id, [item["id"] for item in queue])
        accepted = await self.http.post(f"/staff/handoffs/{handoff_id}/accept",
                                        json={"staff_id": "sale-1"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["assigned_staff_id"], "sale-1")
        reply = await self.http.post(
            f"/staff/conversations/{self.cid}/messages",
            json={"client_message_id": "staff-1", "staff_id": "sale-1",
                  "content": f"Em xác nhận số {PHONE}; địa chỉ: {ADDRESS} ạ"})
        self.assertEqual(reply.status_code, 200, reply.text)
        content = reply.json()["message"]["content"]
        self.assertIn("******5678", content)
        self.assertIn(ADDRESS, content)
        self.assertNotIn(PHONE, content)
        staff = next(m for m in (await self.http.get(
            f"/conversations/{self.cid}/messages")).json()["messages"]
            if m["sender_type"] == "staff")
        self.assertEqual(staff["content"], content)


if __name__ == "__main__":
    unittest.main()
