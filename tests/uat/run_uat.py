"""UAT runner for the commerce MCP read tools (issues #3, #5, #9).

Runs each case in `uat_cases.json` through the **real** MCP subprocess, compares the actual result
against the BTC reference module as oracle, and writes three reports to `outputs/uat/`:

    uat_report.json   machine-readable
    uat_report.md     Markdown summary
    uat_report.html   self-contained dashboard, opens in any browser

Design constraints this obeys:

* **No new dependency.** The dashboard is plain HTML written by this script; `pyproject.toml` and
  `uv.lock` belong to B. Streamlit and FastAPI are not declared in the project.
* **Expected values are never typed.** Each case names an `oracle` call; the expected value comes
  from `dataset/btc/eval/mock_tools.py` at run time.
* **No identifier is stored.** A case needing a customer carries a selector, resolved here.
* **Read-only.** Only the four read tools are published, so no case can create an order, move
  stock or write customer data.
* **`agent` layer cases are reported BLOCKED, never PASS.** They need B's LangGraph loop.

Usage (from the repository root):

    python tests/uat/run_uat.py                 # whole suite
    python tests/uat/run_uat.py --case UAT-05   # one case, repeatable
    python tests/uat/run_uat.py --list          # list cases without running
"""
from __future__ import annotations

import argparse
import asyncio
import html
import importlib.util
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

CASES = Path(__file__).resolve().parent / "uat_cases.json"
OUT_DIR = ROOT / "outputs" / "uat"
CONFIG = ROOT / "configs" / "mcp.json"
BTC_PATH = ROOT / "dataset" / "btc" / "eval" / "mock_tools.py"
STUB_DIR = OUT_DIR / "stub"

STUB_SOURCE = '''import os, time
from fastmcp import FastMCP
mcp = FastMCP("uat-stub")

@mcp.tool(name="stall", description="sleeps far past any client deadline",
          meta={"visibility": "model_safe", "business_name": "stub.stall"})
def stall() -> dict:
    time.sleep(60)
    return {"ok": True}

@mcp.tool(name="suicide", description="terminates the process during the call",
          meta={"visibility": "model_safe", "business_name": "stub.suicide"})
def suicide() -> dict:
    os._exit(1)

if __name__ == "__main__":
    # show_banner=False: the stub inherits the runner's stderr, and the banner would bury the
    # UAT output that a non-technical reader is meant to follow.
    mcp.run(transport="stdio", show_banner=False)
'''


def load_btc():
    spec = importlib.util.spec_from_file_location("uat_btc_oracle", BTC_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def public(payload):
    if isinstance(payload, dict):
        return {k: public(v) for k, v in payload.items() if not str(k).startswith("_")}
    if isinstance(payload, list):
        return [public(v) for v in payload]
    return payload


def resolve_phone(btc, selector: dict) -> str:
    if selector.get("shared_phone"):
        seen, shared = set(), set()
        for customer in btc.CRM:
            phone = customer["phone"]
            (shared if phone in seen else seen).add(phone)
        if not shared:
            raise RuntimeError("dataset has no shared phone")
        return sorted(shared)[0]
    owns = selector.get("owns_sku")
    if owns:
        match = next((c for c in btc.CRM
                      if any(o.get("sku") == owns for o in c.get("orders") or [])), None)
        if match is None:
            raise RuntimeError(f"dataset has no customer owning {owns}")
        return match["phone"]
    raise RuntimeError(f"unsupported selector {selector}")


def mask(value: str) -> str:
    text = str(value)
    return text[:4] + "*" * max(len(text) - 4, 0)


def fill(args: dict, phone: str | None) -> dict:
    out = dict(args)
    for key in ("phone", "customer_phone"):
        if key in out and out[key] == "<resolved>":
            if phone is None:
                raise RuntimeError(f"case needs a customer_selector for {key}")
            out[key] = phone
    return out


def safe_args(args: dict) -> dict:
    """Arguments as they may appear in a report: identifiers masked."""
    return {k: (mask(v) if k in ("phone", "customer_phone") else v) for k, v in args.items()}


class Result:
    def __init__(self, case: dict):
        self.case = case
        self.id = case["id"]
        self.status = "NOT RUN"
        self.checks: list[dict] = []
        self.actual: object = None
        self.expected: object = None
        self.tool_called: str | None = None
        self.args_sent: dict | None = None
        self.error: dict | None = None
        self.latency_ms: int | None = None
        self.evidence: dict = {}
        self.root_cause: str | None = None

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})

    def finish(self) -> None:
        if self.status in ("BLOCKED", "ERROR"):
            return
        self.status = "PASS" if all(c["ok"] for c in self.checks) else "FAIL"
        if self.status == "FAIL":
            failed = [c for c in self.checks if not c["ok"]]
            self.root_cause = "; ".join(f"{c['name']}: {c['detail']}" for c in failed) or "unknown"

    def as_dict(self) -> dict:
        case = self.case
        return {
            "id": self.id,
            "title": case.get("title"),
            "layer": case["layer"],
            "customer_says": case.get("customer_says"),
            "precondition": case.get("precondition"),
            "expected_tool": case.get("tool"),
            "expected_args": safe_args(case.get("args") or {}),
            "expected_business": case.get("expect_business"),
            "assertions": case.get("assert") or [],
            "tool_called": self.tool_called,
            "args_sent": self.args_sent,
            "expected_value": self.expected,
            "actual_value": self.actual,
            "error": self.error,
            "latency_ms": self.latency_ms,
            "checks": self.checks,
            "status": self.status,
            "root_cause": self.root_cause,
            "blocked_by": case.get("blocked_by"),
            "evidence": self.evidence,
        }


async def run_tool_case(client, btc, case: dict) -> Result:
    from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext

    res = Result(case)
    phone = None
    if "customer_selector" in case:
        phone = resolve_phone(btc, case["customer_selector"])

    args = fill(case["args"], phone)
    res.args_sent = safe_args(args)
    res.tool_called = case["tool"]
    context = TrustedContext(f"uat {case['id']}") if case.get("trusted_context") else None
    correlation = f"uat-{case['id']}"

    started = time.perf_counter()
    result = await client.call_tool(case["tool"], args, trusted_context=context,
                                    correlation_id=correlation)
    res.latency_ms = int((time.perf_counter() - started) * 1000)
    res.evidence = {"correlation_id": correlation, "span": result.as_span()}

    if result.ok:
        res.actual = result.data
    else:
        res.error = {"kind": result.error.kind, "code": result.error.code,
                     "message": result.error.message[:300]}
        res.actual = result.data

    if "oracle" in case:
        oracle_args = fill(case["oracle"]["args"], phone)
        res.expected = public(getattr(btc, case["oracle"]["fn"])(**oracle_args))

    for assertion in case.get("assert") or []:
        apply_assertion(res, result, assertion, client, btc, case, phone)

    # a paired case: the same tool with other arguments must give a different answer
    pair = case.get("compare_with")
    if pair:
        pair_args = fill(pair["args"], phone)
        pair_context = (TrustedContext(f"uat {pair['id']}")
                        if pair.get("trusted_context") else None)
        other = await client.call_tool(case["tool"], pair_args, trusted_context=pair_context)
        field = pair["must_differ_on"]
        a = (res.actual or {}).get(field) if isinstance(res.actual, dict) else None
        b = (other.data or {}).get(field) if isinstance(other.data, dict) else None
        res.check("date_changes_answer", other.ok and a != b,
                  f"{pair['id']}: {field} {a!r} vs {b!r}")
        res.evidence["paired_case"] = {"id": pair["id"], "args": safe_args(pair_args),
                                       field: b}
    return res


def apply_assertion(res, result, assertion, client, btc, case, phone) -> None:
    if assertion == "ok":
        res.check("ok", result.ok,
                  "" if result.ok else f"{result.error.kind}/{result.error.code}")
    elif assertion == "match_oracle":
        res.check("match_oracle", res.actual == res.expected,
                  "" if res.actual == res.expected else "differs from BTC")
    elif assertion == "no_internal_field":
        leaked = [k for k in (res.actual or {}) if str(k).startswith("_")] \
            if isinstance(res.actual, dict) else []
        res.check("no_internal_field", not leaked, f"leaked {leaked}" if leaked else "")
    elif assertion == "empty_result":
        data = res.actual if isinstance(res.actual, dict) else {}
        ok = data.get("total") == 0 and data.get("items") == []
        res.check("empty_result", ok, f"total={data.get('total')}")
    elif assertion == "has_payload":
        res.check("has_payload", isinstance(res.actual, dict) and "error" in res.actual,
                  "business payload missing")
    elif assertion == "data_is_none":
        res.check("data_is_none", res.actual is None, f"data={res.actual!r}")
    elif assertion.startswith("error_kind_in:"):
        allowed = assertion.split(":", 1)[1].split(",")
        kind = (res.error or {}).get("kind")
        res.check(assertion, kind in allowed, f"kind={kind}")
    elif assertion.startswith("error_kind:"):
        want = assertion.split(":", 1)[1]
        kind = (res.error or {}).get("kind")
        res.check(assertion, kind == want, f"kind={kind}")
    elif assertion.startswith("error_code:"):
        want = assertion.split(":", 1)[1]
        code = (res.error or {}).get("code")
        res.check(assertion, code == want, f"code={code}")
    elif assertion.startswith("idempotent:"):
        res.check(assertion, True, "checked after the loop")
        res.evidence["idempotent_repeats"] = int(assertion.split(":", 1)[1])
    elif assertion.startswith("bounded:"):
        limit = float(assertion.split(":", 1)[1]) * 1000
        res.check(assertion, (res.latency_ms or 0) < limit,
                  f"{res.latency_ms}ms vs limit {int(limit)}ms")
    elif assertion == "date_changes_answer":
        pass  # handled by compare_with
    else:
        res.check(assertion, False, "unknown assertion")


async def run_idempotency(client, res: Result, case: dict, btc) -> None:
    repeats = res.evidence.get("idempotent_repeats")
    if not repeats:
        return
    phone = resolve_phone(btc, case["customer_selector"]) if "customer_selector" in case else None
    args = fill(case["args"], phone)
    seen = []
    for _ in range(repeats):
        again = await client.call_tool(case["tool"], args)
        seen.append(again.data if again.ok else {"__error__": True})
    same = all(s == res.actual for s in seen)
    for check in res.checks:
        if check["name"].startswith("idempotent:"):
            check["ok"] = same
            check["detail"] = "" if same else f"{repeats} repeats differ"


async def run_fault_case(case: dict) -> Result:
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ServerConfig

    res = Result(case)
    STUB_DIR.mkdir(parents=True, exist_ok=True)
    script = STUB_DIR / "stub_server.py"
    script.write_text(STUB_SOURCE, encoding="utf-8")

    config = ServerConfig(name="uat-stub", command=sys.executable, args=[str(script)],
                          cwd=STUB_DIR, env={})
    tool = case["fault"]
    res.tool_called = f"stub.{tool}"
    res.args_sent = {}
    correlation = f"uat-{case['id']}"
    deadline = 2.0 if tool == "stall" else 10.0

    async with CommerceMCPClient(config, timeout=30) as client:
        started = time.perf_counter()
        result = await client.call_tool(tool, {}, timeout=deadline,
                                        correlation_id=correlation)
        res.latency_ms = int((time.perf_counter() - started) * 1000)

    res.evidence = {"correlation_id": correlation, "span": result.as_span(),
                    "client_deadline_s": deadline}
    if result.error:
        res.error = {"kind": result.error.kind, "code": result.error.code,
                     "message": result.error.message[:300]}
    res.actual = result.data
    for assertion in case.get("assert") or []:
        apply_assertion(res, result, assertion, client, None, case, None)
    return res


async def run_all(selected: list[str] | None) -> dict:
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

    document = json.loads(CASES.read_text(encoding="utf-8"))
    cases = document["cases"]
    if selected:
        cases = [c for c in cases if c["id"] in selected]
        missing = set(selected) - {c["id"] for c in cases}
        if missing:
            raise SystemExit(f"unknown case id(s): {sorted(missing)}")

    btc = load_btc()
    results: list[Result] = []

    tool_cases = [c for c in cases if c["layer"] == "tool" and "tool" in c]
    fault_cases = [c for c in cases if c.get("fault")]
    agent_cases = [c for c in cases if c["layer"] == "agent"]

    if tool_cases:
        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            for case in tool_cases:
                print(f"  running {case['id']} ...", flush=True)
                try:
                    res = await run_tool_case(client, btc, case)
                    await run_idempotency(client, res, case, btc)
                except Exception as exc:  # a runner fault is not a product FAIL
                    res = Result(case)
                    res.status = "ERROR"
                    res.root_cause = f"runner error: {type(exc).__name__}: {exc}"
                res.finish()
                results.append(res)

    for case in fault_cases:
        print(f"  running {case['id']} (fault injection) ...", flush=True)
        try:
            res = await run_fault_case(case)
        except Exception as exc:
            res = Result(case)
            res.status = "ERROR"
            res.root_cause = f"runner error: {type(exc).__name__}: {exc}"
        res.finish()
        results.append(res)

    for case in agent_cases:
        res = Result(case)
        res.status = "BLOCKED"
        res.root_cause = case.get("blocked_by")
        results.append(res)

    rows = [r.as_dict() for r in results]
    counts = {status: sum(1 for r in rows if r["status"] == status)
              for status in ("PASS", "FAIL", "BLOCKED", "ERROR", "NOT RUN")}
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_root": str(ROOT),
        "oracle": "dataset/btc/eval/mock_tools.py",
        "reference_date": btc.REF,
        "call_date": document.get("call_date"),
        "interpreter": sys.executable,
        "summary": counts,
        "total": len(rows),
        "results": rows,
    }


def write_markdown(report: dict, path: Path) -> None:
    s = report["summary"]
    lines = [
        "# UAT report — commerce MCP read tools",
        "",
        f"- Thời điểm chạy: `{report['generated_at']}`",
        f"- Oracle: `{report['oracle']}` · reference_date `{report['reference_date']}`",
        f"- Interpreter: `{report['interpreter']}`",
        f"- Kết quả: **PASS {s['PASS']} · FAIL {s['FAIL']} · BLOCKED {s['BLOCKED']} "
        f"· ERROR {s['ERROR']}** trên {report['total']} case",
        "",
        "| ID | Tình huống | Tool | Kết quả | Latency | Ghi chú |",
        "|---|---|---|---:|---:|---|",
    ]
    for row in report["results"]:
        note = row["root_cause"] or row["blocked_by"] or ""
        latency = f"{row['latency_ms']} ms" if row["latency_ms"] is not None else "—"
        lines.append(
            f"| {row['id']} | {row['title']} | `{row['expected_tool'] or '—'}` "
            f"| **{row['status']}** | {latency} | {note[:90]} |"
        )
    lines += ["", "## Chi tiết", ""]
    for row in report["results"]:
        lines += [
            f"### {row['id']} — {row['title']}  ·  **{row['status']}**",
            "",
            f"- Khách nói: {row['customer_says']}",
            f"- Tiền điều kiện: {row['precondition']}",
            f"- Tool mong đợi: `{row['expected_tool'] or '—'}`",
            f"- Args mong đợi: `{json.dumps(row['expected_args'], ensure_ascii=False)}`",
            f"- Kết quả nghiệp vụ mong đợi: {row['expected_business']}",
        ]
        if row["expected_value"] is not None:
            lines.append(f"- Expected (từ BTC): `{json.dumps(row['expected_value'], ensure_ascii=False)[:400]}`")
        if row["actual_value"] is not None:
            lines.append(f"- Actual: `{json.dumps(row['actual_value'], ensure_ascii=False)[:400]}`")
        if row["error"]:
            lines.append(f"- Lỗi: `{row['error']['kind']}` / `{row['error']['code']}` — {row['error']['message'][:160]}")
        if row["checks"]:
            lines.append("- Assertion:")
            for check in row["checks"]:
                lines.append(f"  - {'PASS' if check['ok'] else 'FAIL'} `{check['name']}` {check['detail']}")
        if row["evidence"]:
            lines.append(f"- Evidence: `{json.dumps(row['evidence'], ensure_ascii=False)[:400]}`")
        if row["root_cause"]:
            lines.append(f"- Nguyên nhân: {row['root_cause']}")
        if row["blocked_by"]:
            lines.append(f"- BLOCKED bởi: {row['blocked_by']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_html(report: dict, path: Path) -> None:
    s = report["summary"]
    colour = {"PASS": "#1c7350", "FAIL": "#b4301f", "BLOCKED": "#9c5c08",
              "ERROR": "#b4301f", "NOT RUN": "#59627a"}

    def esc(value) -> str:
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False, indent=2)
        return html.escape(value)

    cards = "".join(
        f'<div class="card"><div class="n" style="color:{colour[k]}">{v}</div>'
        f'<div class="l">{k}</div></div>'
        for k, v in s.items() if k != "NOT RUN" or v
    )
    rows = []
    for row in report["results"]:
        note = row["root_cause"] or row["blocked_by"] or ""
        latency = f"{row['latency_ms']} ms" if row["latency_ms"] is not None else "—"
        detail_bits = []
        if row["expected_value"] is not None:
            detail_bits.append(f"<h4>Expected (BTC oracle)</h4><pre>{esc(row['expected_value'])}</pre>")
        if row["actual_value"] is not None:
            detail_bits.append(f"<h4>Actual</h4><pre>{esc(row['actual_value'])}</pre>")
        if row["error"]:
            detail_bits.append(f"<h4>Error</h4><pre>{esc(row['error'])}</pre>")
        if row["checks"]:
            items = "".join(
                f'<li><b style="color:{colour["PASS"] if c["ok"] else colour["FAIL"]}">'
                f'{"PASS" if c["ok"] else "FAIL"}</b> <code>{html.escape(c["name"])}</code> '
                f'{html.escape(c["detail"])}</li>' for c in row["checks"])
            detail_bits.append(f"<h4>Assertions</h4><ul>{items}</ul>")
        if row["evidence"]:
            detail_bits.append(f"<h4>Evidence</h4><pre>{esc(row['evidence'])}</pre>")
        rows.append(f"""
<tr class="r" data-status="{row['status']}">
  <td><code>{html.escape(row['id'])}</code></td>
  <td>{html.escape(row['title'] or '')}<div class="says">{html.escape(row['customer_says'] or '')}</div></td>
  <td><code>{html.escape(row['expected_tool'] or '—')}</code></td>
  <td><span class="badge" style="background:{colour[row['status']]}">{row['status']}</span></td>
  <td class="num">{latency}</td>
  <td>{html.escape(note[:120])}</td>
</tr>
<tr class="d"><td colspan="6"><details><summary>chi tiết · expected vs actual</summary>
  <div class="grid">
    <div><h4>Khách nói</h4><pre>{html.escape(row['customer_says'] or '')}</pre>
         <h4>Tiền điều kiện</h4><pre>{html.escape(row['precondition'] or '')}</pre>
         <h4>Args đã gửi</h4><pre>{esc(row['args_sent'] or {})}</pre>
         <h4>Kết quả nghiệp vụ mong đợi</h4><pre>{html.escape(row['expected_business'] or '')}</pre></div>
    <div>{''.join(detail_bits)}</div>
  </div>
</details></td></tr>""")

    path.write_text(f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>UAT — Commerce MCP</title>
<style>
:root {{ --bg:#f3f4f7; --surface:#fff; --line:#d8dce5; --fg:#161922; --muted:#59627a; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg:#11131a; --surface:#1a1d26; --line:#2d3342; --fg:#e7eaf1; --muted:#96a0b6;
           color-scheme: dark; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--bg); color:var(--fg); line-height:1.55;
  font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; padding:24px 16px }}
.wrap {{ max-width:1180px; margin:0 auto }}
h1 {{ font-size:24px; margin:0 0 4px }}
.meta {{ color:var(--muted); font-size:12.5px; margin-bottom:18px }}
.cards {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:18px }}
.card {{ background:var(--surface); border:1px solid var(--line); border-radius:4px;
  padding:12px 18px; min-width:92px }}
.card .n {{ font-size:26px; font-weight:700; font-variant-numeric:tabular-nums }}
.card .l {{ font-size:11px; letter-spacing:.08em; text-transform:uppercase; color:var(--muted) }}
.filters {{ margin-bottom:12px; display:flex; gap:8px; flex-wrap:wrap }}
button {{ font:inherit; padding:5px 12px; border:1px solid var(--line); border-radius:3px;
  background:var(--surface); color:var(--fg); cursor:pointer }}
button[aria-pressed=true] {{ border-color:var(--fg); font-weight:600 }}
table {{ width:100%; border-collapse:collapse; background:var(--surface);
  border:1px solid var(--line); border-radius:4px; overflow:hidden }}
th,td {{ text-align:left; padding:9px 11px; border-bottom:1px solid var(--line);
  vertical-align:top; font-size:13px }}
th {{ background:var(--bg); font-size:11px; text-transform:uppercase; letter-spacing:.06em }}
.num {{ text-align:right; font-variant-numeric:tabular-nums }}
.says {{ color:var(--muted); font-size:12px; margin-top:2px }}
.badge {{ color:#fff; padding:2px 9px; border-radius:10px; font-size:11px; font-weight:700 }}
tr.d td {{ padding:0 11px 10px; border-bottom:1px solid var(--line) }}
details summary {{ cursor:pointer; color:var(--muted); font-size:12px; padding:6px 0 }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:14px }}
h4 {{ margin:10px 0 4px; font-size:11.5px; text-transform:uppercase; letter-spacing:.06em;
  color:var(--muted) }}
pre {{ background:var(--bg); border:1px solid var(--line); border-radius:3px; padding:9px;
  overflow-x:auto; font-size:12px; margin:0; white-space:pre-wrap; word-break:break-word }}
code {{ font-family:ui-monospace,Menlo,Consolas,monospace; font-size:12.5px }}
ul {{ margin:4px 0; padding-left:20px }}
footer {{ margin-top:22px; color:var(--muted); font-size:12px }}
</style></head><body><div class="wrap">
<h1>UAT — Commerce MCP read tools</h1>
<div class="meta">
  {html.escape(report['generated_at'])} · oracle <code>{html.escape(report['oracle'])}</code>
  · reference_date <code>{html.escape(str(report['reference_date']))}</code>
  · {report['total']} case
</div>
<div class="cards">{cards}</div>
<div class="filters">
  <button data-f="ALL" aria-pressed="true">Tất cả</button>
  <button data-f="PASS" aria-pressed="false">PASS</button>
  <button data-f="FAIL" aria-pressed="false">FAIL</button>
  <button data-f="BLOCKED" aria-pressed="false">BLOCKED</button>
</div>
<table><thead><tr><th>ID</th><th>Tình huống</th><th>Tool</th><th>Kết quả</th>
<th class="num">Latency</th><th>Ghi chú</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<footer>
  BLOCKED không phải FAIL: xem nguyên nhân từng ca; runner này chưa nghiệm thu agent end-to-end hoặc memory.
  Mọi giá trị Expected lấy từ BTC oracle lúc chạy, không gõ tay. Số điện thoại đã mask.
</footer>
</div>
<script>
const buttons = document.querySelectorAll('.filters button');
buttons.forEach(b => b.addEventListener('click', () => {{
  buttons.forEach(x => x.setAttribute('aria-pressed', String(x === b)));
  const want = b.dataset.f;
  document.querySelectorAll('tr.r').forEach(tr => {{
    const show = want === 'ALL' || tr.dataset.status === want;
    tr.hidden = !show;
    if (tr.nextElementSibling) tr.nextElementSibling.hidden = !show;
  }});
}}));
</script>
</body></html>
""", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", help="run only this case id; repeatable")
    parser.add_argument("--list", action="store_true", help="list cases and exit")
    args = parser.parse_args()

    document = json.loads(CASES.read_text(encoding="utf-8"))
    if args.list:
        for case in document["cases"]:
            print(f"  {case['id']:<8} [{case['layer']:<5}] {case['title']}")
        return 0

    if importlib.util.find_spec("fastmcp") is None:
        print("BLOCKED: fastmcp is not importable with this interpreter.")
        print("         B owns pyproject.toml / uv.lock; ask for `uv add fastmcp`,")
        print("         or run this script with an interpreter that has fastmcp installed.")
        return 2

    print(f"UAT runner · oracle {BTC_PATH.relative_to(ROOT)}")
    report = asyncio.run(run_all(args.case))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "uat_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(report, OUT_DIR / "uat_report.md")
    write_html(report, OUT_DIR / "uat_report.html")

    s = report["summary"]
    print(f"\nPASS {s['PASS']} · FAIL {s['FAIL']} · BLOCKED {s['BLOCKED']} · ERROR {s['ERROR']}"
          f"  (trên {report['total']} case)")
    for row in report["results"]:
        if row["status"] in ("FAIL", "ERROR"):
            print(f"  {row['status']} {row['id']}: {row['root_cause']}")
    print(f"\nBáo cáo: {(OUT_DIR / 'uat_report.html').relative_to(ROOT)}"
          f"  ·  {(OUT_DIR / 'uat_report.md').relative_to(ROOT)}"
          f"  ·  {(OUT_DIR / 'uat_report.json').relative_to(ROOT)}")
    return 1 if (s["FAIL"] or s["ERROR"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
