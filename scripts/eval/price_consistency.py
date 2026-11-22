"""Check every product price the agent stated against the call's own tool results.

    python -X utf8 scripts/eval/price_consistency.py <trace.jsonl> [...] [--json]

BTC's hallucination rate compares claims with one ground-truth price per call, so a price
stated for another product (an alternative, a compared model, an accessory: ``alt_*``) is
never scored by it. This team check covers all of them: a price claim with a ``sku`` must
equal a price a pricing or catalog tool returned for that product earlier in the same call
(final, list or a per-unit price of any of its variants). A claim with no lookup of that
product before it is reported separately: a price said without a tool.

Only asserted claims are checked (no ``negated:``/``customer:``/``conditional:`` prefix);
``previous_price_vnd`` is a quote from an earlier call and is not today's lookup.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver  # noqa: E402

CHECKED = frozenset({"price_vnd", "alt_price_vnd", "list_price_vnd", "alt_list_price_vnd",
                     "accessory_price_vnd"})


def _parent(sku: str) -> str:
    resolver = default_resolver()
    return resolver.parent_of(sku) or sku


def _prices_from(call: dict) -> list[tuple[str, int]]:
    """(parent sku, price) pairs a tool result gives."""
    result = call.get("result")
    if not isinstance(result, dict) or result.get("error"):
        return []
    out = []
    name = call.get("name")
    if name == "pricing.get_quote" and result.get("sku"):
        for key in ("final_price_vnd", "list_price_vnd"):
            if isinstance(result.get(key), int):
                out.append((_parent(result["sku"]), result[key]))
    elif name == "pricing.quote_order":
        for unit in result.get("units") or []:
            for key in ("final_price_vnd", "list_price_vnd"):
                if unit.get("sku") and isinstance(unit.get(key), int):
                    out.append((_parent(unit["sku"]), unit[key]))
    elif name == "catalog.search":
        for item in result.get("items") or []:
            if not isinstance(item, dict) or not item.get("sku"):
                continue
            if isinstance(item.get("list_price_vnd"), int):
                out.append((_parent(item["sku"]), item["list_price_vnd"]))
            for variant in item.get("variants") or []:
                if isinstance(variant, dict) and isinstance(variant.get("price_vnd"), int):
                    out.append((_parent(item["sku"]), variant["price_vnd"]))
    return out


def check(rows: list[dict]) -> dict:
    calls: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        calls[(row["scenario_id"], row["call"])].append(row)
    summary = {"checked": 0, "consistent": 0, "mismatch": 0, "no_lookup": 0}
    findings = []
    for (scenario, call), call_rows in sorted(calls.items()):
        seen: dict[str, set[int]] = defaultdict(set)
        for row in sorted(call_rows, key=lambda r: r["turn"]):
            # Tools run before the reply is written, so this turn's lookups count.
            for tool in row.get("tool_calls") or []:
                for parent, price in _prices_from(tool):
                    seen[parent].add(price)
            for claim in row.get("claims") or []:
                if claim["field"] not in CHECKED or not claim.get("sku"):
                    continue
                summary["checked"] += 1
                parent = _parent(claim["sku"])
                if not seen.get(parent):
                    kind = "no_lookup"
                elif claim["value"] in seen[parent]:
                    kind = "consistent"
                else:
                    kind = "mismatch"
                summary[kind] += 1
                if kind != "consistent":
                    findings.append({"scenario": scenario, "call": call, "turn": row["turn"],
                                     "kind": kind, "field": claim["field"], "sku": claim["sku"],
                                     "claimed": claim["value"], "tool_prices": sorted(seen.get(parent, ())),
                                     "text": claim.get("text", "")[:120]})
    checked = summary["checked"]
    summary["mismatch_rate_pct"] = round(100 * summary["mismatch"] / checked, 1) if checked else None
    return {"summary": summary, "findings": findings}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("traces", nargs="+")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    for trace in args.traces:
        rows = [json.loads(line) for line in Path(trace).read_text(encoding="utf-8").splitlines()
                if line.strip()]
        report = check(rows)
        if args.json:
            print(json.dumps({"trace": trace, **report}, ensure_ascii=False, indent=2))
            continue
        print(f"{trace}: {report['summary']}")
        for item in report["findings"]:
            print(f"  {item['kind']:10} {item['scenario']} {item['call']} t{item['turn']} "
                  f"{item['field']}={item['claimed']} sku={item['sku']} tool={item['tool_prices']} "
                  f"| {item['text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
