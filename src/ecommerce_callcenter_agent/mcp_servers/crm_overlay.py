"""Customers outside the CRM seed.

A real deployment replaces this with the real CRM (design 5.4). Nothing here is written to a
file or a database; the id is a keyed hash of the phone, so a restarted server hands the same
caller the same id and the memory kept under that id in SQLite still matches.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
from copy import deepcopy

SALT_ENV = "CRM_OVERLAY_SALT"
#: Used only when no salt is configured; warned about once.
_DEFAULT_SALT = "ecca-dev-overlay"
_LOG = logging.getLogger(__name__)
_warned_default_salt = False


def customer_id_for(phone: str, salt: str | None = None) -> str:
    """A stable id for one phone. The phone itself never appears in the id."""
    global _warned_default_salt
    chosen = salt or os.environ.get(SALT_ENV)
    if not chosen:
        if not _warned_default_salt:
            _LOG.warning("%s is not set; overlay customer ids use the development salt", SALT_ENV)
            _warned_default_salt = True
        chosen = _DEFAULT_SALT
    digest = hmac.new(chosen.encode(), phone.strip().encode(), hashlib.sha256).hexdigest()
    return f"NEW-{digest[:10].upper()}"


class CrmOverlay:
    def __init__(self) -> None:
        self._records: dict[str, dict] = {}          # customer_id -> record

    def reset(self) -> None:
        self._records.clear()

    def snapshot(self) -> dict:
        return deepcopy(self._records)

    def restore(self, records: dict) -> None:
        self._records = records

    def find(self, phone: str | None = None, zalo_id: str | None = None,
             fb_id: str | None = None) -> list[dict]:
        """Copies of the records matching any given identifier (OR, like the BTC mock)."""
        return [deepcopy(record) for record in self._records.values()
                if (phone and record["phone"] == phone)
                or (zalo_id and record["zalo_id"] == zalo_id)
                or (fb_id and record["fb_id"] == fb_id)]

    def register(self, *, phone: str, channel: str, zalo_id: str | None = None,
                 fb_id: str | None = None, name: str | None = None,
                 honorific: str | None = None) -> dict:
        """Idempotent by phone. A second call returns the same record and fills in a missing
        zalo_id / fb_id. A channel id already owned by another record is refused.
        """
        phone = phone.strip()
        customer_id = customer_id_for(phone)
        for field, value in (("zalo_id", zalo_id), ("fb_id", fb_id)):
            if value and any(record[field] == value and record["customer_id"] != customer_id
                             for record in self._records.values()):
                raise ValueError("channel_id_taken")
        record = self._records.get(customer_id)
        if record is None:
            record = {"customer_id": customer_id, "phone": phone, "name": name,
                      "honorific": honorific, "zalo_id": None, "fb_id": None, "region": None,
                      "orders": [], "source": "overlay", "registered_channel": channel}
            self._records[customer_id] = record
        if zalo_id and not record["zalo_id"]:
            record["zalo_id"] = zalo_id
        if fb_id and not record["fb_id"]:
            record["fb_id"] = fb_id
        return deepcopy(record)
