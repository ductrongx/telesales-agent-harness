"""Load prepared JSONL seed and give each role only the context it needs."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

INPUT_DIR = Path(__file__).resolve().parent / "input_data"
INPUT_NAMES = ("CRM", "Inventory", "Products", "Promotions", "Policy", "Personal",
               "source_order", "customer_journey", "session")
INTERNAL_POLICIES = {"ghi-chu-nhap-hang-NOI-BO.md", "noi-quy-nhan-vien.md",
                     "playbook-telesale.md", "changelog.md"}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def index_unique(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    result = {}
    for row in rows:
        value = row[key]
        if not isinstance(value, str) or not value or value in result:
            raise ValueError(f"Missing/duplicate {key}: {value!r}")
        result[value] = row
    return result


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


class SeedData:
    def __init__(self, rows: dict[str, list[dict[str, Any]]]):
        self.rows = rows
        for attribute, sheet, key in (
            ("customers", "CRM", "customer_id"), ("journeys", "customer_journey", "journey_id"),
            ("sessions", "session", "session_id"), ("personas", "Personal", "persona_id"),
            ("products", "Products", "sku"), ("promotions", "Promotions", "promo_code"),
            ("orders", "source_order", "order_id"),
        ):
            setattr(self, attribute, index_unique(rows[sheet], key))
        self.policies = {row["name"]: row["text"] for row in rows["Policy"]}

    @classmethod
    def load(cls, input_dir: Path = INPUT_DIR) -> "SeedData":
        data = cls({name: read_jsonl(input_dir / f"{name}.jsonl") for name in INPUT_NAMES})
        for cid in data.customers:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", cid):
                raise ValueError(f"Invalid customer ID for output filename: {cid}")
        for journey in data.journeys.values():
            if journey["customer_id"] not in data.customers or journey["persona_id"] not in data.personas:
                raise ValueError(f"Unknown customer/persona in {journey['journey_id']}")
        for session in data.sessions.values():
            journey = data.journeys.get(session["journey_id"])
            if journey is None or journey["customer_id"] != session["customer_id"]:
                raise ValueError(f"Invalid journey/customer in {session['session_id']}")
            if session["channel"] not in {"hotline", "facebook", "zalo"}:
                raise ValueError(f"Unsupported channel in {session['session_id']}")
            date.fromisoformat(session["call_date"])
            if not re.fullmatch(r"[A-Za-z0-9_-]+", session["session_id"]):
                raise ValueError(f"Invalid session ID: {session['session_id']}")
            for sku in [session["target_sku"], *(session.get("related_skus") or [])]:
                if data.product_for(sku) is None:
                    raise ValueError(f"Unknown SKU {sku} in {session['session_id']}")
        return data

    def product_for(self, sku: str) -> dict[str, Any] | None:
        return self.products.get(sku) or next(
            (p for p in self.products.values()
             if any(v["variant_sku"] == sku for v in p.get("variants") or [])), None)

    def customer_ids(self) -> list[str]:
        return sorted({j["customer_id"] for j in self.journeys.values()})

    def sessions_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return sorted(
            (s for s in self.sessions.values() if s["customer_id"] == customer_id),
            key=lambda s: (s["call_date"], s["journey_id"], int(s["session_index"])))

    def orders_for(self, customer_id: str, on_date: str) -> list[dict[str, Any]]:
        crm_orders = self.customers[customer_id].get("orders") or []
        source_orders = [o for o in self.orders.values() if o["customer_id"] == customer_id]
        return [o for o in crm_orders + source_orders
                if (o.get("created_date") or o.get("date") or on_date) <= on_date]

    def product_identities(self) -> list[dict[str, Any]]:
        """Resolve spoken names without exposing prices, stock or policy facts."""
        return [
            {"sku": product["sku"], "name": product["name"],
             "aliases": product.get("aliases") or []}
            for product in self.products.values()
        ]

    def source_facts(self, session: dict[str, Any], history: list[dict[str, Any]],
                     turns: list[dict[str, Any]], full_catalog: bool = False) -> dict[str, Any]:
        # Seed references are anchors. Visible product mentions can expand them.
        wanted = {session["target_sku"], *(session.get("related_skus") or [])}
        wanted.update(o.get("sku") for o in self.orders_for(session["customer_id"], session["call_date"]))
        text = fold(" ".join(t["text"] for s in history + [{"turns": turns}] for t in s["turns"]))
        selected = []
        for product in self.products.values():
            names = [product["sku"], product["name"], *(product.get("aliases") or [])]
            brand = fold(product.get("brand") or "")
            name = fold(product["name"])
            if brand and brand in name:
                names.append(name[name.index(brand):])
            variants = {v["variant_sku"] for v in product.get("variants") or []}
            mentioned = any(f" {fold(n)} " in f" {text} " for n in names if n)
            if full_catalog or wanted & ({product["sku"]} | variants) or mentioned:
                selected.append(product)
        # Gift product details remain available alongside the promotion.
        gifts = {p.get("gift_sku") for p in self.promotions.values()}
        selected.extend(p for p in self.products.values() if p["sku"] in gifts and p not in selected)
        return {
            "catalog_index": [{k: p[k] for k in ("sku", "name", "category", "list_price_vnd", "stock")}
                              for p in self.products.values()],
            "products": selected,
            "inventory_timeline": [r for r in self.rows["Inventory"] if r["date"] <= session["call_date"]],
            "promotions": [p for p in self.promotions.values() if p["start"] <= session["call_date"]],
            "policies": [{"name": name, "text": text} for name, text in self.policies.items()
                         if name not in INTERNAL_POLICIES],
        }


def visible_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**{k: s[k] for k in ("session_id", "channel", "call_date")},
             "turns": [{k: t[k] for k in ("idx", "speaker", "text")} for t in s["turns"]]}
            for s in history]


def communication_profile(data: SeedData, session: dict[str, Any]) -> dict[str, Any]:
    crm = data.customers[session["customer_id"]]
    profile = {k: crm[k] for k in ("writing_style", "speaking_style", "typo_frequency", "formality_level")
               if crm.get(k) not in (None, "")}
    overrides = (session.get("customer_constraints") or {}).get("communication") or {}
    return {**profile, **{k: v for k, v in overrides.items() if v not in (None, "")}}


def customer_payload(data: SeedData, session: dict[str, Any], history: list[dict[str, Any]],
                     turns: list[dict[str, Any]]) -> dict[str, Any]:
    crm, journey = data.customers[session["customer_id"]], data.journeys[session["journey_id"]]
    skus = [session["target_sku"], *(session.get("related_skus") or [])]
    return {
        "channel": session["channel"], "call_date": session["call_date"],
        "communication_profile": communication_profile(data, session),
        "identity": {k: v for k, v in crm.items() if k not in {"orders", "sessions"}},
        "known_orders": data.orders_for(session["customer_id"], session["call_date"]),
        "persona": data.personas[journey["persona_id"]],
        "private_plan": {
            "motivation": {k: journey.get(k) for k in ("overall_goal", "hidden_blocker", "purchase_condition")},
            **{k: session.get(k) for k in ("customer_need", "customer_constraints", "session_goal",
                                         "expected_customer_behavior", "expected_outcome")},
            "planned_state_before": session.get("customer_state_before"),
            "planned_memory_hints": session.get("facts_from_previous_sessions"),
            "products_of_interest": [{"sku": sku, "name": data.product_for(sku)["name"]} for sku in skus],
        },
        "previous_visible_sessions": visible_history(history), "current_visible_turns": turns,
    }


def sales_payload(data: SeedData, session: dict[str, Any], history: list[dict[str, Any]],
                  turns: list[dict[str, Any]]) -> dict[str, Any]:
    crm = data.customers[session["customer_id"]]
    identity_key = {"hotline": "phone", "facebook": "fb_id", "zalo": "zalo_id"}[session["channel"]]
    candidates = [c for c in data.customers.values() if crm.get(identity_key) and c.get(identity_key) == crm[identity_key]]
    shared = len(candidates) > 1
    return {
        "channel": session["channel"], "call_date": session["call_date"],
        "crm": {k: crm.get(k) for k in ("name", "honorific", "phone", identity_key,
                                      "province_city", "district", "address_detail")},
        "candidate_names": [c["name"] for c in candidates] if shared else [],
        "identity_needs_confirmation": shared,
        "known_orders": data.orders_for(session["customer_id"], session["call_date"]),
        "visible_previous_sessions": visible_history(history),
        "visible_current_turns": turns,
        "source_facts": data.source_facts(session, history, turns),
    }
