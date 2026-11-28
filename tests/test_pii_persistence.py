"""PII protection on the write path: tokenised before storage, restorable afterwards.

The display policy is tested next door, in ``test_pii_display_surface``. These tests are
about what is on disk, what the provider receives, and what survives a restart -- the
half of the policy that a renderer cannot provide, because by the time a renderer runs
the plaintext has already been written.

Everything here uses invented data in a temporary database. The raw rows are read with
``sqlite3`` directly rather than through the store, so a passing assertion is about the
bytes and not about the accessor that wrote them.
"""
import asyncio
import json
import logging
from pathlib import Path
import sqlite3
import tempfile
import unittest

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import SUPPORTED_SCHEMA_VERSION, ChatStore
from ecommerce_callcenter_agent.guardrails.crypto import KEK_ENV, VaultKeyError
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from tests.test_harness import ScriptedClient

NAME = "Nguyễn Văn An"
OTHER_NAME = "Trần Thị Bình"
ADDRESS = "25 Nguyễn Trãi, Quận 1"
PHONE = "0901234567"
NATIONAL_ID = "012345678901"
BANK = "123456789012"
SHARED_PHONE = "0988777666"

#: One turn carrying a name, a phone, a business fact and an address, written the way a
#: customer writes it: no colons, no diacritics on "ten", clauses split by semicolons.
TURN = (f"Anh ten {NAME}; so dien thoai {PHONE}; "
        f"anh muon may loc khong khi cho phong 25m2; giao den {ADDRESS}")
IDENTIFIERS = (PHONE, NATIONAL_ID, BANK, NAME, ADDRESS)


class _Fixture(unittest.IsolatedAsyncioTestCase):
    """A store, a runtime with a scripted provider, and the service that joins them."""

    REPLIES = ("Em đã ghi nhận ạ.",) * 6

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "chat.sqlite3"
        self.store = ChatStore(self.path)
        self.store.migrate()
        self.client = ScriptedClient(*self.REPLIES)
        self.runtime = AgentRuntime(self.client)
        self.chat = ChatService(self.store, self.runtime)
        # Registered first, so it runs last: on Windows a temporary directory cannot be
        # removed while any connection to the database inside it is still open.
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.store.close)

    async def _conversation(self, identifiers=None):
        created = await self.chat.create_conversation(
            channel="web_chat", call_date="2026-10-20", identifiers=identifiers or {})
        return created["conversation"]["id"]

    def _raw(self) -> str:
        """Every stored byte of the database, including the write-ahead log.

        The WAL matters: a checkpoint may not have run, and "not in the main file" is not
        the same claim as "not on disk".
        """
        blob = b""
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(self.path) + suffix)
            if candidate.exists():
                blob += candidate.read_bytes()
        return blob.decode("utf-8", "replace")

    def _rows(self, query, *parameters):
        connection = sqlite3.connect(str(self.path))
        connection.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in connection.execute(query, parameters).fetchall()]
        finally:
            connection.close()

    def _sent_to_provider(self) -> str:
        return json.dumps(self.client.histories + self.client.extractions, ensure_ascii=False)


class WritePathTests(_Fixture):
    """Cases 1, 2, 4, 6 and 12: what reaches disk, the provider, and a retry."""

    async def test_1_the_chat_database_holds_no_raw_identifier(self):
        cid = await self._conversation({"phone": PHONE})
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        await self.chat.send_message(
            cid, client_message_id="t2", content=f"CCCD: {NATIONAL_ID}; so tai khoan: {BANK}")
        blob = self._raw()
        for value in IDENTIFIERS:
            with self.subTest(value=value[:4]):
                self.assertNotIn(value, blob)
        # Not merely absent from the columns the service writes: absent from every row of
        # the three places this data used to be copied to.
        for row in self._rows("SELECT content, receipt FROM messages"):
            for value in IDENTIFIERS:
                self.assertNotIn(value, row["content"])
                self.assertNotIn(value, row["receipt"] or "")
        for row in self._rows("SELECT data FROM events"):
            for value in IDENTIFIERS:
                self.assertNotIn(value, row["data"])
        identifiers = self._rows("SELECT identifiers FROM conversations")[0]["identifiers"]
        self.assertNotIn(PHONE, identifiers)
        self.assertRegex(identifiers, r"\[\[PHONE_\d+\]\]")
        # And the ciphertext really is ciphertext.
        for row in self._rows("SELECT ciphertext FROM pii_tokens"):
            self.assertNotIn(PHONE.encode(), row["ciphertext"])

    async def test_2_the_provider_receives_tokens_not_identifiers(self):
        cid = await self._conversation({"phone": PHONE})
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        payload = self._sent_to_provider()
        self.assertNotEqual(payload, "[][]")
        for value in (PHONE, NAME, ADDRESS):
            with self.subTest(value=value[:4]):
                self.assertNotIn(value, payload)
        # The business fact is not PII and must survive, or the agent cannot sell.
        self.assertIn("25m2", payload)

    async def test_4_a_retry_of_the_same_message_is_never_a_conflict(self):
        cid = await self._conversation()
        first = await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        # Another turn mints more tokens in between, so a counter in RAM would number
        # the retry's tokens differently and the stored-content comparison would reject
        # an honest retry as a conflict.
        await self.chat.send_message(
            cid, client_message_id="t2", content=f"CCCD: {NATIONAL_ID}")
        again = await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        self.assertEqual(again["message"]["content"], first["message"]["content"])
        self.assertEqual(len(self._rows(
            "SELECT id FROM messages WHERE client_message_id='t1'")), 1)
        # A different body under the same id is still a conflict.
        with self.assertRaises(ChatError) as raised:
            await self.chat.send_message(cid, client_message_id="t1", content="khac hoan toan")
        self.assertEqual(raised.exception.code, "message_conflict")

    async def test_6_the_stored_turn_renders_back_for_a_human(self):
        cid = await self._conversation()
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        content = next(message["content"] for message in await self.chat.list_messages(cid)
                       if message["sender_type"] == "customer")
        self.assertIn(NAME, content)
        self.assertIn(ADDRESS, content)
        # Lời của chính khách hiện nguyên văn ở mọi bề mặt chat; số chỉ bị che khi
        # chính shop nhắc lại, ở dòng xem trước, brief và bộ nhớ.
        self.assertIn(PHONE, content)
        self.assertNotIn("[[", content)

    async def test_12_the_migration_helper_protects_rows_written_before_the_guard(self):
        cid = await self._conversation()
        # A legacy row: straight into the store, the way the service used to write it.
        self.store.begin_message(cid, client_message_id="legacy", content=TURN,
                                 sender_type="customer", sender_id=cid)
        self.assertIn(PHONE, self._rows("SELECT content FROM messages")[0]["content"])
        counts = self.store.protect_existing_rows()
        self.assertGreaterEqual(counts["messages"], 1)
        blob = self._raw()
        for value in (PHONE, ADDRESS):
            self.assertNotIn(value, blob)
        # Readable afterwards, and idempotent: a second pass changes nothing.
        content = next(message["content"] for message in await self.chat.list_messages(cid)
                       if message["sender_type"] == "customer")
        self.assertIn(ADDRESS, content)
        self.assertEqual(self.store.protect_existing_rows(),
                         {"messages": 0, "events": 0, "conversations": 0})


class VaultLifecycleTests(_Fixture):
    """Cases 3 and 5: the mapping outlives the session and the process."""

    async def test_3_a_restarted_process_reads_its_own_history(self):
        cid = await self._conversation({"phone": PHONE})
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        self.store.close()
        # A new process over the same files: new store, new runtime, no session state.
        reopened = ChatStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.migrate(), SUPPORTED_SCHEMA_VERSION)
        restarted = ChatService(reopened, AgentRuntime(ScriptedClient()))
        content = next(message["content"] for message in await restarted.list_messages(cid)
                       if message["sender_type"] == "customer")
        self.assertIn(NAME, content)
        self.assertIn(ADDRESS, content)
        # Lời của chính khách hiện nguyên văn ở mọi bề mặt chat; số chỉ bị che khi
        # chính shop nhắc lại, ở dòng xem trước, brief và bộ nhớ.
        self.assertIn(PHONE, content)
        self.assertEqual(reopened.reveal_identifiers(cid), {"phone": PHONE})

    async def test_5_clear_revokes_session_access_without_losing_the_mapping(self):
        cid = await self._conversation()
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        before = self._rows("SELECT token FROM pii_tokens")
        trust = self.runtime._trust[cid]
        self.assertTrue(trust.vault.backed())
        token = next(token for token, kind in trust.vault._kinds.items() if kind == "PHONE")

        trust.vault.clear()
        self.assertIsNone(trust.vault.resolve(token, "PHONE"),
                          "a speaker boundary must revoke this session's access")
        self.assertEqual(self._rows("SELECT token FROM pii_tokens"), before,
                         "and must not delete the stored mapping")
        # History still renders, because display reads the store, not the session.
        content = next(message["content"] for message in await self.chat.list_messages(cid)
                       if message["sender_type"] == "customer")
        self.assertIn(NAME, content)

        # retain() behaves the same way: narrower session access, same stored rows.
        trust.vault.retain(set())
        self.assertEqual(self._rows("SELECT token FROM pii_tokens"), before)

    async def test_a_wrong_key_fails_closed_and_never_shows_plaintext(self):
        cid = await self._conversation()
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        self.store.close()
        reopened = ChatStore(self.path)
        self.addCleanup(reopened.close)
        # Someone copied the database but not the key.
        import base64
        import os

        previous = os.environ.get(KEK_ENV)
        os.environ[KEK_ENV] = base64.b64encode(b"\x00" * 32).decode()
        try:
            content = next(
                message["content"]
                for message in await ChatService(
                    reopened, AgentRuntime(ScriptedClient())).list_messages(cid)
                if message["sender_type"] == "customer")
            self.assertNotIn(NAME, content)
            self.assertNotIn(PHONE, content)
            self.assertIn("[thông tin đã ẩn]", content)
            with self.assertRaises(VaultKeyError):
                reopened.vault_token(cid, PHONE, "PHONE")
        finally:
            if previous is None:
                os.environ.pop(KEK_ENV, None)
            else:
                os.environ[KEK_ENV] = previous

    async def test_rotation_rewraps_the_data_keys_and_keeps_the_values(self):
        import base64
        import os

        cid = await self._conversation()
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        self.store.close()
        key_file = Path(str(self.path) + ".kek")
        old_kek = key_file.read_text(encoding="utf-8").strip()
        previous = (os.environ.get(KEK_ENV), os.environ.get("PII_VAULT_KEK_VERSION"))
        os.environ[KEK_ENV] = base64.b64encode(os.urandom(32)).decode()
        os.environ["PII_VAULT_KEK_VERSION"] = "2"
        try:
            reopened = ChatStore(self.path)
            self.addCleanup(reopened.close)
            self.assertEqual(reopened.rotate_vault_keys(old_kek), 1)
            self.assertEqual(reopened.reveal_identifiers(cid), {})
            content = next(
                message["content"]
                for message in await ChatService(
                    reopened, AgentRuntime(ScriptedClient())).list_messages(cid)
                if message["sender_type"] == "customer")
            self.assertIn(NAME, content)
        finally:
            for name, value in zip((KEK_ENV, "PII_VAULT_KEK_VERSION"), previous):
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


class ScopeTests(_Fixture):
    """Cases 7 and 8: one subject's vault is not another's, and CRM still gets a number."""

    async def test_7_two_customers_on_one_phone_stay_separate(self):
        first = await self._conversation({"phone": SHARED_PHONE})
        second = await self._conversation({"phone": SHARED_PHONE})
        await self.chat.send_message(
            first, client_message_id="a", content=f"Toi ten {NAME}; giao den {ADDRESS}")
        await self.chat.send_message(
            second, client_message_id="b", content=f"Toi ten {OTHER_NAME}")

        # The same number under two subjects gets two tokens and two data keys.
        tokens = self._rows("SELECT subject_id, token FROM pii_tokens")
        self.assertEqual(len({row["subject_id"] for row in tokens}), 2)
        self.assertEqual(len({row["wrapped_dek"] for row in
                              self._rows("SELECT wrapped_dek FROM pii_subjects")}), 2)

        shown = next(message["content"] for message in await self.chat.list_messages(second)
                     if message["sender_type"] == "customer")
        self.assertIn(OTHER_NAME, shown)
        self.assertNotIn(NAME, shown)
        self.assertNotIn(ADDRESS, shown)
        # And a token minted for the first customer resolves to nothing in the second's
        # scope, whatever its number happens to be.
        borrowed = next(row["token"] for row in tokens if row["subject_id"] == first)
        self.assertIsNone(self.store.vault_value(second, borrowed, "NAME"))
        self.assertIsNone(self.store.vault_value(second, borrowed, "ADDR"))

    async def test_8_identity_and_crm_receive_the_real_number(self):
        cid = await self._conversation({"phone": PHONE})
        await self.chat.send_message(cid, client_message_id="t1", content=TURN)
        # What the runtime was handed for identity resolution, not what was stored.
        self.assertEqual(self.store.reveal_identifiers(cid), {"phone": PHONE})
        self.assertEqual(self.runtime._trust[cid].identifiers.get("phone"), PHONE)


class ErasureTests(_Fixture):
    """Cases 9 and 10: erase one customer, leave the other, and do not come back."""

    async def _resolved(self, customer_ref, name):
        cid = await self._conversation({"phone": PHONE})
        await self.chat.send_message(cid, client_message_id=f"{customer_ref}-1",
                                     content=f"Toi ten {name}; giao den {ADDRESS}")
        self.store.set_identity(cid, identity_status="resolved", customer_ref=customer_ref)
        return cid

    async def test_9_erasing_one_customer_leaves_the_other_intact(self):
        gone = await self._resolved("C001", NAME)
        kept = await self._resolved("C002", OTHER_NAME)
        detail = await self.chat.erase_customer("C001", "khách yêu cầu", verified_by="op-1")
        self.assertEqual(detail["state"], "verified_complete", detail)
        self.assertEqual(self._rows(
            "SELECT id FROM conversations WHERE id=?", gone), [])
        self.assertEqual(self._rows(
            "SELECT token FROM pii_tokens WHERE subject_id=?", gone), [])
        self.assertNotIn(NAME, self._raw())
        # The other customer is untouched and still readable.
        content = next(message["content"] for message in await self.chat.list_messages(kept)
                       if message["sender_type"] == "customer")
        self.assertIn(OTHER_NAME, content)

    async def test_10_erased_data_does_not_return_from_a_session_or_a_retry(self):
        cid = await self._resolved("C001", NAME)
        self.assertIn(cid, self.runtime._trust)
        await self.chat.erase_customer("C001", "khách yêu cầu", verified_by="op-1")
        # In-process state is gone, so a reply still in flight cannot write it back.
        self.assertNotIn(cid, self.runtime._trust)
        self.assertEqual(self.store.erasure_state("C001")["state"], "verified_complete")
        # A restored backup: the conversation row exists again, the tombstone does too,
        # and the write path refuses it.
        connection = sqlite3.connect(str(self.path))
        try:
            connection.execute(
                "INSERT INTO conversations(id,channel,call_date,identifiers,status,owner_type,"
                "assigned_staff_id,version,created_at,updated_at,identity_status,customer_ref) "
                "VALUES(?,'web_chat','2026-10-20','{}','active','agent',NULL,1,'a','a',"
                "'resolved','C001')", (cid,))
            connection.commit()
        finally:
            connection.close()
        with self.assertRaises(ChatError) as raised:
            self.store.begin_message(cid, client_message_id="after", content="xin chao",
                                     sender_type="customer", sender_id=cid)
        self.assertEqual(raised.exception.code, "customer_erased")


class LogTests(unittest.IsolatedAsyncioTestCase):
    """Case 1, the other half: a failed turn must not write PII into the log."""

    async def test_a_provider_failure_logs_no_identifier_and_no_secret(self):
        captured = []

        class Capture(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))

        handler = Capture()
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger = logging.getLogger("uvicorn.error")
        logger.addHandler(handler)
        previous = logger.level
        logger.setLevel(logging.DEBUG)
        try:
            runtime = AgentRuntime(
                ScriptedClient(RuntimeError(f"provider detail {PHONE} api-key-secret")))
            response = await runtime.run(AgentRequest(
                session_id="log-session", turn_id="t1", message="Chị muốn hỏi giá máy AirPure X.",
                channel="web_chat", call_date="2026-10-20", identifiers={}))
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous)
        self.assertEqual(response.status, "failed")
        blob = "\n".join(captured)
        self.assertNotIn(PHONE, blob)
        self.assertNotIn("api-key-secret", blob)
        # Still diagnosable: the type and the frames are there.
        self.assertIn("RuntimeError", blob)
        self.assertIn("frames=", blob)


class AudioPolicyTests(unittest.IsolatedAsyncioTestCase):
    """Case 11: a transcript is protected before anything else sees it, and never stored."""

    def test_a_spoken_number_is_normalised_then_tokenised(self):
        from ecommerce_callcenter_agent.perception.audio_text import protect_audio_text

        vault = PIIVault()
        spoken = "số của em là không chín tám hai ba bốn năm sáu bảy tám"
        protected = protect_audio_text(spoken, vault)
        self.assertRegex(protected, r"\[\[PHONE_\d+\]\]")
        self.assertNotIn("không chín tám hai ba", protected)
        restored = vault.render_customer(protected)
        self.assertRegex(restored, r"\*+\d{4}")

    def test_the_audio_pipeline_persists_nothing(self):
        import ecommerce_callcenter_agent.audio.service as service

        source = Path(service.__file__).read_text(encoding="utf-8")
        for written in ("ChatStore", "INSERT INTO", "open(", "write_text"):
            self.assertNotIn(written, source)


if __name__ == "__main__":
    unittest.main()
