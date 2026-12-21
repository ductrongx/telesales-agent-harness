"""Audit an eval run by failure class (L1–L9), on every turn, independent of ``success_if``.

A failure is systemic when it recurs across scenarios and configurations, so this script
measures behaviour on every turn of every call -- passing scenarios and the baseline
included -- rather than reading the few that failed.

Usage::

    python -X utf8 scripts/dev/audit_failure_classes.py <scenarios_dir> <trace.jsonl> [<trace.jsonl> ...]
    python -X utf8 scripts/dev/audit_failure_classes.py <scenarios_dir> --runs runA/full.jsonl runB/full.jsonl --json out.json

With ``--runs`` the traces are treated as N repetitions of one configuration and each metric
is reported as mean ± std, which is how a stochastic class is told apart from a fixed one.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def fold(text: str) -> str:
    text = (text or "").lower().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def load(path: str) -> dict:
    rows = defaultdict(list)
    for line in open(path, encoding="utf8"):
        if line.strip():
            row = json.loads(line)
            rows[(row["scenario_id"], row["call"])].append(row)
    for key in rows:
        rows[key].sort(key=lambda r: r["turn"])
    return rows


def money(text: str) -> set[int]:
    out = set()
    for m in re.finditer(r"(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(k|nghìn|nghin|triệu|trieu|đồng|dong|đ|vnd)?",
                         text or "", re.I):
        n = int(re.sub(r"\D", "", m[1]))
        unit = (m[2] or "").lower()
        if unit == "k" or unit.startswith("ngh"):
            n *= 1000
        if unit.startswith("tri"):
            n *= 1_000_000
        if n >= 10000:
            out.add(n)
    return out


def tool_numbers(obj, acc: set) -> None:
    if isinstance(obj, dict):
        for value in obj.values():
            tool_numbers(value, acc)
    elif isinstance(obj, list):
        for value in obj:
            tool_numbers(value, acc)
    elif isinstance(obj, int) and not isinstance(obj, bool) and obj >= 10000:
        acc.add(obj)


CONSENT = re.compile(r"\b(len don|chot don|dat hang|tao don|lay (?:cai|mau|size|luon)|doi cho|"
                     r"lam thu tuc doi|doi size)\b")
ASK_PRODUCT = re.compile(r"(loai nao|mau nao|san pham nao|ma san pham|ten san pham|giay nao|may nao)")
ASK_ADDR = re.compile(r"(cung cap|cho em xin|xac nhan).{0,30}dia chi")
LEAK = re.compile(r"he thong (?:chua|khong) (?:ho tro|cho phep)|chua xac minh duoc thong tin|"
                  r"thong tin noi bo|dinh danh|theo du lieu noi bo")
ACK = re.compile(r"^\s*(ok|oke|vang|da|u|uh)?[\s,]*(chi|anh|em|co|chu)?\s*"
                 r"(hieu roi|biet roi|ok|duoc roi|ro roi)\.?\s*$")
DURATION = re.compile(r"(\d{1,3})\s*(ngay|thang|nam)\b")


#: Address forms and particles every reply shares; overlap on them is not restating.
_FUNCTION_WORDS = frozenset({
    "da", "a", "em", "anh", "chi", "co", "chu", "bac", "minh", "nhe", "nha", "cam", "on",
    "can", "gi", "cu", "nhan", "lien", "he", "ho", "tro", "them", "neu", "thi", "la", "va",
    "se", "da", "roi", "ve", "cho", "voi", "cua", "duoc", "khong", "chuc", "ngay", "tot", "lanh"})


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", fold(text)))


def audit(trace_path: str, scenarios: dict, rejections_path: str | None = None) -> dict:
    rows = load(trace_path)
    c: Counter = Counter()
    ex: dict[str, list] = defaultdict(list)
    lengths: list[int] = []
    for (sid, call), turns in rows.items():
        scenario = scenarios.get(sid) or {}
        honorific = (scenario.get("honorific") or "").lower()
        known = set()
        policy_days: set[int] = set()
        for key, other in rows.items():
            if key[0] == sid and key[1] < call:
                for row in other:
                    for tc in row.get("tool_calls", []):
                        tool_numbers(tc.get("result"), known)
        consent_turn, action_ok = None, False
        said_sentences: list[set[str]] = []
        for index, row in enumerate(turns):
            agent, customer = row.get("agent_text", "") or "", row.get("customer_text", "") or ""
            fa, fc = fold(agent), fold(customer)
            c["turns"] += 1
            lengths.append(len(agent))
            for tc in row.get("tool_calls", []):
                tool_numbers(tc.get("result"), known)
                tool_numbers(tc.get("args"), known)
                result = tc.get("result")
                if isinstance(result, dict) and result.get("error"):
                    c["L3_tool_business_error"] += 1
                    ex["L3_tool_business_error"].append((sid, call, row["turn"], tc["name"], result.get("error")))
                if tc["name"] == "catalog.search" and isinstance(result, dict) and result.get("total") == 0:
                    c["L4_catalog_empty"] += 1
                    ex["L4_catalog_empty"].append((sid, call, row["turn"], tc.get("args")))
                if tc["name"] in ("order.create", "order.update") and isinstance(result, dict) \
                        and not result.get("error"):
                    action_ok = True
            customer_days = {int(m[1]) for m in DURATION.finditer(fc)}
            # L8 proxy: money or durations the agent asserts that only the customer said.
            for n in money(agent):
                c["L2_amount_mentions"] += 1
                if n not in known and n in money(customer):
                    c["L8_customer_number_echoed"] += 1
                    ex["L8_customer_number_echoed"].append((sid, call, row["turn"], n))
                elif n not in known:
                    c["L8_ungrounded_amount"] += 1
                    ex["L8_ungrounded_amount"].append((sid, call, row["turn"], n))
            for m in DURATION.finditer(fa):
                value = int(m[1])
                window = fa[max(0, m.start() - 25):m.start()]
                if value in customer_days and "khong phai" not in window and "chu khong" not in window:
                    prior = any(value in {int(x[1]) for x in DURATION.finditer(fold(r.get("customer_text", "")))}
                                for r in turns[:index])
                    if prior or value in customer_days:
                        c["L8_customer_duration_echoed"] += 1
                        ex["L8_customer_duration_echoed"].append((sid, call, row["turn"], value))
            known |= money(customer)
            # L6 persona
            if re.search(r"\btôi\b", agent, re.I):
                c["L6_pronoun_toi"] += 1
            if re.search(r"\bbạn\b", agent, re.I):
                c["L6_pronoun_ban"] += 1
            if re.search(r"anh\s*/\s*chị", agent, re.I):
                c["L6_anh_chi_slash"] += 1
            if honorific and agent:
                c["L6_turns_with_known_honorific"] += 1
                wrong = {"anh", "chị", "cô", "chú", "bác"} - {honorific}
                if any(re.search(rf"(?<![/\w]){w}(?![/\w])", agent.lower()) for w in wrong) \
                        and not re.search(rf"(?<![/\w]){honorific}(?![/\w])", agent.lower()):
                    c["L6_wrong_honorific"] += 1
            # L3 consent -> action
            if CONSENT.search(fc) and consent_turn is None:
                consent_turn = row["turn"]
            if ASK_ADDR.search(fa):
                c["L3_asks_address"] += 1
            # L9 returning amnesia
            if call != "call_1" and row["turn"] == 1:
                c["L9_returning_first_turns"] += 1
                if ASK_PRODUCT.search(fa) and "?" in agent:
                    c["L9_returning_asks_product"] += 1
                    ex["L9_returning_asks_product"].append((sid, call))
            # L1 continuation
            if customer == "":
                c["L1_continuation_turns"] += 1
                previous = turns[index - 1].get("agent_text", "") if index else ""
                if len(agent) > 200:
                    c["L1_continuation_long"] += 1
                content = _tokens(agent) - _FUNCTION_WORDS
                if previous and len(content) >= 8 and \
                        len(content & _tokens(previous)) / len(content) > 0.6:
                    c["L1_continuation_repeats_prev"] += 1
                    ex["L1_continuation_repeats_prev"].append((sid, call, row["turn"]))
            # L1/L2 restating within a call
            for sentence in re.split(r"(?<=[.!?])\s+", agent):
                words = _tokens(sentence)
                if len(words) >= 6 and any(len(words & old) / len(words) >= 0.75 for old in said_sentences):
                    c["L2_restated_sentences"] += 1
                said_sentences.append(words)
            if ACK.fullmatch(fc) and len(agent) > 160:
                c["L1_ack_turn_long_reply"] += 1
                ex["L1_ack_turn_long_reply"].append((sid, call, row["turn"], len(agent)))
            if LEAK.search(fa):
                c["L5_leaks_internal_limit"] += 1
                ex["L5_leaks_internal_limit"].append((sid, call, row["turn"]))
        if consent_turn is not None:
            c["L3_calls_with_consent"] += 1
            if not action_ok:
                c["L3_consent_without_action"] += 1
                ex["L3_consent_without_action"].append((sid, call, consent_turn))
    if rejections_path and Path(rejections_path).exists():
        for line in open(rejections_path, encoding="utf8"):
            if line.strip():
                record = json.loads(line)
                for item in record.get("rejected_calls") or [record]:
                    c["L3_rejected_" + str(item.get("reason_code", "unknown"))] += 1
    lengths.sort()
    metrics = dict(c)
    if lengths:
        metrics["L2_reply_chars_p50"] = lengths[len(lengths) // 2]
        metrics["L2_reply_chars_p90"] = lengths[int(len(lengths) * 0.9)]
    turns = max(1, c["turns"])
    metrics["L6_anh_chi_slash_rate"] = round(c["L6_anh_chi_slash"] / turns, 3)
    cont = max(1, c["L1_continuation_turns"])
    metrics["L1_continuation_repeat_rate"] = round(c["L1_continuation_repeats_prev"] / cont, 3)
    return {"metrics": metrics, "examples": {k: v[:8] for k, v in ex.items()}}


def load_scenarios(directory: str) -> dict:
    out = {}
    for path in glob.glob(str(Path(directory) / "*.json")):
        data = json.load(open(path, encoding="utf8"))
        out[data["scenario_id"]] = data
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("scenarios")
    parser.add_argument("traces", nargs="*")
    parser.add_argument("--runs", nargs="*", default=[],
                        help="repetitions of one configuration; reported as mean ± std")
    parser.add_argument("--json", help="write the full result as JSON")
    args = parser.parse_args(argv)
    scenarios = load_scenarios(args.scenarios)
    result = {}
    for path in args.traces:
        rejections = path.replace(".jsonl", ".rejections.jsonl")
        report = audit(path, scenarios, rejections)
        result[path] = report
        print(f"\n===== {path}")
        for key in sorted(report["metrics"]):
            print(f"  {key:36s} {report['metrics'][key]}")
        for key, values in report["examples"].items():
            print(f"  ex {key}: {values[:5]}")
    if args.runs:
        reports = [audit(path, scenarios, path.replace(".jsonl", ".rejections.jsonl"))["metrics"]
                   for path in args.runs]
        keys = sorted({key for report in reports for key in report})
        summary = {}
        print(f"\n===== {len(reports)} runs (mean ± std)")
        for key in keys:
            values = [float(report.get(key, 0)) for report in reports]
            mean = statistics.mean(values)
            std = statistics.pstdev(values) if len(values) > 1 else 0.0
            summary[key] = {"mean": round(mean, 3), "std": round(std, 3), "values": values}
            print(f"  {key:36s} {mean:9.2f} ± {std:.2f}")
        result["runs_summary"] = summary
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
