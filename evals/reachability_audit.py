"""Can each official scenario's success_if be satisfied at all?

Asked of the data and the tool contract, never of the agent's record. A scenario the
agent keeps failing may simply be hard; a scenario whose expected result the
environment cannot produce is a different thing entirely, and only the second is
unreachable. So every verdict below rests on a seed file, a tool's return value or an
identifier-generation rule -- nothing is inferred from a run.

Read-only. The official set and the evaluator are not touched.
"""
from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "dataset/btc/test_set/public_sample"


def load_btc():
    spec = importlib.util.spec_from_file_location(
        "btc", ROOT / "dataset/btc/eval/mock_tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


btc = load_btc()


def call_date(scenario: dict, call: str) -> str:
    base = date.fromisoformat(btc.REF)
    offset = 0
    for name, spec in (scenario.get("calls") or {}).items():
        if name == call:
            break
        offset += int(spec.get("days_later") or 0)
    offset += int((scenario["calls"][call]).get("days_later") or 0)
    return (base + timedelta(days=offset)).isoformat()


def catalog_has(sku: str) -> str | None:
    """The parent product name for a sku or variant sku, or None."""
    for product in btc.PRODUCTS:
        if product["sku"] == sku:
            return product["name"]
        for variant in product.get("variants") or []:
            if variant.get("variant_sku") == sku:
                return f'{product["name"]} / {variant["variant_sku"]}'
    return None


def audit(path: Path) -> list[dict]:
    scenario = json.loads(path.read_text(encoding="utf-8"))
    phone = scenario.get("customer_phone")
    findings = []
    for call, spec in (scenario.get("calls") or {}).items():
        success = spec.get("success_if") or {}
        if not success:
            continue
        on = call_date(scenario, call)
        tool = success.get("tool_called")
        args = success.get("args_match") or {}
        evidence: list[str] = []
        verdict = "UNKNOWN"

        if tool is None:
            # A no-tool scenario: reachable unless something forbids what it demands.
            evidence.append("success_if asks for no tool call")
            must = success.get("must_say_any") or []
            forbidden = success.get("forbidden_claims") or []
            evidence.append(f"must_say_any={must}")
            evidence.append(f"forbidden_claims={forbidden}")
            verdict = "REACHABLE"

        elif tool == "order.create":
            sku = args.get("sku")
            want_price = args.get("price_vnd")
            name = catalog_has(sku)
            evidence.append(f"catalog has {sku}: {name!r}")
            quote = btc.pricing_get_quote(sku=sku, on=on, customer_phone=phone)
            got = quote.get("final_price_vnd")
            evidence.append(f"pricing.get_quote(on={on}) final_price_vnd={got}"
                            + (f" error={quote['error']}" if quote.get("error") else ""))
            stock = btc.inventory_check(sku=sku, on=on)
            evidence.append(f"inventory.check={ {k: stock.get(k) for k in ('in_stock', 'qty', 'error')} }")
            if name is None:
                verdict = "UNREACHABLE"
                evidence.append("sku is not in the catalog at all")
            elif want_price is not None and got != want_price:
                verdict = "UNREACHABLE"
                evidence.append(
                    f"args_match wants price_vnd={want_price} but the pricing tool "
                    f"returns {got}; the guard requires the submitted price to equal "
                    f"the quote, so no valid call can carry {want_price}")
            elif not stock.get("in_stock"):
                verdict = "UNREACHABLE"
                evidence.append("variant is out of stock on that date")
            else:
                verdict = "REACHABLE"

        elif tool == "order.update":
            order_id = args.get("order_id")
            found = btc.order_status(order_id=order_id).get("orders") or []
            evidence.append(f"order.status(order_id={order_id}) -> {len(found)} orders")
            owned = btc.order_status(customer_phone=phone).get("orders") or []
            evidence.append(f"order.status(customer_phone=...) -> {len(owned)} orders")
            in_crm = any(o.get("order_id") == order_id
                         for c in btc.CRM for o in (c.get("orders") or []))
            evidence.append(f"present in CRM seed: {in_crm}")
            evidence.append("order.create issues ids as "
                            'f"OD{600000 + len(_ORDERS) + 1}" -> OD600001, OD600002, ...')
            declared = [c for c, s in (scenario.get("calls") or {}).items()
                        if (s.get("facts_established") or {}).get("order_id") == order_id]
            if declared:
                evidence.append(f"declared only as facts_established in {declared}")
            if not found and not in_crm and order_id and not order_id.startswith("OD6000"):
                verdict = "UNREACHABLE"
                evidence.append(
                    f"{order_id} exists in no seed and cannot be issued by "
                    f"order.create, so args_match can never be satisfied")
            else:
                verdict = "UNKNOWN"
            variant = args.get("new_variant_sku")
            if variant:
                evidence.append(f"catalog has {variant}: {catalog_has(variant)!r}")
                evidence.append(f"action={args.get('action')!r} "
                                f"(tool accepts exchange_size, exchange_product, "
                                f"return, update_address)")

        findings.append({"scenario": scenario["scenario_id"], "call": call,
                         "hard_case": scenario.get("hard_case"), "tool": tool,
                         "args": args, "verdict": verdict, "evidence": evidence})
    return findings


if __name__ == "__main__":
    rows = []
    for path in sorted(SCENARIOS.glob("*.json")):
        rows.extend(audit(path))
    for row in rows:
        print(f"\n=== {row['scenario']} / {row['call']}  ->  {row['verdict']}")
        print(f"    tool={row['tool']} args={json.dumps(row['args'], ensure_ascii=False)}")
        for line in row["evidence"]:
            print(f"      - {line}")
    print("\n=== summary ===")
    for verdict in ("REACHABLE", "UNREACHABLE", "UNKNOWN"):
        names = [f"{r['scenario']}/{r['call']}" for r in rows if r["verdict"] == verdict]
        print(f"  {verdict}: {len(names)} {names}")
