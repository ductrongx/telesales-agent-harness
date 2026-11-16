"""Immutable scenario shell, dated evidence, and isolated BTC business oracle."""
from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
from datetime import date
from hashlib import sha256
import importlib.util
import json
from pathlib import Path

from llm import ROOT
from seed_data import INTERNAL_POLICIES, SeedData, fold
from ecommerce_callcenter_agent.mcp_servers.crm_fixtures import FixtureManager
from ecommerce_callcenter_agent.memory.clock import REFERENCE_DATE
from .rubric import RUBRIC_VERSION

CHANNELS = {"hotline": "hotline", "facebook": "chat_fanpage", "zalo": "zalo_oa"}

#: BTC hard-case label for scenario types that map to a documented hard case
#: (DIEU-CHINH-DE §11). Routine scenario types stay null, matching BTC's convention.
HARD_CASE_BY_TYPE = {
    "shared_phone_identity_privacy": "chung_sdt",
    "trade_in_returning_customer": "khach_cu_8_thang",
    "expired_offer_challenge": "doi_khuyen_mai_het_han",
    "privacy_context_verification": "xoa_du_lieu",
    "contradictory_prior_information": "thong_tin_thay_doi",
    "future_promotion_nondisclosure": "km_chua_bat_dau",
    "inventory_change_followup": "het_hang_giua_cuoc",
    "after_sales_policy_followup": "chinh_sach_cu",
    "after_sales_trade_in_reconfirm": "thu_cu_doi_moi",
}

#: Seed session expected_outcome -> BTC scenario outcome for CRM session fixtures.
_SEED_OUTCOME_TO_BTC = {
    "purchased": "chot_don",
    "purchased_or_payment_alternative": "chot_don",
    "no_purchase": "tu_choi",
    "deferred": "hen_goi_lai",
    "considering": "hen_goi_lai",
    "comparing": "hen_goi_lai",
    "escalated": "chuyen_may",
    "pending_handoff": "chuyen_may",
    "dont_know_or_safe_escalation": "chuyen_may",
    "after_sales_in_progress": "chuyen_may",
}


def _session_summary(seed_session: dict, session: dict) -> str:
    """A short factual CRM summary, never the raw transcript."""
    goal = (seed_session.get("session_goal") or "").strip()
    need = (seed_session.get("customer_need") or "").strip()
    if goal:
        return goal
    if need:
        return need
    return f"Phiên tư vấn kênh {CHANNELS[session['channel']]}"


def _session_outcome(seed_session: dict, session: dict) -> str | None:
    if session.get("stop_reason") == "handoff":
        return "chuyen_may"
    return _SEED_OUTCOME_TO_BTC.get(seed_session.get("expected_outcome"))


def digest(value) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def _btc_module():
    path = ROOT / "dataset/btc/eval/mock_tools.py"
    spec = importlib.util.spec_from_file_location("_label_test_btc_oracle", path)
    module = importlib.util.module_from_spec(spec)
    # BTC's bootstrap opens JSON without context managers; own those handles locally.
    # Keep the canonical BTC file unchanged and its actual business functions intact.
    with ExitStack() as handles:
        module.open = lambda *args, **kwargs: handles.enter_context(open(*args, **kwargs))
        spec.loader.exec_module(module)
    del module.open
    return module


def _public(value):
    if isinstance(value, dict):
        return {key: _public(item) for key, item in value.items() if not key.startswith("_")}
    if isinstance(value, list):
        return [_public(item) for item in value]
    return value


#: CRM order-record fields; seed-only metadata (source_type, created_date, ...) is dropped.
_ORDER_FIELDS = ("order_id", "sku", "variant_sku", "price_vnd", "date", "status")


def _order_fixture(order, on):
    value = deepcopy(order)
    value["date"] = value.get("created_date") or value.get("date")
    if not value["date"] or value["date"] > on:
        return None
    if value.get("received_date", "") > on:
        if value.get("status") == "delivered":
            value.pop("status", None)
    return {key: value[key] for key in _ORDER_FIELDS if value.get(key) is not None}


def build_context(reference: dict, rows: list[dict], seed: SeedData, contracts: dict) -> dict:
    cid, jid = reference["customer_id"], reference["journey_id"]
    level = reference.get("level")
    if level not in ("M1", "M2"):
        raise ValueError(f"{cid}/{jid}: explicit BTC level M1 or M2 is required")
    row = next(r for r in rows if (r["customer_id"], r["journey_id"]) == (cid, jid))
    sessions = sorted(row["sessions"], key=lambda s: (s["call_date"], s["journey_id"], s["session_index"]))
    if not 1 <= len(sessions) <= 3:
        raise ValueError(f"{cid}/{jid}: BTC requires one to three calls")
    scenario_id = f"LBL-{cid}-{jid}"
    first_key = (sessions[0]["call_date"], jid, sessions[0]["session_index"])
    prior = sorted([s for r in rows if r["customer_id"] == cid for s in r["sessions"]
                    if (s["call_date"], s["journey_id"], s["session_index"]) < first_key],
                   key=lambda s: (s["call_date"], s["journey_id"], s["session_index"]))
    evidence, warnings = {}, []
    for call, items, kind in [(None, prior, "history")] + [
            (f"call_{i}", [session], "conversation") for i, session in enumerate(sessions, 1)]:
        for session in items:
            for turn in session["turns"]:
                evidence[f"{session['session_id']}:{turn['idx']}"] = {
                    "kind": kind, "call": call, "call_date": session["call_date"],
                    "session_id": session["session_id"], "speaker": turn["speaker"], "turn_idx": turn["idx"],
                    "text": turn["text"], "value": turn["text"],
                }
    skeleton = {
        "scenario_id": scenario_id, "level": level, "persona": sessions[0]["persona_id"],
        "hard_case": HARD_CASE_BY_TYPE.get(sessions[0]["scenario_type"]),
        "customer_phone": row["phone"],
        "customer_name": row["name"], "honorific": row["honorific"], "notes": "", "calls": {},
    }
    if not row.get("phone"):
        raise ValueError(f"{scenario_id}: missing actual CRM phone")
    call_dates = [date.fromisoformat(s["call_date"]) for s in sessions]
    for i, session in enumerate(sessions, 1):
        channel = CHANNELS[session["channel"]]
        identity = row.get({"hotline": "phone", "chat_fanpage": "fb_id", "zalo_oa": "zalo_id"}[channel])
        if not identity:
            raise ValueError(f"{session['session_id']}: missing actual {channel} identity")
        call = {
            "channel": channel, "channel_identity": identity,
            "customer_turns": [t["text"] for t in session["turns"] if t["speaker"] == "C"],
        }
        # BTC timeline: call_1 carries the anchor date only when it differs from the
        # reference date; later calls use days_later relative to the immediately
        # previous call. Absolute dates stay in payload["call_dates"] for the oracle.
        if i == 1:
            if call_dates[0] != REFERENCE_DATE:
                call["call_date"] = session["call_date"]
        else:
            call["days_later"] = (call_dates[i - 1] - call_dates[i - 2]).days
        skeleton["calls"][f"call_{i}"] = call
    backend = _btc_module()
    fixtures = FixtureManager(backend)
    fixtures.begin_scenario(scenario_id)
    orders = {}
    for order in (row.get("orders") or []) + seed.orders_for(cid, sessions[0]["call_date"]):
        entry = _order_fixture(order, sessions[0]["call_date"])
        if entry is not None:
            orders.setdefault(entry["order_id"], {}).update(entry)
    history = []
    for s in prior:
        seed_session = seed.sessions.get(s["session_id"], {})
        record = {
            "session_id": f"SEED-{s['session_id']}",
            "date": s["call_date"],
            "channel": CHANNELS[s["channel"]],
            "summary": _session_summary(seed_session, s),
        }
        outcome = _session_outcome(seed_session, s)
        if outcome:
            record["outcome"] = outcome
        history.append(record)
    entries = history + list(orders.values())
    if entries:
        fixtures.seed_history(scenario_id=scenario_id, call_ref="call_1", call_date=sessions[0]["call_date"],
                              customer={"phone": row["phone"], "name": row["name"], "honorific": row["honorific"]},
                              entries=entries)
        skeleton["calls"]["call_1"]["seed_history"] = entries
    if prior:
        warnings.append("Prior conversations are CRM fixtures, not prefilled agent memory. Do not require speech-only memory slots from unseen replay calls; inspect slot allowed_sources.")
    if orders:
        warnings.append("Historical order fixtures populate CRM, not BTC runtime _ORDERS. Do not claim order.status/order.update can find them unless oracle backend_order_status actually contains them.")
    # Keep spoken/seed product anchors and their variants, not the whole category.
    wanted = {o.get("sku") for o in orders.values()}
    for session in sessions:
        source = seed.sessions.get(session["session_id"], {})
        wanted.update([source.get("target_sku"), *(source.get("related_skus") or [])])
    text = fold(" ".join(t["text"] for s in sessions for t in s["turns"]))
    for product in backend.PRODUCTS:
        source_product = seed.products.get(product["sku"], product)
        names = [product["sku"], product["name"], *(source_product.get("aliases") or [])]
        brand, name = fold(source_product.get("brand") or ""), fold(product["name"])
        if brand and brand in name:
            names.append(name[name.index(brand):])
        if any(f" {fold(name)} " in f" {text} " for name in names if name):
            wanted.add(product["sku"])
    products = [p for p in backend.PRODUCTS
                if p["sku"] in wanted or any(v["variant_sku"] in wanted for v in p.get("variants", []))]
    if not products:
        raise ValueError(f"{scenario_id}: cannot resolve source product anchors")
    oracle_by_call = {}
    address = ", ".join(str(row[k]) for k in ("address_detail", "district", "province_city") if row.get(k))
    policies = {}
    policy_names = {"faq.md"}
    for session in sessions:
        policy_names.update(ref.split("#", 1)[0]
                            for ref in seed.sessions.get(session["session_id"], {}).get("policy_refs", []))
    spoken = fold(" ".join(t["text"] for s in prior + sessions for t in s["turns"]))
    for cues, names in (
        (("bao hanh",), ("chinh-sach-bao-hanh.md",)),
        (("doi size", "doi mau", "doi tra", "hoan tien", "qua han"), ("chinh-sach-doi-tra.md", "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md", "quy-trinh-cod-hoan-hang.md")),
        (("thanh toan", "chuyen khoan", "giao", "ship", "cod"), ("chinh-sach-van-chuyen-thanh-toan.md",)),
        (("khuyen mai", "uu dai", "giam gia", "thu cu"), ("dieu-khoan-khuyen-mai.md",)),
        (("do on", "cong suat", "loc", "noi chien", "quat"), ("spec-gia-dung.md",)),
        (("size", "may hut sua", "ve sinh", "tiet trung", "an toan"), ("spec-thoi-trang-me-be.md",)),
        (("goi lai", "lich hen", "ngay nghi"), ("thong-bao-lich-nghi.md",)),
        (("xoa du lieu", "xoa thong tin"), ("quy-trinh-cod-hoan-hang.md",)),
    ):
        if any(cue in spoken for cue in cues):
            policy_names.update(names)
    for key, text in seed.policies.items():
        if key not in policy_names or key in INTERNAL_POLICIES or key == "playbook-telesale.md":
            continue
        source_id = f"oracle:policy:{key}"
        policies[key] = source_id
        evidence[source_id] = {
            "kind": "oracle", "call": None, "call_date": sessions[0]["call_date"],
            "session_id": None, "text": text, "value": text,
        }
    for name, session in zip(skeleton["calls"], sessions):
        on = session["call_date"]
        oracle = {"on": on, "products": {}, "recorded_orders": list(orders.values()),
                  "backend_order_status": backend.order_status(customer_phone=row["phone"])["orders"],
                  "policies": policies}
        for product in products:
            variants = product.get("variants", [])
            source_product = seed.products.get(product["sku"], product)
            aliases = list(source_product.get("aliases") or [])
            brand, product_name = fold(source_product.get("brand") or ""), fold(product["name"])
            if brand and brand in product_name:
                aliases.append(product_name[product_name.index(brand):])
            if product.get("attributes", {}).get("bundle_of"):
                # Customers use “combo <main product> kèm hai …”, not catalog “+ 2”.
                # A shared prefix remains ambiguous in the mention resolver.
                aliases.append(product["name"].split("+", 1)[0].strip())
            for sku in [product["sku"], *[v["variant_sku"] for v in variants]]:
                item = {"sku": sku, "name": product["name"], "category": product["category"],
                        "aliases": aliases,
                        "attributes": product.get("attributes", {}),
                        "variant": next((v for v in variants if v["variant_sku"] == sku), None),
                        "inventory": backend.inventory_check(sku, on=on),
                        "quote": _public(backend.pricing_get_quote(sku, on=on, customer_phone=row["phone"], address=address))}
                oracle["products"][sku] = item
        # All oracle evidence is dated at the call, not at a future event in the input seed.
        for topic, value in [(f"product:{sku}", value) for sku, value in oracle["products"].items()] + [
                ("orders", {"recorded_orders": oracle["recorded_orders"],
                            "backend_order_status": oracle["backend_order_status"]})]:
            evidence[f"oracle:{name}:{topic}"] = {
                "kind": "oracle", "call": name, "call_date": on, "session_id": None,
                "text": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True),
                "value": value,
            }
        oracle_by_call[name] = oracle
    payload = {"skeleton": skeleton, "source_sessions": sessions, "prior_sessions": prior,
               "evidence_sources": evidence, "oracle_by_call": oracle_by_call,
               "call_dates": {f"call_{i}": d.isoformat() for i, d in enumerate(call_dates, 1)},
               "contracts": contracts, "warnings": warnings, "delivery_address": address}
    return {"scenario_id": scenario_id, "customer_id": cid, "journey_id": jid,
            "skeleton": skeleton, "payload": payload,
            "source_hash": digest({"payload": payload, "rubric_version": RUBRIC_VERSION})}


def prompt_context(payload: dict) -> dict:
    """Non-mutating request view: each transcript/oracle body occurs in evidence once."""
    result = {key: value for key, value in payload.items()
              if key not in {"source_sessions", "prior_sessions", "evidence_sources", "oracle_by_call"}}
    result["evidence_sources"] = {
        key: {field: value for field, value in source.items() if field != "value"}
        for key, source in payload["evidence_sources"].items()
    }
    for name in ("source_sessions", "prior_sessions"):
        result[name] = [{**{key: value for key, value in session.items() if key != "turns"},
                         "turn_ids": [f"{session['session_id']}:{turn['idx']}" for turn in session["turns"]]}
                        for session in payload[name]]
    result["oracle_by_call"] = {
        call: {"on": oracle["on"],
               "products": {sku: f"oracle:{call}:product:{sku}" for sku in oracle["products"]},
               "orders": f"oracle:{call}:orders", "policies": oracle["policies"],
               "basket_quotes": [key for key in payload["evidence_sources"]
                                 if key.startswith(f"oracle:{call}:basket:")]}
        for call, oracle in payload["oracle_by_call"].items()
    }
    return result


def resolve_oracle_requests(context: dict, requests) -> None:
    """Enrich a labeler's grounded basket request with an actual BTC quote, never a mutation."""
    backend = _btc_module()
    shell, payload = context["skeleton"], context["payload"]
    fixtures = FixtureManager(backend)
    fixtures.begin_scenario(shell["scenario_id"])
    entries = shell["calls"]["call_1"].get("seed_history", [])
    if entries:
        fixtures.seed_history(
            scenario_id=shell["scenario_id"], call_ref="call_1",
            call_date=payload["call_dates"]["call_1"],
            customer={"phone": shell["customer_phone"], "name": shell["customer_name"], "honorific": shell["honorific"]},
            entries=entries)
    call_names = list(shell["calls"])
    for request in requests:
        if request.call not in shell["calls"]:
            raise ValueError("Oracle request names an unknown call")
        on = payload["call_dates"][request.call]
        for source_id in request.source_ids:
            source = payload["evidence_sources"].get(source_id)
            if not source or source.get("speaker") != "C" or source["call_date"] > on:
                raise ValueError("Basket oracle request needs actual non-future customer evidence")
            if source.get("call") in call_names and call_names.index(source["call"]) > call_names.index(request.call):
                raise ValueError("Basket request cannot use future calls")
        lines = [line.model_dump() for line in request.lines]
        if any(line["sku"] not in backend._BY_SKU and line["sku"] not in backend._VAR for line in lines):
            raise ValueError("Basket request contains unknown SKU")
        source_id = f"oracle:{request.call}:basket:{digest(lines)[:12]}"
        if source_id in payload["evidence_sources"]:
            continue
        # Pricing region uses the same trusted actual delivery address as the initial quotes.
        result = _public(backend.pricing_quote_order(
            lines, on=on, customer_phone=shell["customer_phone"], address=payload["delivery_address"]))
        if "error" in result:
            raise ValueError(f"Basket quote rejected: {result['error']}")
        payload["oracle_by_call"][request.call].setdefault("basket_quotes", []).append(result)
        payload["evidence_sources"][source_id] = {
            "kind": "oracle", "call": request.call, "call_date": on, "session_id": None,
            "text": json.dumps(result, ensure_ascii=False, sort_keys=True), "value": result,
        }
