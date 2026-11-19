"""Trusted, deterministic projection of masked perception entities."""
from __future__ import annotations

import re
from collections.abc import Iterable

from ecommerce_callcenter_agent.agent.contracts import Entity
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, TOKEN

_TOKEN = re.compile(TOKEN)

# Only explicitly typed fields may restore vault values; opaque CRM refs are not names.
_TYPED_NAMES = {
    "phone_ref": ("phone", {"PHONE"}), "phone": ("phone", {"PHONE"}),
    "phone_number": ("phone", {"PHONE"}), "sdt": ("phone", {"PHONE"}),
    "address_ref": ("address", {"ADDR", "ADDRESS"}),
    "address": ("address", {"ADDR", "ADDRESS"}),
    "shipping_address": ("address", {"ADDR", "ADDRESS"}),
    "delivery_address": ("address", {"ADDR", "ADDRESS"}),
    "shipping_address_ref": ("address", {"ADDR", "ADDRESS"}),
    "delivery_address_ref": ("address", {"ADDR", "ADDRESS"}),
    "name_ref": ("customer_name", {"NAME"}), "name": ("customer_name", {"NAME"}),
    "customer_name": ("customer_name", {"NAME"}),
    "customer_name_ref": ("customer_name", {"NAME"}),
    "email_ref": ("email", {"EMAIL"}), "email": ("email", {"EMAIL"}),
    "zalo_id_ref": ("zalo_id", {"ZALO"}), "zalo_id": ("zalo_id", {"ZALO"}),
    "zalo": ("zalo_id", {"ZALO"}),
    "fb_id_ref": ("fb_id", {"FB"}), "fb_id": ("fb_id", {"FB"}),
    "facebook_id": ("fb_id", {"FB"}),
    "national_id_ref": ("national_id", {"ID"}),
    "bank_account_ref": ("bank_account", {"BANK"}),
}


def project_entities(entities: Iterable[Entity], vault: PIIVault) -> dict[str, object]:
    """Restore correctly typed private tokens and aggregate in stable input order."""
    grouped: dict[str, list[object]] = {}
    for entity in entities:
        name, value = entity.name, entity.value
        if name == "price_quoted_vnd":
            name = "price_vnd"
        typed = _TYPED_NAMES.get(name)
        if typed:
            name, kinds = typed
            if not isinstance(value, str):
                continue
            matches = list(_TOKEN.finditer(value))
            if not matches:
                continue
            pieces: list[str] = []
            start = 0
            valid = True
            for match in matches:
                token = match.group()
                kind = token[2:].split("_", 1)[0]
                restored = vault.resolve(token, kind) if kind in kinds else None
                if restored is None:
                    valid = False
                    break
                pieces.extend((value[start:match.start()], restored))
                start = match.end()
            if not valid:
                continue
            pieces.append(value[start:])
            value = "".join(pieces)
            if _TOKEN.search(value):
                continue
        elif isinstance(value, str) and _TOKEN.search(value):
            # Unclassified slots cannot carry masked data into trusted output.
            continue
        values = grouped.setdefault(name, [])
        if not any(type(value) is type(old) and value == old for old in values):
            values.append(value)
    return {name: values[0] if len(values) == 1 else values for name, values in grouped.items()}


def aggregate_entities(turn_entities: Iterable[dict[str, object]]) -> dict[str, object]:
    """Aggregate per-turn projected values chronologically with strict deduplication."""
    grouped: dict[str, list[object]] = {}
    for entities in turn_entities:
        for name, values in entities.items():
            target = grouped.setdefault(name, [])
            for value in values if isinstance(values, list) else [values]:
                if not any(type(value) is type(old) and value == old for old in target):
                    target.append(value)
    return {name: values[0] if len(values) == 1 else values for name, values in grouped.items()}
