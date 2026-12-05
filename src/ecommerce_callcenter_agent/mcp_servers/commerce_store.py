"""Durable state for the local commerce adapter, independent of chat and eval fixtures."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import RLock

from ecommerce_callcenter_agent.guardrails.crypto import VaultKeys, seal, unseal

DB_ENV = "COMMERCE_DB_PATH"
_STATE = ("_ORDERS", "_CALLBACKS", "_TICKETS", "_ONCE_USED", "_ADDRESS_OVERRIDES")


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class CommerceStore:
    """Serialize reference-engine mutations and commit their receipts in the same transaction.

    A single DB is shared by the local commerce workers. The reference engine still owns
    catalog, pricing and policy logic. A deployment with an OMS can provide its own MCP
    server implementing the same mutation/receipt contract.
    """

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            self.keys = VaultKeys(key_file=path.with_suffix(path.suffix + ".kek"))
            db.execute("""CREATE TABLE IF NOT EXISTS commerce_key (
                id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT NOT NULL, wrapped BLOB NOT NULL
            )""")
            key = db.execute("SELECT version, wrapped FROM commerce_key WHERE id=1").fetchone()
            if key:
                self._dek = self.keys.unwrap(key[1], key[0])
            else:
                self._dek = self.keys.new_dek()
                db.execute("INSERT INTO commerce_key VALUES (1, ?, ?)", (self.keys.version, self.keys.wrap(self._dek)))
            db.execute("CREATE TABLE IF NOT EXISTS commerce_state (name TEXT PRIMARY KEY, payload BLOB NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS commerce_receipts (
                operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result BLOB NOT NULL
            )""")

    def _seal(self, kind: str, key: str, payload: str) -> bytes:
        return seal(self._dek, payload, subject_id="commerce", token=key, kind=kind)

    def _unseal(self, kind: str, key: str, payload: bytes) -> str:
        return unseal(self._dek, payload, subject_id="commerce", token=key, kind=kind)

    def execute(self, engine, overlay, operation, *, write=False, key=None, request=None):
        with self._lock, closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            stored = {name: self._unseal("state", name, payload)
                      for name, payload in db.execute("SELECT name, payload FROM commerce_state")}
            for name in _STATE:
                value = json.loads(stored[name]) if name in stored else (
                    [] if name in {"_CALLBACKS", "_TICKETS", "_ONCE_USED"} else {}
                )
                setattr(engine, name, {tuple(item) for item in value} if name == "_ONCE_USED" else value)
            overlay.restore(json.loads(stored["overlay"]) if "overlay" in stored else {})
            if key is not None:
                fingerprint = self.keys.lookup("commerce", _json(request), "operation")
                receipt = db.execute(
                    "SELECT fingerprint, result FROM commerce_receipts WHERE operation_id=?", (key,)
                ).fetchone()
                if receipt is not None:
                    if receipt[0] != fingerprint:
                        return {"error": "idempotency_conflict"}
                    return json.loads(self._unseal("receipt", key, receipt[1]))
            result = operation()
            if write and not result.get("error"):
                changed = {name: getattr(engine, name) for name in _STATE}
                changed["_ONCE_USED"] = sorted(changed["_ONCE_USED"])
                changed["overlay"] = overlay.snapshot()
                for name, value in changed.items():
                    payload = _json(value)
                    if stored.get(name) != payload:
                        db.execute("INSERT OR REPLACE INTO commerce_state VALUES (?, ?)",
                                   (name, self._seal("state", name, payload)))
                if key is not None:
                    db.execute("INSERT INTO commerce_receipts VALUES (?, ?, ?)",
                               (key, fingerprint, self._seal("receipt", key, _json(result))))
            return result
