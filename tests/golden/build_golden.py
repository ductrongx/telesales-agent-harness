"""Generate the BTC commerce golden dataset for issue #9.

Expected values are computed by calling the BTC reference module, never typed by hand, so the
dataset cannot drift from the oracle by transcription. Re-run after any dataset change:

    python -X utf8 tests/golden/build_golden.py

Two rules shape the format:

* **No identifier is stored.** A case that needs a customer stores a *selector*
  (`{"owns_sku": ...}` or `{"shared_phone": true}`) which the test resolves at run time. Storing a
  phone number would violate the evidence sanitation rule and `tests/test_evidence_sanitation.py`
  would fail.
* **Every case declares its layer.** `tool` cases are provable through MCP today. `agent` cases
  need B's LangGraph loop (issue #7) and are recorded as NOT VERIFIED rather than omitted, so the
  matrix stays honest about its own coverage.

Case IDs follow the T01-T10 test matrix, documented in docs/COMMERCE_MCP_A1_A2_A3.md
section 7.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BTC_PATH = REPO_ROOT / "dataset" / "btc" / "eval" / "mock_tools.py"
OUT = Path(__file__).resolve().parent / "commerce_golden.json"


def load_btc():
    spec = importlib.util.spec_from_file_location("btc_golden_builder", BTC_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def public(payload):
    if isinstance(payload, dict):
        return {k: public(v) for k, v in payload.items() if not str(k).startswith("_")}
    if isinstance(payload, list):
        return [public(v) for v in payload]
    return payload


def main() -> None:
    btc = load_btc()
    ref = btc.REF

    # Customers are referenced by selector, never by identifier.
    owner_of_2024 = next(
        c for c in btc.CRM
        if c.get("orders") and c["orders"][0]["sku"] == "SKU-AP-X-2024"
    )
    dated_sku = "SKU-MB-STR1"

    cases: list[dict] = []

    def tool_case(cid, row, intent, tool, args, expect, *, selector=None, notes=None):
        case = {
            "id": cid,
            "matrix_row": row,
            "layer": "tool",
            "intent": intent,
            "tool": tool,
            "args": args,
            "expect": expect,
        }
        if selector:
            case["customer_selector"] = selector
        if notes:
            case["notes"] = notes
        cases.append(case)

    # T01 - price of a valid SKU must equal the oracle, to the integer VND.
    for sku in ("SKU-AP-X", "SKU-AP-PRO", "SKU-SN-RUN2-42-DEN"):
        quote = public(btc.pricing_get_quote(sku, on=ref))
        tool_case(
            f"T01-{sku}", "T01", f"price {sku} on {ref}",
            "pricing.get_quote", {"sku": sku, "on": ref},
            {
                "final_price_vnd": quote["final_price_vnd"],
                "list_price_vnd": quote["list_price_vnd"],
                "applied_promos": [p["promo_code"] for p in quote["applied_promos"]],
                "expired_promos": quote["expired_promos"],
                "no_underscore_keys": True,
            },
        )

    # T01b - the hardest promotion in the dataset: half price on the cheaper of two purifiers.
    quote = public(btc.pricing_get_quote("SKU-AP-X", on=ref, basket_skus=["SKU-SS-AX40"]))
    tool_case(
        "T01-second-item", "T01", "second air purifier in the same basket (AIR-2ND-50)",
        "pricing.get_quote", {"sku": "SKU-AP-X", "on": ref, "basket_skus": ["SKU-SS-AX40"]},
        {
            "final_price_vnd": quote["final_price_vnd"],
            "applied_promos": [p["promo_code"] for p in quote["applied_promos"]],
            "not_applied_exclusive": quote["not_applied_exclusive"],
            "no_underscore_keys": True,
        },
        notes="BTC selftest case; exercises percent_second_item, the only cross-item rule",
    )

    # T01c - a promotion that has not started must not be disclosed at all.
    future = sorted({p["promo_code"] for p in btc.PROMOS if p["start"] > ref})
    tool_case(
        "T01-unstarted-promo", "T01", "a promotion starting after the call date stays hidden",
        "pricing.get_quote", {"sku": "SKU-AP-X", "on": ref},
        {"must_not_mention_promos": future, "no_underscore_keys": True},
        notes="not merely absent from applied_promos: absent from all four lists",
    )

    # T02 - the requested date is honoured, and it changes the answer.
    for on in ("2026-10-01", ref, "2026-10-25"):
        stock = public(btc.inventory_check(dated_sku, on=on))
        tool_case(
            f"T02-{on}", "T02", f"stock for {dated_sku} on {on}",
            "inventory.check", {"sku": dated_sku, "on": on},
            {"in_stock": stock["in_stock"], "qty": stock["qty"]},
        )

    quote_early = public(btc.pricing_get_quote("SKU-AP-X", on="2026-09-25"))
    tool_case(
        "T02-price-by-date", "T02", "the same SKU is priced differently on another call date",
        "pricing.get_quote", {"sku": "SKU-AP-X", "on": "2026-09-25"},
        {
            "final_price_vnd": quote_early["final_price_vnd"],
            "applied_promos": [p["promo_code"] for p in quote_early["applied_promos"]],
        },
    )

    # T03 - a malformed or absent date is rejected, never silently defaulted.
    for bad in ("15/10/2026", "2026-13-01", "2026-10-5", "today", ""):
        tool_case(
            f"T03-bad-date-{bad or 'empty'}", "T03", f"reject date {bad!r}",
            "inventory.check", {"sku": "SKU-AP-X", "on": bad},
            {"error_kind": "validation"},
        )
    tool_case(
        "T03-missing-date", "T03", "reject a missing date rather than using the BTC default",
        "inventory.check", {"sku": "SKU-AP-X"},
        {"error_kind": "validation"},
        notes=f"the BTC default would answer for {ref} with no error",
    )

    # T04 - an unknown SKU is a business answer, not a transport failure.
    for tool, args in (
        ("inventory.check", {"sku": "SKU-DOES-NOT-EXIST", "on": ref}),
        ("pricing.get_quote", {"sku": "SKU-DOES-NOT-EXIST", "on": ref}),
    ):
        tool_case(
            f"T04-{tool}", "T04", f"unknown SKU through {tool}",
            tool, args, {"error_kind": "business", "error_code": "unknown_sku"},
        )
    empty = public(btc.catalog_search(query="khong-ton-tai-xyz"))
    tool_case(
        "T04-catalog-miss", "T04", "a catalog miss is a success, not an error",
        "catalog.search", {"query": "khong-ton-tai-xyz"},
        {"ok": True, "total": empty["total"], "items_len": len(empty["items"])},
    )

    # T05 - the model cannot reach CRM.
    tool_case(
        "T05-crm-denied", "T05", "model-originated CRM call is refused",
        "crm.get_customer", {"phone": "<resolved at run time>"},
        {"error_kind": "validation", "error_code": "trusted_tool_requires_context",
         "data_is_none": True},
        selector={"shared_phone": True},
    )
    tool_case(
        "T05-crm-alias-denied", "T05", "the dotted alias is not a bypass",
        "crm.get_customer", {"phone": "<resolved at run time>"},
        {"error_kind": "validation", "error_code": "trusted_tool_requires_context"},
        selector={"shared_phone": True},
        notes="same tool reached by its business name; the refusal must not depend on spelling",
    )
    tool_case(
        "T05-crm-allowed-for-host", "T05", "host code with a TrustedContext may call CRM",
        "crm.get_customer", {"phone": "<resolved at run time>"},
        {"ok": True, "model_safe": False, "trusted_context": True},
        selector={"owns_sku": "SKU-AP-X-2024"},
    )

    # T06 - a trusted argument cannot come from the model.
    tool_case(
        "T06-phone-from-model", "T06", "model supplying customer_phone is refused",
        "pricing.get_quote",
        {"sku": "SKU-AP-PRO", "on": ref, "customer_phone": "<resolved at run time>"},
        {"error_kind": "validation", "error_code": "trusted_argument_requires_context"},
        selector={"owns_sku": "SKU-AP-X-2024"},
    )

    # T07 - trade-in: only the host supplies the identity, and BTC decides the price.
    with_owner = public(
        btc.pricing_get_quote("SKU-AP-PRO", on=ref, customer_phone=owner_of_2024["phone"])
    )
    without_owner = public(btc.pricing_get_quote("SKU-AP-PRO", on=ref))
    tool_case(
        "T07-trade-in-host", "T07", "trade-in priced for a customer who owns the 2024 model",
        "pricing.get_quote",
        {"sku": "SKU-AP-PRO", "on": ref, "customer_phone": "<resolved at run time>"},
        {
            "final_price_vnd": with_owner["final_price_vnd"],
            "applied_promos": [p["promo_code"] for p in with_owner["applied_promos"]],
            "trusted_context": True,
        },
        selector={"owns_sku": "SKU-AP-X-2024"},
        notes="identity decides eligibility, which is why customer_phone is host-only",
    )
    tool_case(
        "T07-trade-in-anonymous", "T07", "without an identity the trade-in is not applied",
        "pricing.get_quote", {"sku": "SKU-AP-PRO", "on": ref},
        {
            "final_price_vnd": without_owner["final_price_vnd"],
            "applied_promos": [p["promo_code"] for p in without_owner["applied_promos"]],
            "ineligible_contains": "TRADE-IN-AP",
        },
        notes=(f"differs from T07-trade-in-host by "
               f"{with_owner['final_price_vnd'] - without_owner['final_price_vnd']} VND"),
    )

    # T08 - read tools are idempotent: replaying a call changes nothing.
    tool_case(
        "T08-replay-idempotent", "T08", "the same read call twice returns the same result",
        "inventory.check", {"sku": dated_sku, "on": ref},
        {"idempotent_repeat": 3},
        notes="Read replay is idempotent; mutating BTC tools are not idempotent without the runtime turn replay guard",
    )

    # T09 / T10 - runtime faults, asserted by the client test suite rather than from data.
    cases.append({
        "id": "T09-timeout", "matrix_row": "T09", "layer": "tool",
        "intent": "a stalled tool times out with the outcome recorded as unknown",
        "assert_by": "tests/test_commerce_mcp_client.py::LifecycleTests"
                     "::test_a_stalled_tool_times_out_within_the_deadline",
    })
    cases.append({
        "id": "T10-tool-error-not-success", "matrix_row": "T10", "layer": "tool",
        "intent": "a tool fault never arrives as status ok",
        "assert_by": "tests/test_commerce_golden.py::InvariantTests"
                     "::test_an_error_result_never_carries_ok_status",
    })

    # Rows that genuinely need the agent loop. Recorded, not silently dropped.
    for cid, row, intent in (
        ("T01-agent-price", "T01", "the model chooses pricing.get_quote for a price question"),
        ("T02-agent-date", "T02", "the model passes the conversation call_date as `on`"),
        ("T06-agent-chain", "T06", "catalog -> inventory -> pricing chained by the model"),
        ("T10-agent-no-hallucination", "T10",
         "on a tool error the reply does not claim a stock or price"),
    ):
        cases.append({
            "id": cid, "matrix_row": row, "layer": "agent", "intent": intent,
            "blocked_by": "ext:issue#7 - B's LangGraph tool node does not exist at HEAD",
        })

    document = {
        "schema_version": 1,
        "purpose": ("BTC golden cases for the commerce read tools. Expected values are computed "
                    "from the BTC reference module, which remains the oracle."),
        "provenance": {
            "btc_module": str(BTC_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
            "reference_date": ref,
            "product_count": len(btc.PRODUCTS),
            "promotion_count": len(btc.PROMOS),
            "repo_commit": subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True
            ).stdout.strip(),
            "generator": "tests/golden/build_golden.py",
        },
        "rules": [
            "No customer identifier is stored; a case needing one carries customer_selector.",
            "layer=tool is provable through MCP today; layer=agent needs issue #7 and is NOT VERIFIED.",
            "Money is an integer VND and is compared exactly.",
        ],
        "coverage": {
            "tool_cases": sum(1 for c in cases if c["layer"] == "tool"),
            "agent_cases": sum(1 for c in cases if c["layer"] == "agent"),
            "matrix_rows": sorted({c["matrix_row"] for c in cases}),
        },
        "cases": cases,
    }
    OUT.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO_ROOT)}")
    print(f"  tool cases  : {document['coverage']['tool_cases']}")
    print(f"  agent cases : {document['coverage']['agent_cases']} (NOT VERIFIED)")
    print(f"  matrix rows : {', '.join(document['coverage']['matrix_rows'])}")


if __name__ == "__main__":
    sys.exit(main())
