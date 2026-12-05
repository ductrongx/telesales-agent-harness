"""Synchronous SQLite persistence for customer/staff chat."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from ecommerce_callcenter_agent.guardrails.crypto import VaultKeyError, seal, unseal
from ecommerce_callcenter_agent.guardrails.pii import (
    PIIVault, TOKEN, mask_verbatim_identifiers, protect_for_storage)
from .errors import ChatError

SUPPORTED_SCHEMA_VERSION = 10
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
#: Sender of the marker row a voice call writes when it connects: the agent's opening line
#: replies to it, so the opening keeps the same receipt/handoff bookkeeping as a customer turn.
CALL_OPENING_SENDER = "call_opening"
CALL_OPENING_CONTENT = "Cuộc gọi bắt đầu"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _dump(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _load(value):
    return json.loads(value)


def _limit(value, maximum):
    return min(max(int(value), 1), maximum)


class ChatStore:
    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        #: Built on first use: a store opened only to read chat never needs the key.
        self._vault_keys = None

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def _tx(self):
        """One write transaction, reentrant.

        A caller may protect a message and write it as a single unit; the write then
        asks for a transaction again. Joining the outer one keeps the two halves
        inseparable -- a mapping is never committed without the row that needs it.
        """
        if self._conn.in_transaction:
            yield
            return
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def schema_version(self):
        exists = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_schema_migrations'"
        ).fetchone()
        if not exists:
            return 0
        return self._conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM chat_schema_migrations"
        ).fetchone()[0]

    def migrate(self):
        current = self.schema_version()
        if current > SUPPORTED_SCHEMA_VERSION:
            raise ChatError("schema_too_new")
        migrations = []
        for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = int(migration.name.split("_", 1)[0])
            if current < version <= SUPPORTED_SCHEMA_VERSION:
                migrations.append((version, migration.read_text(encoding="utf-8")))
        for version, script in migrations:
            with self._tx():
                for statement in script.split(";"):
                    if statement.strip():
                        self._conn.execute(statement)
                self._conn.execute(
                    "INSERT INTO chat_schema_migrations(version, applied_at) VALUES(?, ?)",
                    (version, _now()),
                )
        return self.schema_version()

    def _conversation(self, row):
        if row is None:
            raise ChatError("conversation_not_found")
        result = dict(row)
        result["identifiers"] = _load(result["identifiers"])
        return result

    def _handoff(self, row):
        if row is None:
            raise ChatError("handoff_not_found")
        result = dict(row)
        result["brief_snapshot"] = _load(result["brief_snapshot"])
        return result

    @staticmethod
    def _callback(row):
        if row is None:
            raise ChatError("callback_not_found")
        return dict(row)

    #: Lịch hẹn còn phải gọi. "noanswer" vẫn là việc chưa xong, như hàng đợi handoff.
    CALLBACK_OPEN = ("scheduled", "noanswer")

    @staticmethod
    def _public_message(row):
        fields = (
            "id", "conversation_id", "sequence", "sender_type", "sender_id",
            "content", "client_message_id", "in_reply_to", "created_at",
        )
        return {field: row[field] for field in fields}

    @staticmethod
    def _event(row):
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "type": row["type"],
            "data": _load(row["data"]),
            "created_at": row["created_at"],
        }

    def _event_add(self, conversation_id, event_type, data):
        self._conn.execute(
            "INSERT INTO events(conversation_id,type,data,created_at) VALUES(?,?,?,?)",
            (conversation_id, event_type, _dump(data), _now()),
        )

    def add_event(self, conversation_id, event_type, data):
        """Append one event for the SSE feed, in its own transaction."""
        with self._tx():
            self._event_add(conversation_id, event_type, data)

    def create_conversation(self, *, channel, call_date, identifiers):
        conversation_id = str(uuid4())
        now = _now()
        with self._tx():
            self._conn.execute(
                "INSERT INTO conversations(id,channel,call_date,identifiers,status,owner_type,assigned_staff_id,version,created_at,updated_at) "
                "VALUES(?,?,?,'{}','active','agent',NULL,1,?,?)",
                (conversation_id, channel, call_date, now, now),
            )
            # The row first, then its tokens: the vault is scoped to this conversation,
            # so the subject has to exist before anything can be sealed against it.
            self._conn.execute(
                "UPDATE conversations SET identifiers=? WHERE id=?",
                (_dump(self.protect_identifiers(conversation_id, identifiers)), conversation_id),
            )
        return self.get_conversation(conversation_id)

    def get_conversation(self, conversation_id):
        return self._conversation(self._conn.execute(
            "SELECT * FROM conversations WHERE id=?", (conversation_id,)
        ).fetchone())


    def set_identity(self, conversation_id, *, identity_status, customer_ref, customer_name=None):
        allowed = {"unresolved", "not_found", "ambiguous", "resolved", "error"}
        valid_ref = isinstance(customer_ref, str) and bool(customer_ref.strip())
        if identity_status not in allowed or (
            not valid_ref if identity_status == "resolved" else customer_ref is not None
        ):
            raise ChatError("invalid_identity")
        with self._tx():
            current = self.get_conversation(conversation_id)
            if identity_status != "resolved":
                name_token = None
            elif isinstance(customer_name, str) and customer_name.strip():
                cleaned = customer_name.strip()
                name_token = cleaned if TOKEN.fullmatch(cleaned) else self.vault_token(
                    conversation_id, cleaned, "NAME")
            else:
                name_token = current.get("customer_name")
            self._conn.execute(
                "UPDATE conversations SET identity_status=?,customer_ref=?,customer_name=?,updated_at=? "
                "WHERE id=? AND (identity_status<>? OR customer_ref IS NOT ? OR customer_name IS NOT ?)",
                (identity_status, customer_ref, name_token, _now(), conversation_id,
                 identity_status, customer_ref, name_token),
            )
            self._conn.execute(
                "UPDATE pii_subjects SET customer_ref=? WHERE subject_id=?",
                (customer_ref, conversation_id))
        return self.get_conversation(conversation_id)

    def latest_handoff(self, conversation_id):
        self.get_conversation(conversation_id)
        row = self._conn.execute(
            "SELECT * FROM handoffs WHERE conversation_id=? ORDER BY cursor DESC LIMIT 1",
            (conversation_id,),
        ).fetchone()
        return None if row is None else self._handoff(row)

    def list_conversations(self, *, owner_type=None, status=None, staff_id=None,
                           before_id=None, limit=50):
        conditions, parameters = [], []
        if owner_type is not None:
            if owner_type not in ("agent", "queue", "staff"):
                raise ChatError("invalid_owner_type")
            conditions.append("c.owner_type=?")
            parameters.append(owner_type)
        if status is not None:
            if status not in ("active", "closed"):
                raise ChatError("invalid_conversation_status")
            conditions.append("c.status=?")
            parameters.append(status)
        if staff_id is not None:
            conditions.append("c.assigned_staff_id=?")
            parameters.append(staff_id)
        if before_id is not None:
            cursor = self._conn.execute(
                "SELECT created_at,id FROM conversations WHERE id=?", (before_id,)
            ).fetchone()
            if cursor is None:
                raise ChatError("conversation_not_found")
            conditions.append("(c.created_at<? OR (c.created_at=? AND c.id<?))")
            parameters.extend((cursor["created_at"], cursor["created_at"], cursor["id"]))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        parameters.append(_limit(limit, 100))
        rows = self._conn.execute(
            "SELECT c.*, h.status AS latest_handoff_status, h.id AS latest_handoff_id, "
            "h.brief_snapshot AS latest_handoff_brief, "
            "m.id AS last_message_id, m.conversation_id AS last_message_conversation_id, "
            "m.sequence AS last_message_sequence, m.sender_type AS last_message_sender_type, "
            "m.sender_id AS last_message_sender_id, m.content AS last_message_content, "
            "m.client_message_id AS last_message_client_message_id, "
            "m.in_reply_to AS last_message_in_reply_to, m.created_at AS last_message_created_at "
            "FROM conversations c "
            "LEFT JOIN messages m ON m.id=(SELECT lm.id FROM messages lm "
            "WHERE lm.conversation_id=c.id ORDER BY lm.sequence DESC LIMIT 1) "
            "LEFT JOIN handoffs h ON h.id=(SELECT lh.id FROM handoffs lh "
            "WHERE lh.conversation_id=c.id ORDER BY lh.cursor DESC LIMIT 1)" + where +
            " ORDER BY c.created_at DESC,c.id DESC LIMIT ?", parameters,
        ).fetchall()
        result = []
        for row in rows:
            item = self._conversation(row)
            item["last_message"] = None if row["last_message_id"] is None else {
                "id": row["last_message_id"],
                "conversation_id": row["last_message_conversation_id"],
                "sequence": row["last_message_sequence"],
                "sender_type": row["last_message_sender_type"],
                "sender_id": row["last_message_sender_id"],
                "content": row["last_message_content"],
                "client_message_id": row["last_message_client_message_id"],
                "in_reply_to": row["last_message_in_reply_to"],
                "created_at": row["last_message_created_at"],
            }
            item["handoff_status"] = row["latest_handoff_status"] or "none"
            item["handoff_id"] = row["latest_handoff_id"]
            if not item.get("customer_name") and row["latest_handoff_brief"]:
                brief = _load(row["latest_handoff_brief"])
                if isinstance(brief, dict) and isinstance(brief.get("customer_name"), str):
                    item["latest_handoff_customer_name"] = brief["customer_name"]
            result.append(item)
        return result

    def list_messages(self, conversation_id, *, after_sequence=0, limit=50, before_sequence=None, latest=False):
        self.get_conversation(conversation_id)
        cap = _limit(limit, 200)
        if before_sequence is not None:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND sequence>? AND sequence<? ORDER BY sequence DESC LIMIT ?",
                (conversation_id, after_sequence, before_sequence, cap),
            ).fetchall()
            rows.reverse()
        elif latest:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND sequence>? ORDER BY sequence DESC LIMIT ?",
                (conversation_id, after_sequence, cap),
            ).fetchall()
            rows.reverse()
        else:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND sequence>? ORDER BY sequence LIMIT ?",
                (conversation_id, after_sequence, cap),
            ).fetchall()
        return [self._public_message(row) for row in rows]

    def _receipt(self, row):
        if row["receipt"]:
            return _load(row["receipt"])
        return {
            "message": self._public_message(row),
            "agent_message": None,
            "status": row["processing_status"],
            "error": None,
        }

    def message_by_client_id(self, conversation_id, client_message_id):
        return self._conn.execute(
            "SELECT id FROM messages WHERE conversation_id=? AND client_message_id=?",
            (conversation_id, client_message_id)).fetchone()

    def begin_message(self, conversation_id, *, client_message_id, content, sender_type, sender_id, in_reply_to=None):
        # What is kept is never an ID or account number word for word; the agent still gets the
        # customer's own text (the caller holds it), and a retry compares like with like.
        content = mask_verbatim_identifiers(content)
        with self._tx():
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conversation_id,)
            ).fetchone()
            if conversation is None:
                raise ChatError("conversation_not_found")
            old = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND client_message_id=?",
                (conversation_id, client_message_id),
            ).fetchone()
            if old is not None:
                if (old["sender_type"], old["sender_id"], old["content"]) != (sender_type, sender_id, content):
                    raise ChatError("message_conflict")
                return {"is_new": False, "message": self._public_message(old), "receipt": self._receipt(old)}
            if self._erased(conversation["customer_ref"]):
                # A restored backup can bring the row back; the tombstone outlives it.
                raise ChatError("customer_erased")
            if conversation["status"] != "active":
                raise ChatError("conversation_closed")
            if sender_type == "customer":
                if sender_id != conversation_id:
                    raise ChatError("invalid_sender")
                status = {"agent": "processing", "queue": "queued", "staff": "staff_owned"}[conversation["owner_type"]]
            elif sender_type == "system" and sender_id == CALL_OPENING_SENDER:
                status = {"agent": "processing", "queue": "queued", "staff": "staff_owned"}[conversation["owner_type"]]
            elif sender_type == "staff":
                if not (conversation["owner_type"] == "staff" and conversation["assigned_staff_id"] == sender_id):
                    raise ChatError("staff_not_assigned")
                status = "completed"
            else:
                raise ChatError("invalid_sender")
            sequence = self._conn.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()[0]
            message_id = str(uuid4())
            now = _now()
            owner_version = conversation["version"] if status == "processing" else None
            self._conn.execute(
                "INSERT INTO messages(id,conversation_id,sequence,sender_type,sender_id,content,client_message_id,in_reply_to,created_at,receipt,processing_status,owner_version) "
                "VALUES(?,?,?,?,?,?,?,?,?,NULL,?,?)",
                (message_id, conversation_id, sequence, sender_type, sender_id, content, client_message_id, in_reply_to, now, status, owner_version),
            )
            row = self._conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
            receipt = self._receipt(row)
            if status != "processing":
                self._conn.execute("UPDATE messages SET receipt=? WHERE id=?", (_dump(receipt), message_id))
            self._conn.execute(
                "UPDATE conversations SET updated_at=? WHERE id=?",
                (now, conversation_id),
            )
            self._event_add(conversation_id, "message.created", {"message": self._public_message(row)})
            if status != "processing":
                self._event_add(conversation_id, "message.processed", {"message_id": message_id, "status": status})
            return {"is_new": True, "message": self._public_message(row), "receipt": receipt}

    def begin_call_opening(self, conversation_id, *, client_message_id):
        """Record that a voice call connected; the agent's opening line replies to this row."""
        return self.begin_message(
            conversation_id, client_message_id=client_message_id, content=CALL_OPENING_CONTENT,
            sender_type="system", sender_id=CALL_OPENING_SENDER)

    def finish_message(self, conversation_id, message_id, *, agent_text=None, error_code=None):
        with self._tx():
            row = self._conn.execute(
                "SELECT * FROM messages WHERE id=? AND conversation_id=?",
                (message_id, conversation_id),
            ).fetchone()
            if row is None:
                raise ChatError("message_not_found")
            if row["receipt"]:
                return _load(row["receipt"])
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conversation_id,)
            ).fetchone()
            status, agent_message, error = row["processing_status"], None, None
            if status == "processing":
                if conversation["status"] != "active":
                    status = "closed"
                elif conversation["owner_type"] == "staff":
                    status = "staff_owned"
                elif conversation["version"] != row["owner_version"]:
                    status = "queued"
                elif conversation["owner_type"] == "queue" and not self._conn.execute(
                    "SELECT 1 FROM handoffs WHERE conversation_id=? AND turn_id=? AND status IN ('queued','unknown')",
                    (conversation_id, row["client_message_id"]),
                ).fetchone():
                    # Only the transfer's originating turn may acknowledge a queued handoff.
                    status = "queued"
                elif error_code:
                    status = "failed"
                    error = {"code": error_code, "message": "The message could not be processed."}
                elif agent_text is not None:
                    sequence = self._conn.execute(
                        "SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?",
                        (conversation_id,),
                    ).fetchone()[0]
                    agent_id, now = str(uuid4()), _now()
                    self._conn.execute(
                        "INSERT INTO messages(id,conversation_id,sequence,sender_type,sender_id,content,in_reply_to,created_at,processing_status) "
                        "VALUES(?,?,?,'agent','agent',?,?,?,'completed')",
                        (agent_id, conversation_id, sequence, agent_text, message_id, now),
                    )
                    agent_message = self._public_message(self._conn.execute(
                        "SELECT * FROM messages WHERE id=?", (agent_id,)
                    ).fetchone())
                    self._event_add(conversation_id, "message.created", {"message": agent_message})
                    status = "completed"
                else:
                    status = "failed"
                    error = {"code": "empty_response", "message": "The message could not be processed."}
            now = _now()
            self._conn.execute(
                "UPDATE conversations SET updated_at=? WHERE id=?",
                (now, conversation_id),
            )
            receipt = {"message": self._public_message(row), "agent_message": agent_message,
                       "status": status, "error": error}
            self._conn.execute(
                "UPDATE messages SET processing_status=?,receipt=? WHERE id=?",
                (status, _dump(receipt), message_id),
            )
            self._event_add(conversation_id, "message.processed", {"message_id": message_id, "status": status})
            return receipt

    def start_handoff(self, conversation_id, *, turn_id, call_id, brief, provider):
        with self._tx():
            old = self._conn.execute(
                "SELECT * FROM handoffs WHERE conversation_id=? AND turn_id=? AND call_id=?",
                (conversation_id, turn_id, call_id),
            ).fetchone()
            if old is not None:
                return self._handoff(old)
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conversation_id,)
            ).fetchone()
            if conversation is None:
                raise ChatError("conversation_not_found")
            if conversation["status"] == "active" and conversation["owner_type"] != "agent":
                raise ChatError("handoff_pending")
            if conversation["status"] == "closed":
                # The external tool already ran; retain its actual call result locally.
                pass
            else:
                pending = self._conn.execute(
                    "SELECT 1 FROM handoffs WHERE conversation_id=? AND status IN ('submitting','queued','unknown','accepted')",
                    (conversation_id,),
                ).fetchone()
                if pending:
                    raise ChatError("handoff_pending")
            cursor = self._conn.execute("INSERT INTO handoff_cursors DEFAULT VALUES").lastrowid
            handoff_id, now = str(uuid4()), _now()
            initial_status = "closed" if conversation["status"] == "closed" else "submitting"
            self._conn.execute(
                "INSERT INTO handoffs(id,conversation_id,turn_id,call_id,provider,external_ticket_id,provider_status,status,brief_snapshot,assigned_staff_id,error_code,created_at,updated_at,cursor) "
                "VALUES(?,?,?,?,?,NULL,'submitting',?,?,NULL,NULL,?,?,?)",
                (handoff_id, conversation_id, turn_id, call_id, provider, initial_status, _dump(brief), now, now, cursor),
            )
            return self._handoff(self._conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone())

    def settle_handoff(self, handoff_id, *, status, external_ticket_id=None, error_code=None):
        if status not in ("queued", "failed", "unknown"):
            raise ChatError("invalid_handoff_status")
        with self._tx():
            handoff = self._conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if handoff is None:
                raise ChatError("handoff_not_found")
            if status == "queued" and (
                    not isinstance(external_ticket_id, str) or not external_ticket_id.strip()):
                raise ChatError("invalid_handoff")
            if handoff["status"] not in ("submitting", "closed") or handoff["provider_status"] != "submitting":
                return self._handoff(handoff)
            now = _now()
            local_status = "closed" if handoff["status"] == "closed" else status
            self._conn.execute(
                "UPDATE handoffs SET status=?,provider_status=?,external_ticket_id=?,error_code=?,updated_at=? WHERE id=?",
                (local_status, status, external_ticket_id, error_code, now, handoff_id),
            )
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (handoff["conversation_id"],)
            ).fetchone()
            if status in ("queued", "unknown") and conversation["status"] == "active" and conversation["owner_type"] == "agent":
                version = conversation["version"] + 1
                self._conn.execute(
                    "UPDATE conversations SET owner_type='queue',version=?,updated_at=? WHERE id=?",
                    (version, now, handoff["conversation_id"]),
                )
                self._conn.execute(
                    "UPDATE messages SET owner_version=? WHERE conversation_id=? AND client_message_id=? AND processing_status='processing'",
                    (version, handoff["conversation_id"], handoff["turn_id"]),
                )
            self._event_add(handoff["conversation_id"], "handoff." + status, {"handoff_id": handoff_id, "status": status})
            return self._handoff(self._conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone())

    def get_handoff(self, handoff_id):
        return self._handoff(self._conn.execute(
            "SELECT * FROM handoffs WHERE id=?", (handoff_id,)
        ).fetchone())

    def list_handoffs(self, *, staff_id=None, status="queued", after=0, limit=50):
        if status not in ("queued", "unknown", "accepted", "all"):
            raise ChatError("invalid_handoff_status")
        parameters = [after]
        if status == "all":
            condition = "status IN ('queued','unknown')"
            if staff_id is not None:
                condition += " OR (status='accepted' AND assigned_staff_id=?)"
                parameters.insert(0, staff_id)
            else:
                condition += " OR status='accepted'"
        elif status in ("queued", "unknown"):
            condition = "status=?"
            parameters.insert(0, status)
        else:
            condition = "status='accepted'"
            if staff_id is not None:
                condition += " AND assigned_staff_id=?"
                parameters.insert(0, staff_id)
        parameters.append(_limit(limit, 200))
        rows = self._conn.execute(
            f"SELECT * FROM handoffs WHERE ({condition}) AND cursor>? ORDER BY cursor LIMIT ?",
            parameters,
        ).fetchall()
        return [self._handoff(row) for row in rows]

    def accept_handoff(self, handoff_id, *, staff_id):
        with self._tx():
            handoff = self._conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if handoff is None:
                raise ChatError("handoff_not_found")
            if handoff["status"] == "accepted":
                if handoff["assigned_staff_id"] != staff_id:
                    raise ChatError("handoff_already_assigned")
                return self._handoff(handoff)
            if handoff["status"] not in ("queued", "unknown"):
                raise ChatError("handoff_conflict")
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (handoff["conversation_id"],)
            ).fetchone()
            if conversation["status"] != "active":
                raise ChatError("conversation_closed")
            now, version = _now(), conversation["version"] + 1
            self._conn.execute(
                "UPDATE handoffs SET status='accepted',assigned_staff_id=?,updated_at=? WHERE id=?",
                (staff_id, now, handoff_id),
            )
            self._conn.execute(
                "UPDATE conversations SET owner_type='staff',assigned_staff_id=?,version=?,updated_at=? WHERE id=?",
                (staff_id, version, now, handoff["conversation_id"]),
            )
            if conversation["channel"] != "hotline":
                self.set_conversation_mode(handoff["conversation_id"], "copilot")
            self._event_add(handoff["conversation_id"], "handoff.accepted", {"handoff_id": handoff_id, "status": "accepted"})
            return self._handoff(self._conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone())

    def close_conversation(self, conversation_id):
        with self._tx():
            conversation = self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conversation_id,)
            ).fetchone()
            if conversation is None:
                raise ChatError("conversation_not_found")
            if conversation["status"] != "closed":
                now = _now()
                self._conn.execute(
                    "UPDATE conversations SET status='closed',version=version+1,updated_at=? WHERE id=?",
                    (now, conversation_id),
                )
                self._conn.execute(
                    "UPDATE handoffs SET status='closed',updated_at=? WHERE conversation_id=? AND status IN ('submitting','queued','unknown','accepted')",
                    (now, conversation_id),
                )
                self._event_add(conversation_id, "conversation.closed", {})
            return self._conversation(self._conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conversation_id,)
            ).fetchone())

    def list_events(self, conversation_id, *, after_id=0, limit=100):
        self.get_conversation(conversation_id)
        rows = self._conn.execute(
            "SELECT * FROM events WHERE conversation_id=? AND id>? ORDER BY id LIMIT ?",
            (conversation_id, after_id, _limit(limit, 500)),
        ).fetchall()
        return [self._event(row) for row in rows]

    def list_callback_events(self, *, after_id=0, limit=100):
        """Committed callback changes across conversations, without message content."""
        rows = self._conn.execute(
            "SELECT * FROM events WHERE type IN ('callback.scheduled','callback.updated') "
            "AND id>? ORDER BY id LIMIT ?", (after_id, _limit(limit, 500)),
        ).fetchall()
        return [self._event(row) for row in rows]

    def latest_handoff_change(self, *, after_id: int = 0) -> int | None:
        """Cursor only. Staff reload the queue after committed changes."""
        return self._conn.execute(
            "SELECT MAX(id) FROM events WHERE id>? AND type IN "
            "('handoff.queued','handoff.unknown','handoff.accepted','handoff.failed',"
            "'conversation.closed','address_request.updated')",
            (after_id,),
        ).fetchone()[0]

    def recover_interrupted(self):
        with self._tx():
            now = _now()
            messages = self._conn.execute(
                "SELECT * FROM messages WHERE processing_status='processing'"
            ).fetchall()
            affected = set()
            for row in messages:
                receipt = {
                    "message": self._public_message(row),
                    "agent_message": None,
                    "status": "interrupted",
                    "error": {"code": "turn_interrupted", "message": "The message was interrupted."},
                }
                self._conn.execute(
                    "UPDATE messages SET processing_status='interrupted',receipt=? WHERE id=?",
                    (_dump(receipt), row["id"]),
                )
                self._event_add(row["conversation_id"], "message.processed", {"message_id": row["id"], "status": "interrupted"})
                affected.add(row["conversation_id"])
            for conversation_id in affected:
                conversation = self._conn.execute(
                    "SELECT * FROM conversations WHERE id=?", (conversation_id,)
                ).fetchone()
                if conversation["status"] == "active" and conversation["owner_type"] == "agent":
                    self._conn.execute(
                        "UPDATE conversations SET owner_type='queue',version=version+1,updated_at=? WHERE id=?",
                        (now, conversation_id),
                    )
                    self._event_add(conversation_id, "conversation.recovery_required", {"status": "queue"})
            handoffs = self._conn.execute(
                "SELECT * FROM handoffs WHERE status='submitting'"
            ).fetchall()
            for handoff in handoffs:
                self._conn.execute(
                    "UPDATE handoffs SET status='unknown',provider_status='unknown',updated_at=? WHERE id=?",
                    (now, handoff["id"]),
                )
                conversation = self._conn.execute(
                    "SELECT * FROM conversations WHERE id=?", (handoff["conversation_id"],)
                ).fetchone()
                if conversation["status"] == "active" and conversation["owner_type"] == "agent":
                    self._conn.execute(
                        "UPDATE conversations SET owner_type='queue',version=version+1,updated_at=? WHERE id=?",
                        (now, handoff["conversation_id"]),
                    )
                self._event_add(handoff["conversation_id"], "handoff.unknown", {"handoff_id": handoff["id"], "status": "unknown"})
    # ---------------------------------------------------------------- PII vault
    # One mapping per subject (a conversation), kept encrypted beside the rows it
    # explains. The point is not secrecy from the service -- it is that a stolen
    # chat.sqlite3 is not a stolen customer list, and that a restarted process can
    # still show a human what the customer actually said.

    @property
    def _keys(self):
        if self._vault_keys is None:
            from ecommerce_callcenter_agent.guardrails.crypto import VaultKeys

            self._vault_keys = VaultKeys(
                key_file=None if self.path == ":memory:" else Path(self.path + ".kek"))
        return self._vault_keys

    @contextmanager
    def transaction(self):
        """The store's write transaction, for callers outside this class."""
        with self._tx():
            yield

    def _subject_dek(self, subject_id, *, create):
        row = self._conn.execute(
            "SELECT wrapped_dek, key_version FROM pii_subjects WHERE subject_id=?",
            (subject_id,)).fetchone()
        if row is not None:
            return self._keys.unwrap(row["wrapped_dek"], row["key_version"])
        if not create:
            return None
        dek = self._keys.new_dek()
        reference = self._conn.execute(
            "SELECT customer_ref FROM conversations WHERE id=?", (subject_id,)).fetchone()
        self._conn.execute(
            "INSERT INTO pii_subjects(subject_id,customer_ref,wrapped_dek,key_version,next_id,created_at) "
            "VALUES(?,?,?,?,1,?)",
            (subject_id, reference["customer_ref"] if reference else None,
             self._keys.wrap(dek), self._keys.version, _now()),
        )
        return dek

    def vault_token(self, subject_id, value, kind):
        """The stable token this subject uses for ``value``, minting and sealing it once.

        Stability is what keeps a retry honest: the same turn sent twice tokenises to
        the same text, so the idempotency check compares like with like. It comes from
        the keyed lookup, which is an equality index over values nobody can read.
        """
        with self.transaction():
            dek = self._subject_dek(subject_id, create=True)
            lookup = self._keys.lookup(subject_id, value, kind)
            row = self._conn.execute(
                "SELECT token FROM pii_tokens WHERE subject_id=? AND lookup=?",
                (subject_id, lookup)).fetchone()
            if row is not None:
                return row["token"]
            number = self._conn.execute(
                "SELECT next_id FROM pii_subjects WHERE subject_id=?",
                (subject_id,)).fetchone()["next_id"]
            token = f"[[{kind}_{number}]]"
            self._conn.execute(
                "INSERT INTO pii_tokens(subject_id,token,kind,lookup,ciphertext,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (subject_id, token, kind, lookup,
                 seal(dek, value, subject_id=subject_id, token=token, kind=kind), _now()),
            )
            self._conn.execute(
                "UPDATE pii_subjects SET next_id=next_id+1 WHERE subject_id=?", (subject_id,))
            return token

    def vault_value(self, subject_id, token, kind):
        """What ``token`` stands for in this subject's scope, or ``None``.

        Fails closed on purpose: a missing row, another subject's token or a key that
        does not open this subject all read as "nothing here", and the display layer
        turns that into "[thông tin đã ẩn]" rather than guessing.
        """
        row = self._conn.execute(
            "SELECT ciphertext FROM pii_tokens WHERE subject_id=? AND token=? AND kind=?",
            (subject_id, token, kind)).fetchone()
        if row is None:
            return None
        try:
            dek = self._subject_dek(subject_id, create=False)
            if dek is None:
                return None
            return unseal(dek, row["ciphertext"], subject_id=subject_id, token=token, kind=kind)
        except VaultKeyError:
            return None

    def vault(self, subject_id):
        """A vault backed by this store, scoped to one conversation."""
        return PIIVault().bind(self, subject_id)

    def protect(self, subject_id, text):
        """``(text with this subject's tokens in place of PII, the vault that did it)``."""
        vault = self.vault(subject_id)
        return protect_for_storage(vault, text), vault

    def _reprotect(self, subject_id, text):
        """Protect a row already on disk, keeping any token it already carries.

        Unlike a fresh customer message, stored text may legitimately hold this
        subject's tokens; hiding them would destroy a mapping that still resolves.
        """
        return self.vault(subject_id).redact(str(text))

    def protect_identifiers(self, subject_id, identifiers):
        """Channel identifiers as they may be stored: the value replaced by its token."""
        kinds = {"phone": "PHONE", "zalo_id": "ZALO", "fb_id": "FB"}
        return {key: (self.vault_token(subject_id, value, kinds[key])
                      if key in kinds and value else value)
                for key, value in (identifiers or {}).items()}

    def reveal_identifiers(self, conversation_id):
        """The real identifiers of a conversation, for identity resolution and CRM.

        The agent is handed the number it must actually look up; what is written down
        stays tokenised. Values this subject cannot resolve are dropped, never guessed.
        """
        vault = self.vault(conversation_id)
        revealed = {}
        for key, value in (self.get_conversation(conversation_id)["identifiers"] or {}).items():
            text = str(value)
            if not TOKEN.fullmatch(text):
                revealed[key] = value
                continue
            real = vault.resolve(text, text[2:].split("_", 1)[0])
            if real is not None:
                revealed[key] = real
        return revealed

    def protect_existing_rows(self):
        """Tokenise rows written before the guard existed. Idempotent, one pass.

        For a database carried over from an earlier build: the same protection the write
        path applies now, applied once to what is already there. A row that holds no raw
        value is left untouched, so running it twice changes nothing.
        """
        counts = {"messages": 0, "events": 0, "conversations": 0}
        with self._tx():
            for row in self._conn.execute(
                    "SELECT id, conversation_id, content, receipt FROM messages").fetchall():
                safe = self._reprotect(row["conversation_id"], row["content"])
                receipt = row["receipt"]
                safe_receipt = receipt
                if receipt:
                    safe_receipt = self._reprotect(row["conversation_id"], receipt)
                if safe == row["content"] and safe_receipt == receipt:
                    continue
                self._conn.execute("UPDATE messages SET content=?,receipt=? WHERE id=?",
                                   (safe, safe_receipt, row["id"]))
                counts["messages"] += 1
            for row in self._conn.execute(
                    "SELECT id, conversation_id, data FROM events").fetchall():
                safe = self._reprotect(row["conversation_id"], row["data"])
                if safe == row["data"]:
                    continue
                self._conn.execute("UPDATE events SET data=? WHERE id=?", (safe, row["id"]))
                counts["events"] += 1
            for row in self._conn.execute(
                    "SELECT id, identifiers FROM conversations").fetchall():
                identifiers = _load(row["identifiers"])
                protected = self.protect_identifiers(row["id"], identifiers)
                if protected == identifiers:
                    continue
                self._conn.execute("UPDATE conversations SET identifiers=? WHERE id=?",
                                   (_dump(protected), row["id"]))
                counts["conversations"] += 1
        if any(counts.values()):
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._conn.execute("VACUUM")
        return counts

    def rotate_vault_keys(self, previous_kek):
        """Rewrap every data key under the KEK this process now holds. Returns the count.

        Only the wrapping changes: the values stay sealed under their own data keys, so
        a rotation never decrypts a customer's details to move them.
        """
        import base64

        old = base64.b64decode(previous_kek, validate=True)
        rotated = 0
        with self._tx():
            for row in self._conn.execute(
                    "SELECT subject_id, wrapped_dek, key_version FROM pii_subjects").fetchall():
                if row["key_version"] == self._keys.version:
                    continue
                self._conn.execute(
                    "UPDATE pii_subjects SET wrapped_dek=?,key_version=? WHERE subject_id=?",
                    (self._keys.rewrap(row["wrapped_dek"], row["key_version"], kek=old),
                     self._keys.version, row["subject_id"]),
                )
                rotated += 1
        return rotated

    # ------------------------------------------------------------- customer erasure

    # ---------------------------------------------------------------- lịch hẹn gọi lại

    def record_callback(self, conversation_id, *, turn_id, callback_at, moved_from=None,
                        move_reason=None, note="", external_callback_id=None, source="agent",
                        replaces_external_id=None, additional=False, target_id=None,
                        expected_at=None, customer_ref=None, phone_token=None):
        """Ghi lịch hẹn Agent vừa chốt. Gọi lại với cùng dữ liệu trả về đúng hàng cũ.

        Một hội thoại có **một** lịch đang mở, trừ khi khách nói rõ muốn thêm một cuộc nữa.
        Bất biến đó nằm ở đây chứ không ở lớp nhận diện ý khách, vì lớp kia có thể đọc sai:
        khi khách nói "thôi 8 giờ ngày 2/1 gọi chị nha", giờ đó nhập nhằng (08:00 hay 20:00)
        nên không nhận ra được đây là đổi lịch, và sổ lịch từng có hai cuộc cùng chờ gọi —
        một cuộc khách đã bỏ. Ở tầng này thì không đoán ý nữa mà nhìn dữ liệu: đã có đúng
        một lịch đang mở và khách vừa chốt một giờ khác thì đó là lịch cần dời.

        Ba chỉ mục/kiểm tra làm việc chống trùng: cùng (hội thoại, lượt, thời điểm) là một
        lần retry; cùng (hội thoại, thời điểm) khi hàng cũ còn mở là đặt lại chính giờ đó;
        và một giờ khác khi đã có lịch mở là một lần dời, không phải một việc mới.
        """
        with self._tx():
            if customer_ref is not None:
                self._check_callback_customer(conversation_id, customer_ref)
            if phone_token is not None and (customer_ref is None or not TOKEN.fullmatch(phone_token)
                                            or not self.vault_value(conversation_id, phone_token, "PHONE")):
                raise ChatError("invalid_callback_state")
            existing = self._conn.execute(
                "SELECT * FROM callbacks WHERE conversation_id=? AND turn_id=? AND callback_at=?",
                (conversation_id, turn_id, callback_at),
            ).fetchone()
            if existing is not None:
                if customer_ref is not None and existing["customer_ref"] != customer_ref:
                    raise ChatError("callback_change_unidentified")
                return self._callback(existing)
            open_rows = self._conn.execute(
                "SELECT * FROM callbacks WHERE conversation_id=? "
                f"AND status IN {self.CALLBACK_OPEN} ORDER BY cursor",
                (conversation_id,)).fetchall()
            if customer_ref is not None:
                if any(row["customer_ref"] != customer_ref and row["callback_at"] == callback_at
                       for row in open_rows):
                    raise ChatError("callback_already_scheduled")
                open_rows = [row for row in open_rows if row["customer_ref"] == customer_ref]
            open_same_moment = next(
                (row for row in open_rows if row["callback_at"] == callback_at), None)
            if target_id:
                target = next((row for row in open_rows if row["id"] == target_id), None)
                if target is None or target["callback_at"] != expected_at:
                    raise ChatError("callback_change_unidentified")
                if open_same_moment is not None:
                    if open_same_moment["id"] != target_id:
                        raise ChatError("callback_already_scheduled")
                    return self._callback(target)
                return self._move_callback(self._callback(target), callback_at,
                                           turn_id=turn_id, move_reason=move_reason,
                                           external_callback_id=external_callback_id, phone_token=phone_token)
            if open_same_moment is not None:
                return self._callback(open_same_moment)
            if replaces_external_id:
                if len(open_rows) != 1 or open_rows[0]["external_callback_id"] != replaces_external_id:
                    raise ChatError("callback_change_unidentified")
                return self._move_callback(self._callback(open_rows[0]), callback_at,
                                           turn_id=turn_id, move_reason=move_reason,
                                           external_callback_id=external_callback_id)
            if open_rows and not additional:
                # Khách chốt một giờ khác mà hệ thống chưa nhận ra là đổi lịch. Với đúng một
                # lịch đang mở thì không có gì phải đoán. Với nhiều lịch thì có đoán cũng
                # sai: dừng lại để người làm rõ, thay vì cập nhật nhầm cuộc hẹn.
                if customer_ref is not None or len(open_rows) != 1:
                    raise ChatError("callback_change_unidentified")
                return self._move_callback(self._callback(open_rows[0]), callback_at,
                                           turn_id=turn_id, move_reason=move_reason,
                                           external_callback_id=external_callback_id)
            conversation = self.get_conversation(conversation_id)
            protected, _ = self.protect(conversation_id, note or "")
            cursor = self._conn.execute("INSERT INTO callback_cursors DEFAULT VALUES").lastrowid
            callback_id, now = str(uuid4()), _now()
            self._conn.execute(
                "INSERT INTO callbacks(id,conversation_id,turn_id,external_callback_id,callback_at,"
                "moved_from,move_reason,note,status,attempts,outcome,assigned_staff_id,source,"
                "created_at,updated_at,cursor,customer_ref,phone_token) "
                "VALUES(?,?,?,?,?,?,?,?,'scheduled',0,NULL,NULL,?,?,?,?,?,?)",
                (callback_id, conversation_id, turn_id, external_callback_id, callback_at,
                 moved_from, move_reason, protected, source, now, now, cursor,
                 customer_ref or conversation["customer_ref"], phone_token),
            )
            row = self._conn.execute("SELECT * FROM callbacks WHERE id=?", (callback_id,)).fetchone()
            callback = self._callback(row)
            # Cùng kênh sự kiện với message.created: giao diện đang mở sẽ tự tải lại.
            self._event_add(conversation_id, "callback.scheduled", {
                "callback": {key: callback[key] for key in
                             ("id", "conversation_id", "callback_at", "moved_from", "status")}})
            return callback

    def _move_callback(self, old, callback_at, *, turn_id, move_reason, external_callback_id, phone_token=None):
        """Dời đúng hàng đang mở sang giờ mới: giữ nguyên id, ghi lại giờ khách đã hẹn.

        Dùng lại ``resolve_callback(outcome="rescheduled")`` nên luật giờ gọi, sự kiện
        ``callback.updated`` và dấu thời gian đều đi qua đúng một đường như khi nhân viên
        dời lịch trên giao diện.
        """
        from ecommerce_callcenter_agent.callback_rules import shift_into_hours

        actual, _, reasons = shift_into_hours(callback_at)
        self.resolve_callback(old["id"], outcome="rescheduled", callback_at=actual,
                              move_reason=move_reason or "; ".join(reasons) or "Khách đổi lịch")
        # Lượt và mã của nhà cung cấp là của lần đổi này; id nội bộ không đổi để mọi
        # tham chiếu đang có vẫn trỏ đúng cuộc hẹn.
        self._conn.execute(
            "UPDATE callbacks SET turn_id=?,external_callback_id=?,phone_token=COALESCE(?,phone_token) WHERE id=?",
            (turn_id, external_callback_id, phone_token, old["id"]))
        return self.get_callback(old["id"])

    def get_callback(self, callback_id):
        return self._callback(self._conn.execute(
            "SELECT * FROM callbacks WHERE id=?", (callback_id,)).fetchone())

    def _check_callback_customer(self, conversation_id, customer_ref):
        conversation = self.get_conversation(conversation_id)
        if (conversation["identity_status"] != "resolved"
                or conversation["customer_ref"] != customer_ref or self._erased(customer_ref)):
            raise ChatError("callback_change_unidentified")

    def open_callbacks(self, conversation_id, customer_ref):
        conversation = self.get_conversation(conversation_id)
        if conversation["customer_ref"] != customer_ref or self._erased(customer_ref):
            return []
        return [dict(row) for row in self._conn.execute(
            "SELECT id, callback_at FROM callbacks WHERE conversation_id=? AND customer_ref=? "
            f"AND status IN {self.CALLBACK_OPEN} ORDER BY cursor", (conversation_id, customer_ref))]

    def cancel_customer_callback(self, conversation_id, *, customer_ref, target_id, expected_at):
        with self._tx():
            self._check_callback_customer(conversation_id, customer_ref)
            current = self.get_callback(target_id)
            if (current["conversation_id"] != conversation_id or current["customer_ref"] != customer_ref
                    or current["callback_at"] != expected_at):
                raise ChatError("callback_change_unidentified")
            if current["status"] == "cancelled":
                return current
            if current["status"] not in self.CALLBACK_OPEN:
                raise ChatError("callback_change_unidentified")
            return self.resolve_callback(target_id, outcome="cancelled")

    # ------------------------------------------------------------ C.6 copilot
    # Side tables, created on first use: the versioned chat schema is unchanged.

    def _copilot_tables(self, *, create=True):
        exists = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='copilot_modes'").fetchone()
        if exists or not create:
            return bool(exists)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS copilot_modes (conversation_id TEXT PRIMARY KEY, "
            "mode TEXT NOT NULL, updated_at TEXT NOT NULL)")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS copilot_feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL, author TEXT, data TEXT NOT NULL, "
            "created_at TEXT NOT NULL)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS copilot_feedback_conversation "
            "ON copilot_feedback(conversation_id, id)")
        return True

    def conversation_mode(self, conversation_id):
        self.get_conversation(conversation_id)
        if not self._copilot_tables(create=False):
            return "auto"
        row = self._conn.execute("SELECT mode FROM copilot_modes WHERE conversation_id=?",
                                 (conversation_id,)).fetchone()
        return row["mode"] if row is not None else "auto"

    def set_conversation_mode(self, conversation_id, mode):
        if mode not in ("auto", "copilot"):
            raise ChatError("invalid_mode")
        with self._tx():
            self.get_conversation(conversation_id)
            self._copilot_tables()
            self._conn.execute(
                "INSERT INTO copilot_modes(conversation_id,mode,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(conversation_id) DO UPDATE SET mode=excluded.mode,updated_at=excluded.updated_at",
                (conversation_id, mode, _now()))
        return mode

    def set_staff_copilot_mode(self, conversation_id, staff_id, mode):
        with self._tx():
            current = self.get_conversation(conversation_id)
            if current["status"] != "active":
                raise ChatError("conversation_closed")
            if current["owner_type"] != "staff" or current["assigned_staff_id"] != staff_id:
                raise ChatError("staff_not_assigned")
            if self.conversation_mode(conversation_id) == mode:
                return False
            self.set_conversation_mode(conversation_id, mode)
            self._conn.execute(
                "UPDATE conversations SET version=version+1,updated_at=? WHERE id=?",
                (_now(), conversation_id))
            self.invalidate_copilot(conversation_id)
            return True

    def invalidate_copilot(self, conversation_id):
        self._conn.execute(
            "UPDATE copilot_turns SET status='superseded',revision=revision+1 "
            "WHERE conversation_id=? AND status IN ('queued','drafting','ready','awaiting_approval')",
            (conversation_id,))

    # ------------------------------------------------------------ address change requests

    def record_address_request(self, conversation_id, *, turn_id, order_id, address, provider_request_id=None):
        """An address change the agent filed (order_update/update_address): waits for staff."""
        address = self.protect(conversation_id, address)[0]
        with self._tx():
            inserted = self._conn.execute(
                "INSERT OR IGNORE INTO address_requests(id,conversation_id,turn_id,order_id,address,created_at,"
                "provider_request_id) VALUES(?,?,?,?,?,?,?)",
                (str(uuid4()), conversation_id, turn_id, order_id, address, _now(), provider_request_id))
            row = self._conn.execute(
                "SELECT * FROM address_requests WHERE conversation_id=? AND turn_id=? AND order_id=?",
                (conversation_id, turn_id, order_id)).fetchone()
            if inserted.rowcount:
                self._event_add(conversation_id, "address_request.updated", {"id": row["id"]})
            return dict(row)

    def list_address_requests(self, *, status="pending", limit=100):
        rows = self._conn.execute(
            "SELECT r.*, c.channel, c.customer_name, c.identifiers FROM address_requests r "
            "JOIN conversations c ON c.id=r.conversation_id "
            "WHERE (?='all' OR r.status=?) ORDER BY r.created_at DESC LIMIT ?",
            (status, status, limit)).fetchall()
        return [{**dict(row), "identifiers": _load(row["identifiers"])} for row in rows]

    def get_address_request(self, request_id):
        row = self._conn.execute("SELECT * FROM address_requests WHERE id=?", (request_id,)).fetchone()
        if row is None:
            raise ChatError("address_request_not_found")
        return dict(row)

    def claim_address_application(self, request_id):
        """Keep the request pending while its retryable provider operation executes."""
        with self._tx():
            current = self.get_address_request(request_id)
            if current["status"] == "rejected":
                raise ChatError("address_request_decided")
            if current["status"] == "pending" and current["apply_started_at"] is None:
                self._conn.execute("UPDATE address_requests SET apply_started_at=? WHERE id=?", (_now(), request_id))
            return current

    def clear_failed_address_application(self, request_id):
        with self._tx():
            self._conn.execute("UPDATE address_requests SET apply_started_at=NULL WHERE id=? AND status='pending'",
                               (request_id,))

    def decide_address_request(self, request_id, *, approve, staff_id, note=None, notice=None, provider_applied=False):
        """Confirm or reject once; the customer gets ``notice`` as a shop message if the chat is open."""
        with self._tx():
            current = self.get_address_request(request_id)
            if approve and provider_applied and current["status"] == "confirmed":
                return current
            if current["status"] != "pending":
                raise ChatError("address_request_decided")
            if approve and not provider_applied:
                raise ChatError("address_application_required")
            if not approve and current["apply_started_at"] is not None:
                raise ChatError("address_application_pending")
            self._conn.execute(
                "UPDATE address_requests SET status=?,staff_id=?,note=?,decided_at=? WHERE id=?",
                ("confirmed" if approve else "rejected", staff_id, note, _now(), request_id))
            cid = current["conversation_id"]
            conversation = self._conn.execute("SELECT status FROM conversations WHERE id=?", (cid,)).fetchone()
            if notice and conversation is not None and conversation["status"] == "active":
                sequence = self._conn.execute(
                    "SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?", (cid,)).fetchone()[0]
                message_id, now = str(uuid4()), _now()
                content = self.protect(cid, notice)[0]
                self._conn.execute(
                    "INSERT INTO messages(id,conversation_id,sequence,sender_type,sender_id,content,client_message_id,"
                    "in_reply_to,created_at,receipt,processing_status,owner_version) "
                    "VALUES(?,?,?,'system','shop',?,?,NULL,?,NULL,'completed',NULL)",
                    (message_id, cid, sequence, content, f"address-{request_id}", now))
                row = self._conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
                self._conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, cid))
                self._event_add(cid, "message.created", {"message": self._public_message(row)})
            self._event_add(cid, "address_request.updated", {"id": request_id})
            return self.get_address_request(request_id)

    def enqueue_copilot(self, conversation_id, message, owner_version):
        self.invalidate_copilot(conversation_id)
        self._conn.execute(
            "INSERT INTO copilot_turns(conversation_id,message_id,source_sequence,owner_version,status) "
            "VALUES(?,?,?,?,'queued')",
            (conversation_id, message["id"], message["sequence"], owner_version))

    def copilot_turn(self, conversation_id, message_id=None):
        row = self._conn.execute(
            "SELECT * FROM copilot_turns WHERE conversation_id=? AND (? IS NULL OR message_id=?) "
            "ORDER BY source_sequence DESC LIMIT 1", (conversation_id, message_id, message_id)).fetchone()
        if row is None:
            return None
        return {**dict(row), "payload": _load(row["payload"])}

    def copilot_source(self, message_id):
        return self._public_message(self._conn.execute(
            "SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())

    def advance_copilot(self, turn, status, payload):
        with self._tx():
            return self._conn.execute(
                "UPDATE copilot_turns SET status=?,payload=?,revision=revision+1 "
                "WHERE message_id=? AND status=? AND revision=?",
                (status, _dump(payload), turn["message_id"], turn["status"], turn["revision"]),
            ).rowcount == 1

    def recover_copilot(self):
        with self._tx():
            # An undecided first proposal can be freshly drafted, requiring a new approval.
            # A resume may already have written outside SQLite, so never replay it.
            self._conn.execute("UPDATE copilot_turns SET status='queued',revision=revision+1 "
                               "WHERE status='drafting' OR (status='awaiting_approval' "
                               "AND COALESCE(json_array_length(payload, '$.action_log'), 0)=0)")
            self._conn.execute("UPDATE copilot_turns SET status='interrupted',revision=revision+1 "
                               "WHERE status IN ('resuming','awaiting_approval')")

    def queued_copilot_conversations(self):
        return [row[0] for row in self._conn.execute(
            "SELECT DISTINCT conversation_id FROM copilot_turns WHERE status='queued'")]

    def record_copilot_feedback(self, conversation_id, *, turn_id, author, data):
        with self._tx():
            self._copilot_tables()
            self._conn.execute(
                "INSERT INTO copilot_feedback(conversation_id,turn_id,author,data,created_at) "
                "VALUES(?,?,?,?,?)", (conversation_id, turn_id, author, _dump(data), _now()))

    def list_copilot_feedback(self, conversation_id=None, *, limit=200):
        if not self._copilot_tables(create=False):
            return []
        cap = _limit(limit, 1000)
        if conversation_id is None:
            rows = self._conn.execute(
                "SELECT * FROM copilot_feedback ORDER BY id DESC LIMIT ?", (cap,)).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM copilot_feedback WHERE conversation_id=? ORDER BY id LIMIT ?",
                (conversation_id, cap)).fetchall()
        return [{"conversation_id": row["conversation_id"], "turn_id": row["turn_id"],
                 "author": row["author"], "created_at": row["created_at"], **_load(row["data"])}
                for row in rows]

    def has_open_callback(self, conversation_id):
        return self._conn.execute(
            f"SELECT 1 FROM callbacks WHERE conversation_id=? AND status IN {self.CALLBACK_OPEN} LIMIT 1",
            (conversation_id,),
        ).fetchone() is not None

    def list_callbacks(self, *, status="open", after=0, limit=50, conversation_id=None):
        if status not in ("open", "scheduled", "noanswer", "done", "cancelled", "all"):
            raise ChatError("invalid_callback_status")
        parameters = []
        if status == "all":
            condition = "1=1"
        elif status == "open":
            condition = f"status IN {self.CALLBACK_OPEN}"
        else:
            condition, parameters = "status=?", [status]
        if conversation_id is not None:
            condition += " AND conversation_id=?"
            parameters.append(conversation_id)
        parameters.append(after)
        parameters.append(_limit(limit, 200))
        rows = self._conn.execute(
            f"SELECT * FROM callbacks WHERE ({condition}) AND cursor>? "
            "ORDER BY callback_at, cursor LIMIT ?", parameters).fetchall()
        return [self._callback(row) for row in rows]

    def resolve_callback(self, callback_id, *, outcome, staff_id=None, callback_at=None,
                         moved_from=None, move_reason=None, note=None):
        """Nhân viên đã làm gì với cuộc hẹn này.

        Bốn kết cục, mỗi cái là một UPDATE trên đúng một hàng: đã gọi xong, không nghe máy
        (đếm thêm một lần gọi, việc vẫn còn), hủy, và dời sang giờ khác (giờ mới đã được
        luật giờ gọi chuẩn hóa trước khi tới đây).
        """
        if outcome not in ("done", "noanswer", "cancelled", "rescheduled"):
            raise ChatError("invalid_callback_outcome")
        with self._tx():
            current = self.get_callback(callback_id)
            if current["status"] in ("done", "cancelled"):
                raise ChatError("callback_already_resolved")
            conversation_id = current["conversation_id"]
            protected = None
            if note is not None and str(note).strip():
                protected, _ = self.protect(conversation_id, str(note))
            if outcome == "rescheduled":
                if not callback_at:
                    raise ChatError("callback_time_required")
                clash = self._conn.execute(
                    "SELECT 1 FROM callbacks WHERE conversation_id=? AND callback_at=? AND id<>? "
                    f"AND status IN {self.CALLBACK_OPEN}",
                    (conversation_id, callback_at, callback_id)).fetchone()
                if clash is not None:
                    raise ChatError("callback_already_scheduled")
                self._conn.execute(
                    "UPDATE callbacks SET callback_at=?,moved_from=?,move_reason=?,status='scheduled',"
                    "assigned_staff_id=COALESCE(?,assigned_staff_id),outcome=COALESCE(?,outcome),"
                    "updated_at=? WHERE id=?",
                    (callback_at, moved_from or current["callback_at"], move_reason,
                     staff_id, protected, _now(), callback_id))
            elif outcome == "noanswer":
                self._conn.execute(
                    "UPDATE callbacks SET status='noanswer',attempts=attempts+1,"
                    "assigned_staff_id=COALESCE(?,assigned_staff_id),outcome=COALESCE(?,outcome),"
                    "updated_at=? WHERE id=?",
                    (staff_id, protected, _now(), callback_id))
            else:
                self._conn.execute(
                    "UPDATE callbacks SET status=?,assigned_staff_id=COALESCE(?,assigned_staff_id),"
                    "outcome=COALESCE(?,outcome),updated_at=? WHERE id=?",
                    (outcome, staff_id, protected, _now(), callback_id))
            callback = self.get_callback(callback_id)
            self._event_add(conversation_id, "callback.updated", {
                "callback": {key: callback[key] for key in
                             ("id", "conversation_id", "callback_at", "status", "attempts")}})
            return callback

    def erasure_state(self, customer_ref):
        row = self._conn.execute(
            "SELECT * FROM pii_erasures WHERE customer_ref=?", (customer_ref,)).fetchone()
        return dict(row) if row is not None else None

    def _erased(self, customer_ref):
        return customer_ref is not None and self._conn.execute(
            "SELECT 1 FROM pii_erasures WHERE customer_ref=?", (customer_ref,)).fetchone() is not None

    def erase_customer(self, customer_ref, reason, *, verified_by):
        """Delete one customer's conversations and their vault, and record that it happened.

        The tombstone is written first and kept afterwards: it is what makes the deletion
        stick if a backup is restored over these files, because the write path refuses a
        conversation whose customer has been erased.
        """
        started = _now()
        with self._tx():
            conversations = [row["id"] for row in self._conn.execute(
                "SELECT id FROM conversations WHERE customer_ref=?", (customer_ref,)).fetchall()]
            self._conn.execute(
                "INSERT INTO pii_erasures(customer_ref,reason,state,detail,started_at,completed_at) "
                "VALUES(?,?,'blocked',?,?,NULL) ON CONFLICT(customer_ref) DO UPDATE SET "
                "reason=excluded.reason,state='blocked',detail=excluded.detail,started_at=excluded.started_at,"
                "completed_at=NULL",
                (customer_ref, reason, _dump({"verified_by": verified_by,
                                              "conversations": conversations}), started),
            )
            for conversation_id in conversations:
                self._conn.execute("DELETE FROM events WHERE conversation_id=?", (conversation_id,))
                if self._copilot_tables(create=False):
                    self._conn.execute("DELETE FROM copilot_feedback WHERE conversation_id=?", (conversation_id,))
                    self._conn.execute("DELETE FROM copilot_modes WHERE conversation_id=?", (conversation_id,))
                self._conn.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
                self._conn.execute("DELETE FROM handoffs WHERE conversation_id=?", (conversation_id,))
                # Lịch hẹn gọi lại cũng là dữ liệu của khách này: lý do hẹn do Agent ghi, và
                # bản thân việc "sẽ gọi lại số này". Khóa ngoại tới conversations cũng buộc
                # phải xóa trước, nếu không cả lần xóa thất bại.
                self._conn.execute("DELETE FROM callbacks WHERE conversation_id=?", (conversation_id,))
                self._conn.execute("DELETE FROM pii_tokens WHERE subject_id=?", (conversation_id,))
                self._conn.execute("DELETE FROM pii_subjects WHERE subject_id=?", (conversation_id,))
                self._conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
            self._conn.execute(
                "DELETE FROM events WHERE type IN ('callback.scheduled','callback.updated') "
                "AND json_extract(data, '$.callback.id') IN (SELECT id FROM callbacks WHERE customer_ref=?)",
                (customer_ref,))
            self._conn.execute("DELETE FROM callbacks WHERE customer_ref=?", (customer_ref,))
            self._conn.execute("DELETE FROM pii_tokens WHERE subject_id IN "
                               "(SELECT subject_id FROM pii_subjects WHERE customer_ref=?)",
                               (customer_ref,))
            self._conn.execute("DELETE FROM pii_subjects WHERE customer_ref=?", (customer_ref,))
            placeholders = ",".join("?" * len(conversations)) or "NULL"
            remaining = self._conn.execute(
                "SELECT (SELECT COUNT(*) FROM conversations WHERE customer_ref=?) + "
                "(SELECT COUNT(*) FROM pii_subjects WHERE customer_ref=?) + "
                # Một hàng callbacks còn sót sẽ trỏ tới hội thoại vừa bị xóa, nên đếm theo
                # chính danh sách hội thoại của khách: xác minh xóa phải thấy nó.
                f"(SELECT COUNT(*) FROM callbacks WHERE customer_ref=? OR conversation_id IN ({placeholders})) "
                "AS left_over",
                (customer_ref, customer_ref, customer_ref, *conversations)).fetchone()["left_over"]
            detail = {"verified_by": verified_by, "conversations": conversations,
                      "remaining": remaining}
            state = "verified_complete" if remaining == 0 else "blocked"
            self._conn.execute(
                "UPDATE pii_erasures SET state=?,detail=?,completed_at=? WHERE customer_ref=?",
                (state, _dump(detail), _now() if state == "verified_complete" else None,
                 customer_ref),
            )
        self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._conn.execute("VACUUM")
        return {"customer_ref": customer_ref, "state": state, "reason": reason, **detail}
