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
* **superseded_after_being_available** — an earlier call stored it, and by the end of the run
  a later write had replaced it. The value was in hand when the call began.
* **not_stored** — nothing holds it, sub-classified by why: the perception prompt never names
  the slot, the slot is ours rather than the customer's, or it needs a tool nobody published.

Storage is attributed to the call that wrote it, read from ``source_session_ref`` and the
quote's ``episode_id``, so a value counts for an expectation only if an *earlier* call stored
it. Reading the end-of-run state instead credits writes that had not happened yet, and that
bias runs one way: it makes memory look better than it was.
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


def stored_rows(db: Path) -> list[dict]:
    """Every stored value with the call that wrote it and its lifecycle now.

    The call is read from ``source_session_ref`` (``SAMPLE-03:call_2``) and from the quote's
    ``episode_id``, which is what makes a boundary-accurate audit possible without
    snapshotting the store between calls: a value is available to a call only if an *earlier*
    call wrote it. Reading the end-of-run state instead credits storage that had not happened
    yet, and the bias runs one way -- it makes memory look better than it was.
    """
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = [{"key": key, "call": _call_of(ref), "lifecycle": lifecycle,
                 "tier": "profile_fact"}
                for key, ref, lifecycle in conn.execute(
                    "SELECT btc_export_key, source_session_ref, lifecycle_status "
                    "FROM profile_fact")]
        for price, promo, variant, episode in conn.execute(
                "SELECT price_quoted_vnd, promo_code, variant_sku, episode_id "
                "FROM quote_history"):
            call = _call_of(episode)
            for key, value in (("price_quoted_vnd", price), ("promo_code", promo),
                               ("variant_sku", variant)):
                if value not in (None, ""):
                    rows.append({"key": key, "call": call, "lifecycle": "active",
                                 "tier": "quote_history"})
        return rows
    finally:
        conn.close()


def _call_of(ref: str | None) -> str | None:
    """``ep-SAMPLE-03:call_2`` and ``SAMPLE-03:call_2`` both name ``call_2``."""
    if not ref or ":" not in ref:
        return None
    return ref.rsplit(":", 1)[1]


def availability(rows: list[dict], call: str) -> tuple[set[str], set[str]]:
    """Keys an earlier call stored, split by whether they are still active.

    A key written before this call and superseded by the end of the run was available when
    the call began and is not available now. That is the storage defect the metric alone
    reads as an extraction gap.
    """
    earlier = [row for row in rows if row["call"] and row["call"] < call]
    active = {row["key"] for row in earlier if row["lifecycle"] in ("active", "stale")}
    lost = {row["key"] for row in earlier
            if row["lifecycle"] == "superseded"} - active
    return active, lost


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
        rows = stored_rows(db) if db.exists() else []
        for call_name, call in sorted(scenario["calls"].items()):
            required = call.get("must_carry_over") or []
            if not required:
                continue
            available, lost = availability(rows, call_name)
            used = {key for row in traces[(sid, call_name)]
                    for key in (row.get("facts_used") or [])}
            for key in required:
                if key in used:
                    verdict, reason = "credited", ""
                elif key in available:
                    # An earlier call stored it and it is still active, so recall offered it.
                    # The only step left is the agent surfacing it.
                    verdict, reason = "recalled_not_said", _tier(key)
                elif key in lost:
                    # Stored before this call and superseded by the end of the run: the
                    # value was there when the call began and is gone now.
                    verdict, reason = "superseded_after_being_available", _tier(key)
                else:
                    verdict, reason = "not_stored", why_not_stored(key, lost)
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
