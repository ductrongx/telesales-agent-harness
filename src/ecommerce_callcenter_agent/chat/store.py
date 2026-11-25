"""Synchronous SQLite persistence for customer/staff chat."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from ecommerce_callcenter_agent.guardrails.pii import mask_verbatim_identifiers
from .errors import ChatError

SUPPORTED_SCHEMA_VERSION = 2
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

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def _tx(self):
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
            if version > current:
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
                "VALUES(?,?,?,?,'active','agent',NULL,1,?,?)",
                (conversation_id, channel, call_date, _dump(identifiers), now, now),
            )
        return self.get_conversation(conversation_id)

    def get_conversation(self, conversation_id):
        return self._conversation(self._conn.execute(
            "SELECT * FROM conversations WHERE id=?", (conversation_id,)
        ).fetchone())


    def set_identity(self, conversation_id, *, identity_status, customer_ref):
        allowed = {"unresolved", "not_found", "ambiguous", "resolved", "error"}
        valid_ref = isinstance(customer_ref, str) and bool(customer_ref.strip())
        if identity_status not in allowed or (
            not valid_ref if identity_status == "resolved" else customer_ref is not None
        ):
            raise ChatError("invalid_identity")
        with self._tx():
            self.get_conversation(conversation_id)
            self._conn.execute(
                "UPDATE conversations SET identity_status=?,customer_ref=?,updated_at=? "
                "WHERE id=? AND (identity_status<>? OR customer_ref IS NOT ?)",
                (identity_status, customer_ref, _now(), conversation_id, identity_status, customer_ref),
            )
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
            result.append(item)
        return result

    def list_messages(self, conversation_id, *, after_sequence=0, limit=50, before_sequence=None):
        self.get_conversation(conversation_id)
        cap = _limit(limit, 200)
        if before_sequence is None:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND sequence>? ORDER BY sequence LIMIT ?",
                (conversation_id, after_sequence, cap),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? AND sequence>? AND sequence<? ORDER BY sequence DESC LIMIT ?",
                (conversation_id, after_sequence, before_sequence, cap),
            ).fetchall()
            rows.reverse()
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

    def begin_message(self, conversation_id, *, client_message_id, content, sender_type, sender_id):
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
                "VALUES(?,?,?,?,?,?,?,NULL,?,NULL,?,?)",
                (message_id, conversation_id, sequence, sender_type, sender_id, content, client_message_id, now, status, owner_version),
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
