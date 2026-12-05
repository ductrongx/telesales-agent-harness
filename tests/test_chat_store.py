import tempfile
import threading
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.chat import ChatError, ChatStore


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "chat.sqlite"
        self.store = ChatStore(self.path)
        self.store.migrate()
        self.conv = self.store.create_conversation(
            channel="web", call_date="2026-01-01", identifiers={"phone": "private"}
        )

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_restart_and_receipt_idempotency_conflict(self):
        first = self.store.begin_message(
            self.conv["id"], client_message_id="m1", content="hello",
            sender_type="customer", sender_id=self.conv["id"],
        )
        self.store.finish_message(self.conv["id"], first["message"]["id"], agent_text="reply")
        self.store.close()
        self.store = ChatStore(self.path)
        self.store.migrate()
        replay = self.store.begin_message(
            self.conv["id"], client_message_id="m1", content="hello",
            sender_type="customer", sender_id=self.conv["id"],
        )
        self.assertFalse(replay["is_new"])
        self.assertEqual(replay["receipt"]["agent_message"]["content"], "reply")
        with self.assertRaises(ChatError) as error:
            self.store.begin_message(
                self.conv["id"], client_message_id="m1", content="different",
                sender_type="customer", sender_id=self.conv["id"],
            )
        self.assertEqual(error.exception.code, "message_conflict")

    def test_two_connections_claim_once(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def send():
            connection = ChatStore(self.path)
            try:
                barrier.wait()
                result = connection.begin_message(
                    self.conv["id"], client_message_id="same", content="x",
                    sender_type="customer", sender_id=self.conv["id"],
                )
                results.append(result["is_new"])
            except Exception as error:
                errors.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=send) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(results), [False, True])

    def test_queued_handoff_turn_settles_without_stale_reply(self):
        incoming = self.store.begin_message(
            self.conv["id"], client_message_id="turn", content="help",
            sender_type="customer", sender_id=self.conv["id"],
        )
        handoff = self.store.start_handoff(
            self.conv["id"], turn_id="turn", call_id="call",
            brief={"summary": "safe"}, provider="provider",
        )
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="opaque")
        receipt = self.store.finish_message(
            self.conv["id"], incoming["message"]["id"], agent_text="handoff acknowledgement"
        )
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["agent_message"]["content"], "handoff acknowledgement")
        self.assertEqual(self.store.get_conversation(self.conv["id"])["owner_type"], "queue")

    def test_competing_staff_assignments_across_connections(self):
        handoff = self.store.start_handoff(
            self.conv["id"], turn_id="turn", call_id="call", brief={"summary": "safe"}, provider="test")
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="ticket")
        barrier = threading.Barrier(2)
        results, errors = [], []

        def accept(staff):
            connection = ChatStore(self.path)
            try:
                barrier.wait(timeout=5)
                results.append(connection.accept_handoff(handoff["id"], staff_id=staff)["assigned_staff_id"])
            except ChatError as error:
                errors.append(error.code)
            except Exception as error:
                errors.append(type(error).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=accept, args=(staff,)) for staff in ("staff-a", "staff-b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(len(results), 1)
        self.assertEqual(errors, ["handoff_already_assigned"])
        stored = self.store.get_handoff(handoff["id"])
        conversation = self.store.get_conversation(self.conv["id"])
        self.assertEqual((stored["status"], stored["provider_status"], stored["assigned_staff_id"]),
                         ("accepted", "queued", results[0]))
        self.assertEqual((conversation["owner_type"], conversation["assigned_staff_id"]), ("staff", results[0]))

    def test_staff_assignment_and_stale_ai(self):
        incoming = self.store.begin_message(
            self.conv["id"], client_message_id="turn", content="help",
            sender_type="customer", sender_id=self.conv["id"],
        )
        handoff = self.store.start_handoff(
            self.conv["id"], turn_id="turn", call_id="call",
            brief={"summary": "safe"}, provider="provider",
        )
        queued = self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="opaque")
        self.store.accept_handoff(queued["id"], staff_id="staff-a")
        receipt = self.store.finish_message(
            self.conv["id"], incoming["message"]["id"], agent_text="stale answer"
        )
        self.assertIsNone(receipt["agent_message"])
        self.assertEqual(receipt["status"], "staff_owned")
        with self.assertRaises(ChatError):
            self.store.begin_message(
                self.conv["id"], client_message_id="staff", content="x",
                sender_type="staff", sender_id="staff-b",
            )
        self.assertFalse(any(
            event["data"].get("message", {}).get("content") == "stale answer"
            for event in self.store.list_events(self.conv["id"])
        ))

    def test_close_racing_handoff_preserves_actual_provider_result(self):
        handoff = self.store.start_handoff(
            self.conv["id"], turn_id="turn", call_id="call",
            brief={"summary": "safe"}, provider="provider",
        )
        self.store.close_conversation(self.conv["id"])
        settled = self.store.settle_handoff(
            handoff["id"], status="queued", external_ticket_id="ticket-real"
        )
        self.assertEqual(settled["provider_status"], "queued")
        self.assertEqual(settled["external_ticket_id"], "ticket-real")
        self.assertEqual(settled["status"], "closed")
        self.assertEqual(self.store.get_conversation(self.conv["id"])["status"], "closed")

    def test_interrupted_turn_not_retried_and_recovery_queues_conversation(self):
        incoming = self.store.begin_message(
            self.conv["id"], client_message_id="turn", content="hello",
            sender_type="customer", sender_id=self.conv["id"],
        )
        self.store.close()
        self.store = ChatStore(self.path)
        self.store.migrate()
        self.store.recover_interrupted()
        replay = self.store.begin_message(
            self.conv["id"], client_message_id="turn", content="hello",
            sender_type="customer", sender_id=self.conv["id"],
        )
        self.assertEqual(replay["receipt"]["status"], "interrupted")
        self.assertIsNone(replay["receipt"]["agent_message"])
        self.assertEqual(self.store.get_conversation(self.conv["id"])["owner_type"], "queue")
        types = [event["type"] for event in self.store.list_events(self.conv["id"])]
        self.assertIn("conversation.recovery_required", types)

    def test_close_rejects_new_messages_and_is_idempotent(self):
        self.store.close_conversation(self.conv["id"])
        self.store.close_conversation(self.conv["id"])
        with self.assertRaises(ChatError) as error:
            self.store.begin_message(
                self.conv["id"], client_message_id="new", content="hello",
                sender_type="customer", sender_id=self.conv["id"],
            )
        self.assertEqual(error.exception.code, "conversation_closed")

    def test_identity_binding_and_monitor_keyset(self):
        self.store.set_identity(
            self.conv["id"], identity_status="resolved", customer_ref="customer-1"
        )
        changed = self.store.set_identity(
            self.conv["id"], identity_status="ambiguous", customer_ref=None
        )
        self.assertEqual(changed["identity_status"], "ambiguous")
        self.assertIsNone(changed["customer_ref"])
        incoming = self.store.begin_message(
            self.conv["id"], client_message_id="monitor-turn", content="hello",
            sender_type="customer", sender_id=self.conv["id"],
        )
        self.store.finish_message(
            self.conv["id"], incoming["message"]["id"], agent_text="reply"
        )
        extra = self.store.create_conversation(
            channel="web", call_date="2026-01-02", identifiers={}
        )
        first = self.store.list_conversations(limit=1)
        second = self.store.list_conversations(before_id=first[0]["id"])
        self.assertEqual(first[0]["id"], extra["id"])
        self.assertEqual(second[0]["id"], self.conv["id"])
        self.assertEqual(second[0]["last_message"]["content"], "reply")
        self.assertEqual(second[0]["identity_status"], "ambiguous")

    def test_v1_database_migrates_with_default_identity(self):
        self.store.close()
        self.path.unlink()
        connection = __import__("sqlite3").connect(self.path)
        script = (Path(__file__).parents[1] / "src/ecommerce_callcenter_agent/chat/migrations/001_initial.sql").read_text()
        connection.executescript(script)
        connection.execute(
            "INSERT INTO chat_schema_migrations VALUES(1,'2026-01-01')"
        )
        connection.execute(
            "INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?,?)",
            ("kept", "web", "2026-01-01", "{}", "active", "agent", None, 1, "a", "a"),
        )
        connection.execute(
            "INSERT INTO messages(id,conversation_id,sequence,sender_type,sender_id,content,created_at,processing_status) "
            "VALUES('kept-message','kept',1,'customer','kept','preserved history','a','completed')"
        )
        connection.commit()
        connection.close()
        self.store = ChatStore(self.path)
        self.assertEqual(self.store.migrate(), 10)
        migrated = self.store.get_conversation("kept")
        self.assertEqual(migrated["identity_status"], "unresolved")
        self.assertIsNone(migrated["customer_ref"])
        self.assertIsNone(migrated["customer_name"])
        self.assertEqual(self.store.list_messages("kept")[0]["content"], "preserved history")

    def test_hotline_service_projection_masks_phone_and_includes_resolved_name(self):
        from types import SimpleNamespace
        from ecommerce_callcenter_agent.chat.service import ChatService

        service = ChatService(self.store, SimpleNamespace())
        raw_conv = self.store.create_conversation(
            channel="hotline", call_date="2026-11-28", identifiers={"phone": "0901234567"})
        conv = service._public(raw_conv)
        self.assertNotIn("identifiers", conv)
        self.assertEqual(conv["phone"], "******4567")
        self.assertIsNone(conv["customer_name"])

        self.store.set_identity(
            conv["id"], identity_status="resolved", customer_ref="KH-99", customer_name="Nguyễn An")
        rows = self.store.list_conversations()
        matched = next(row for row in rows if row["id"] == conv["id"])
        shown = service._display_identity(matched)
        self.assertEqual(shown["phone"], "******4567")
        self.assertEqual(shown["customer_name"], "Nguyễn An")
        self.assertNotIn("0901234567", str(shown))
