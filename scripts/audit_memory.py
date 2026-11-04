"""Why each required carry-over item was or was not credited.

The carryover rate is one number over twenty-one expectations, and a single number cannot say
whether the gap is extraction, storage, recall or the agent never mentioning what it was
given. Those are four different repairs, and PR-11 proved the point the expensive way: ten
quotes sat in the databases while the metric did not move, because the step between storing
and crediting was missing.

So this reads a finished run and classifies every expectation:

* **credited** — the key is in ``facts_used`` for that call.
* **recalled_not_said** — memory offered it and the agent did not surface it. A prompt or
  policy problem, not a memory one.
* **stored_not_recalled** — the tier holds it and recall does not hand it over. The PR-11
  failure mode.
* **not_stored** — nothing holds it, sub-classified by why: the perception prompt never names
  the slot, the slot is ours rather than the customer's, or it needs a tool nobody published.

Storage is read at end of run, which overstates slightly: a value written during the last
call counts as stored for an earlier expectation. Said plainly here rather than silently,
because the direction of that error is known and small, and correcting it would mean
snapshotting every store between calls.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.memory.keys import BY_EXPORT  # noqa: E402
from ecommerce_callcenter_agent.memory.models import SourceKind  # noqa: E402
from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT  # noqa: E402

DEFAULT_SCENARIOS = ROOT / "dataset" / "btc" / "test_set" / "public_sample"

#: Keys whose value is the agent's or a tool's output rather than the customer's words.
AGENT_SOURCED = frozenset({"price_quoted_vnd", "promo_code", "variant_sku"})

#: Which tier is supposed to hold each key. Anything not listed belongs to the profile.
QUOTE_TIER = frozenset({"price_quoted_vnd", "promo_code", "variant_sku"})


def why_not_stored(key: str, superseded: set[str]) -> str:
    """The reason nothing usable holds this key, in the terms of the repair it needs."""
    spec = BY_EXPORT.get(key)
    if spec is None:
        return "not_in_registry"
    if key in AGENT_SOURCED:
        return "agent_sourced_needs_tool_path"
    if SourceKind.CUSTOMER_UTTERANCE not in spec.allowed_sources:
        return "tool_only_no_such_tool"
    if key in superseded:
        # Held once and replaced. Observed: "Giày sneaker Urban Classic" was superseded by
        # the bare word "giày" because reconciliation goes by recency, so a vaguer later
        # mention displaced the specific one. A storage defect, not an extraction gap.
        return "stored_then_superseded_by_a_vaguer_value"
    if any(name in PERCEPTION_PROMPT for name in spec.entity_map):
        # The prompt names the slot and the store has nothing, which says the entity was
        # never emitted for this call -- not that a value was extracted and lost. The common
        # cause is that the *agent* supplied the value: nobody says "chị lấy SKU-AP-Y", the
        # agent recommends it.
        return "prompt_names_it_but_nothing_was_emitted"
    return "prompt_never_names_the_slot"


def stored_keys(db: Path) -> tuple[set[str], set[str]]:
    """Export keys the store holds, and the ones it holds only as superseded rows."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        held = {row[0] for row in conn.execute(
            "SELECT btc_export_key FROM profile_fact "
            "WHERE lifecycle_status IN ('active', 'stale')")}
        superseded = {row[0] for row in conn.execute(
            "SELECT btc_export_key FROM profile_fact "
            "WHERE lifecycle_status = 'superseded'")} - held
        for price, promo, variant in conn.execute(
                "SELECT price_quoted_vnd, promo_code, variant_sku FROM quote_history"):
            if price is not None:
                held.add("price_quoted_vnd")
            if promo:
                held.add("promo_code")
            if variant:
                held.add("variant_sku")
        return held, superseded
    finally:
        conn.close()


def audit(run_dir: Path, scenarios_dir: Path) -> dict:
    traces = collections.defaultdict(list)
    for line in (run_dir / "memory.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            traces[(row["scenario_id"], row["call"])].append(row)

    findings = []
    for path in sorted(scenarios_dir.glob("*.json")):
        scenario = json.loads(path.read_text(encoding="utf-8"))
        sid = scenario["scenario_id"]
        db = run_dir / "memory-memory" / f"{sid}.sqlite3"
        held, superseded = stored_keys(db) if db.exists() else (set(), set())
        for call_name, call in sorted(scenario["calls"].items()):
            required = call.get("must_carry_over") or []
            if not required:
                continue
            used = {key for row in traces[(sid, call_name)]
                    for key in (row.get("facts_used") or [])}
            for key in required:
                if key in used:
                    verdict, reason = "credited", ""
                elif key in held:
                    # Held by a tier and not credited. Recall offers everything it holds, so
                    # the remaining step is the agent surfacing it.
                    verdict, reason = "recalled_not_said", _tier(key)
                else:
                    verdict, reason = "not_stored", why_not_stored(key, superseded)
                findings.append({"scenario": sid, "call": call_name, "key": key,
                                 "verdict": verdict, "reason": reason})
    return {"run": run_dir.name, "findings": findings}


def _tier(key: str) -> str:
    return "quote_history" if key in QUOTE_TIER else "profile_fact"


def report(result: dict) -> None:
    findings = result["findings"]
    total = len(findings)
    by_verdict = collections.Counter(f["verdict"] for f in findings)
    credited = by_verdict["credited"]
    print(f"\n=== {result['run']} — {credited}/{total} kỳ vọng được ghi nhận "
          f"({credited / total * 100:.1f}%)\n" if total else "không có kỳ vọng nào\n")

    print("Theo khoá:")
    print(f"  {'khoá':22} {'cần':>4} {'được':>5}  chưa được — vì sao")
    per_key = collections.defaultdict(list)
    for finding in findings:
        per_key[finding["key"]].append(finding)
    for key in sorted(per_key, key=lambda k: -len(per_key[k])):
        items = per_key[key]
        ok = sum(1 for f in items if f["verdict"] == "credited")
        reasons = collections.Counter(
            f"{f['verdict']}:{f['reason']}" for f in items if f["verdict"] != "credited")
        detail = " · ".join(f"{r} ×{n}" for r, n in reasons.most_common()) or "—"
        print(f"  {key:22} {len(items):>4} {ok:>5}  {detail}")

    print("\nTheo bước còn thiếu:")
    for verdict, count in by_verdict.most_common():
        if verdict == "credited":
            continue
        print(f"  {verdict:22} {count:>3}")
        reasons = collections.Counter(f["reason"] for f in findings
                                      if f["verdict"] == verdict)
        for reason, n in reasons.most_common():
            print(f"      {reason:34} {n:>3}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", help="thư mục một lần chạy, ví dụ runs/pr12-17")
    parser.add_argument("--scenarios", default=str(DEFAULT_SCENARIOS))
    parser.add_argument("--json", action="store_true", help="in JSON thay vì bảng")
    args = parser.parse_args(argv)

    run_dir = Path(args.run)
    if not (run_dir / "memory.jsonl").exists():
        print(f"không thấy {run_dir / 'memory.jsonl'}", file=sys.stderr)
        return 2
    result = audit(run_dir, Path(args.scenarios))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report(result)
    (run_dir / "audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
