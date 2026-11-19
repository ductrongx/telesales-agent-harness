"""Collect baseline-v0 numbers from the run directories (not committed)."""
import importlib.util
import json
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
B = ROOT / "runs" / "baseline-v0"
BTC = "dataset/btc/test_set/public_sample"
PRIV = "dataset/generated/test_set/private"

spec = importlib.util.spec_from_file_location("reference_eval", ROOT / "evals" / "reference_eval.py")
ref = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ref)


def grade(scen, full, base, out):
    if out.exists():
        return json.loads(out.read_text(encoding="utf-8"))
    subprocess.run([sys.executable, "evals/reference_eval.py", "--scenarios", scen, "--trace", str(full),
                    "--baseline", str(base)], cwd=ROOT, check=True, capture_output=True)
    shutil.move(str(ROOT / "report.json"), str(out))
    return json.loads(out.read_text(encoding="utf-8"))


def metrics(side):
    return {
        "RQR": side["repeat_question_rate"]["value"],
        "CCR": side["context_carryover_rate"]["value"],
        "TSR": side["task_success_rate"]["value"],
        "HR_all": side["hallucination_rate"]["value"],
        "HR_price_promo": side["hallucination_rate"]["price_promo_only"]["value"],
        "turns": side["avg_turns_per_call"],
    }


def rows(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def pct(values):
    if not values:
        return None
    return {"n": len(values), "p50_ms": statistics.median(values), "p95_ms": ref.p95(values),
            "max_ms": max(values)}


def usage(run_dir, arm):
    m = json.loads((run_dir / f"{arm}.run" / "run.json").read_text(encoding="utf-8"))
    r = m["runs"]["full" if arm == "full" else "baseline_no_memory"]
    return r["rows"], r["turns_failed"], r["usage"]


out = {"btc": {}, "private": {}}
for n in (1, 2, 3):
    d = B / "btc" / f"run{n}"
    if not (d / "baseline.jsonl").exists():
        continue
    rep = grade(BTC, d / "full.jsonl", d / "baseline.jsonl", d / "report.json")
    out["btc"][f"run{n}"] = {"system": metrics(rep["system"]), "baseline": metrics(rep["baseline"])}

pd = B / "private"
if (pd / "baseline.jsonl").exists():
    rep = grade(PRIV, pd / "full.jsonl", pd / "baseline.jsonl", pd / "report.json")
    out["private"] = {"system": metrics(rep["system"]), "baseline": metrics(rep["baseline"])}

# latency: pool the full-arm traces of the three runs, dropping 3 warm-up turns per run (BTC guide rule 2)
ttft, total, brief = [], [], []
per_run = {}
for n in (1, 2, 3):
    f = B / "btc" / f"run{n}" / "full.jsonl"
    if not f.exists():
        continue
    rs = rows(f)
    t = [r["latency"]["ttft_ms"] for r in rs if r.get("latency")][3:]
    o = [r["latency"]["total_ms"] for r in rs if r.get("latency")][3:]
    ttft += t
    total += o
    brief += [r["call_brief_latency_ms"] for r in rs if r.get("call_brief_latency_ms") is not None]
    per_run[f"run{n}"] = {"total": pct(o)}
out["latency_pooled_btc_full"] = {"ttft": pct(ttft), "total": pct(total), "call_brief": pct(brief),
                                  "per_run": per_run}

tok = {}
for arm in ("full", "baseline"):
    in_t = out_t = cached = calls = turns = 0
    for n in (1, 2, 3):
        d = B / "btc" / f"run{n}"
        if not (d / f"{arm}.run" / "run.json").exists():
            continue
        r, failed, u = usage(d, arm)
        turns += r
        calls += u["calls"]
        in_t += u["input_tokens"]
        out_t += u["output_tokens"]
        cached += u["cached_input_tokens"]
    if turns:
        tok[arm] = {"turns": turns, "llm_calls": calls, "calls_per_turn": round(calls / turns, 2),
                    "input_per_turn": round(in_t / turns), "output_per_turn": round(out_t / turns),
                    "cached_ratio": round(cached / in_t, 4) if in_t else 0}
out["tokens_btc"] = tok

t8 = B / "timeout8" / "full.run" / "run.json"
if t8.exists():
    r, failed, u = usage(B / "timeout8", "full")
    m = json.loads(t8.read_text(encoding="utf-8"))
    fl = m["runs"]["full"]["failures"]
    out["timeout8"] = {"rows": r, "turns_failed": failed,
                       "timeout_turns": sum(1 for x in fl if x.get("error") == "turn_timeout"),
                       "failures": fl[:20]}

(B / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=2))
