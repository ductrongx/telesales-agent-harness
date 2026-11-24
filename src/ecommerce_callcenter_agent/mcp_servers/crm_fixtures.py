"""Deterministic, eval-only CRM history overlays."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

from fastmcp.exceptions import ToolError


class FixtureManager:
    """Scenario-scoped history overlays over a BTC module's pristine CRM/runtime state."""

    def __init__(self, btc_module: Any):
        self.btc = btc_module
        self._crm = deepcopy(btc_module.CRM)
        self._runtime = (
            deepcopy(btc_module._ORDERS),
            deepcopy(btc_module._CALLBACKS),
            deepcopy(btc_module._TICKETS),
            deepcopy(btc_module._ONCE_USED),
        )
        self._active: str | None = None

    def begin_scenario(
        self, scenario_id: str, customer: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(scenario_id, str) or not scenario_id.strip():
            raise ToolError("invalid_argument: scenario_id must not be blank")
        self.btc.CRM = deepcopy(self._crm)
        (
            self.btc._ORDERS,
            self.btc._CALLBACKS,
            self.btc._TICKETS,
            self.btc._ONCE_USED,
        ) = deepcopy(self._runtime)
        self._active = scenario_id
        if customer is not None:
            self.add_customer(scenario_id, customer)
        return {"scenario_id": scenario_id, "reset": True,
                "synthetic_customer": customer is not None}

    def add_customer(self, scenario_id: str, customer: dict[str, Any]) -> dict[str, Any]:
        """Add one scenario-scoped synthetic identity to this process's CRM copy."""
        if scenario_id != self._active:
            raise ToolError("invalid_argument: synthetic customer scenario is not active")
        allowed = {"customer_id", "phone", "name", "honorific", "zalo_id", "fb_id"}
        if (not isinstance(customer, dict) or set(customer) - allowed
                or not isinstance(customer.get("customer_id"), str)
                or not customer["customer_id"].strip()
                or not isinstance(customer.get("phone"), str)
                or not customer["phone"].strip()
                or not isinstance(customer.get("name"), str)
                or not customer["name"].strip()
                or not isinstance(customer.get("honorific"), str)
                or not customer["honorific"].strip()
                or any(not isinstance(value, str) or not value.strip()
                       for key, value in customer.items() if key in {"zalo_id", "fb_id"})):
            raise ToolError("invalid_argument: invalid synthetic customer identity")
        # Public BTC evaluation scenarios may deliberately reuse a seeded CRM phone.
        # Reuse that unique fixture record instead of trying to insert a duplicate
        # synthetic customer; attach a missing channel id only to this isolated copy.
        identity_keys = ("phone", "zalo_id", "fb_id")
        matches = [record for record in self.btc.CRM if any(
            customer.get(key) and customer.get(key) == record.get(key)
            for key in identity_keys)]
        if len(matches) > 1:
            raise ToolError("invalid_argument: synthetic identity matches multiple CRM customers")
        if matches:
            record = matches[0]
            if record.get("phone") and record["phone"] != customer["phone"]:
                raise ToolError("invalid_argument: synthetic identity conflicts with CRM")
            if customer.get("customer_id") == record.get("customer_id"):
                raise ToolError("invalid_argument: synthetic customer id conflicts with CRM")
            # The scenario may provide a test-only channel id for a known phone. If
            # that id is not attached to another CRM record (checked above), map it to
            # the unique phone match in this resettable fixture copy.
            for key in identity_keys:
                if customer.get(key):
                    record[key] = customer[key]
            return {"scenario_id": scenario_id, "customer_id": record["customer_id"],
                    "created": False, "reused_existing": True}
        if any(customer.get("customer_id") == record.get("customer_id")
               for record in self.btc.CRM):
            raise ToolError("invalid_argument: synthetic customer id conflicts with CRM")
        record = {
            **customer,
            "orders": [],
            "sessions": [],
        }
        self.btc.CRM.append(record)
        return {"scenario_id": scenario_id, "customer_id": customer["customer_id"],
                "created": True}

    def seed_history(
        self,
        *,
        scenario_id: str,
        call_ref: str,
        call_date: str,
        customer: dict[str, Any],
        entries: list[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            if scenario_id != self._active:
                raise ValueError
            if not isinstance(call_ref, str) or not call_ref.strip():
                raise ValueError
            if not isinstance(call_date, str):
                raise ValueError
            parsed_call_date = date.fromisoformat(call_date)
            if parsed_call_date.isoformat() != call_date:
                raise ValueError
            if (
                not isinstance(customer, dict)
                or not isinstance(customer.get("phone"), str)
                or not customer["phone"].strip()
            ):
                raise ValueError
            if not isinstance(entries, list):
                raise ValueError
            matches = [
                c for c in self.btc.CRM
                if c.get("phone") == customer["phone"]
            ]
            for selector in ("customer_id", "name", "honorific"):
                if selector in customer:
                    matches = [
                        c for c in matches
                        if c.get(selector) == customer[selector]
                    ]
            if len(matches) != 1:
                raise ValueError
            record = matches[0]
            candidate = deepcopy(record)
            seen: dict[tuple[str, str], dict[str, Any]] = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError
                id_keys = [key for key in ("order_id", "session_id") if key in entry]
                if len(id_keys) != 1:
                    raise ValueError
                id_key = id_keys[0]
                entry_id = entry[id_key]
                if not isinstance(entry_id, str) or not entry_id.strip():
                    raise ValueError
                key = (id_key, entry_id)
                entry_date = entry.get("date")
                if not isinstance(entry_date, str):
                    raise ValueError
                parsed_entry_date = date.fromisoformat(entry_date)
                if parsed_entry_date.isoformat() != entry_date or parsed_entry_date > parsed_call_date:
                    raise ValueError
                identity_fields = {
                    "customer_id", "phone", "name", "honorific", "customer_phone"
                }
                if identity_fields.intersection(entry):
                    raise ValueError
                prior = seen.get(key)
                if prior is not None and prior != entry:
                    raise ValueError
                seen[key] = entry
                target_name = "orders" if id_key == "order_id" else "sessions"
                records = candidate.setdefault(target_name, [])
                if not isinstance(records, list):
                    raise ValueError
                found_elsewhere = any(
                    item.get(id_key) == entry_id
                    for other in self.btc.CRM
                    if other is not record
                    for item in other.get(target_name, [])
                    if isinstance(item, dict)
                )
                if found_elsewhere:
                    raise ValueError
                existing = [
                    item for item in records
                    if isinstance(item, dict) and item.get(id_key) == entry_id
                ]
                if len(existing) > 1:
                    raise ValueError
                if existing:
                    existing[0].update(deepcopy(entry))
                else:
                    records.append(deepcopy(entry))
            # Commit only after all validation and merges succeeded.
            record.clear()
            record.update(candidate)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ToolError(
                "invalid_argument: invalid or conflicting CRM history fixture"
            ) from None
        return {"scenario_id": scenario_id, "call_ref": call_ref, "seeded": len(seen),
                "customer_id": record.get("customer_id")}
