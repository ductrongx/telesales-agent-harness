"""Where a turn's time goes: LLM calls, tool calls and the rest, per turn.

Runs ``run_eval.py`` unchanged, with timers patched around the LLM client, the MCP
client and the agent runtime. Nothing in the agent is edited, so the numbers are those of
the code under test.

    uv run python scripts/eval/latency_breakdown.py --log runs/latency/x/timing.jsonl -- \
        --scenarios <dir> --configs full --workers 1 --out runs/latency/x
    uv run python scripts/eval/latency_breakdown.py --summary runs/latency/x/timing.jsonl

Use ``--workers 1``: events are grouped by order (each ``turn`` event closes the events
before it), because turn ids such as ``call_1-t1`` repeat across scenarios.
"""
from __future__ import annotations

import argparse
import collections
import inspect
import json
import runpy
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _caller() -> str:
    """The first frame in the agent package that is not the LLM client itself."""
    for frame in inspect.stack()[2:]:
        path = frame.filename.replace("\\", "/")
        if "ecommerce_callcenter_agent/" in path and "/llm/client.py" not in path:
            return path.split("ecommerce_callcenter_agent/")[-1] + ":" + frame.function
    return "?"


def _usage(response) -> dict:
    try:
        usage = response.usage
    except AttributeError:
        return {}
    prompt = getattr(usage, "prompt_tokens_details", None)
    return {"in": getattr(usage, "prompt_tokens", None),
            "out": getattr(usage, "completion_tokens", None),
            "cached": getattr(prompt, "cached_tokens", None) if prompt else None}


def _dump_request(dump_dir: Path, index: int, who: str, kwargs: dict) -> None:
    """Save what an orchestrator call sent, to compare consecutive requests (prompt cache)."""
    payload = {"caller": who, "messages": kwargs.get("messages"), "tools": kwargs.get("tools")}
    dump_dir.mkdir(parents=True, exist_ok=True)
    (dump_dir / f"{index:04d}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def compare_dumps(dump_dir: Path) -> None:
    """For each pair of consecutive dumps: where the requests first differ."""
    files = sorted(dump_dir.glob("*.json"))
    for before, after in zip(files, files[1:]):
        a = json.loads(before.read_text(encoding="utf-8"))
        b = json.loads(after.read_text(encoding="utf-8"))
        tools_same = json.dumps(a["tools"], sort_keys=True) == json.dumps(b["tools"], sort_keys=True)
        tools_order = [t["function"]["name"] for t in a["tools"] or []] == \
                      [t["function"]["name"] for t in b["tools"] or []]
        first_diff = next((i for i, (x, y) in enumerate(zip(a["messages"], b["messages"])) if x != y),
                          min(len(a["messages"]), len(b["messages"])))
        same_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in a["messages"][:first_diff])
        print(f"{before.stem}->{after.stem}: tools giống={tools_same} (thứ tự giống={tools_order}), "
              f"message khác đầu tiên #{first_diff} (role={b['messages'][first_diff]['role'] if first_diff < len(b['messages']) else '-'}), "
              f"tiền tố giống ~{same_chars} ký tự")


def install(log_path: Path, dump_dir: Path | None = None) -> None:
    from ecommerce_callcenter_agent.agent import runtime as rt
    from ecommerce_callcenter_agent.llm import client as llmc
    from ecommerce_callcenter_agent.tools import mcp_client

    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "w", encoding="utf-8")

    def emit(kind: str, label: str, started: float, **extra) -> None:
        ms = int((time.perf_counter() - started) * 1000)
        log.write(json.dumps({"kind": kind, "label": label, "ms": ms, **extra},
                             ensure_ascii=False) + "\n")
        log.flush()

    original_acompletion = llmc.LLMClient.acompletion

    dumped = [0]

    async def acompletion(self, *args, **kwargs):
        who, started, response = _caller(), time.perf_counter(), None
        if dump_dir is not None and "orchestrator" in who:
            dumped[0] += 1
            _dump_request(dump_dir, dumped[0], who, kwargs)
        try:
            response = await original_acompletion(self, *args, **kwargs)
            return response
        finally:
            emit("llm", who, started, **_usage(response))

    original_completion = llmc.LLMClient.completion

    def completion(self, *args, **kwargs):
        who, started = _caller(), time.perf_counter()
        try:
            return original_completion(self, *args, **kwargs)
        finally:
            emit("llm_sync", who, started)

    original_call_tool = mcp_client.CommerceMCPClient.call_tool

    async def call_tool(self, name, *args, **kwargs):
        started = time.perf_counter()
        try:
            return await original_call_tool(self, name, *args, **kwargs)
        finally:
            emit("tool", name, started)

    def timed_turn(method_name: str):
        original = getattr(rt.AgentRuntime, method_name)

        async def wrapped(self, *args, **kwargs):
            started = time.perf_counter()
            try:
                return await original(self, *args, **kwargs)
            finally:
                emit("turn", method_name, started)
        return wrapped

    llmc.LLMClient.acompletion = acompletion
    llmc.LLMClient.completion = completion
    mcp_client.CommerceMCPClient.call_tool = call_tool
    rt.AgentRuntime.run = timed_turn("run")
    rt.AgentRuntime.continue_session = timed_turn("continue_session")


def summarize(log_path: Path) -> None:
    events = [json.loads(line) for line in open(log_path, encoding="utf-8") if line.strip()]
    turns, pending = [], []
    for event in events:
        if event["kind"] == "turn":
            turns.append((event, pending))
            pending = []
        else:
            pending.append(event)
    if not turns:
        print("Không có lượt nào trong log.")
        return
    total_ms = sum(turn["ms"] for turn, _ in turns)
    by_part, count = collections.Counter(), collections.Counter()
    rounds = []
    for _, parts in turns:
        rounds.append(sum(1 for e in parts if e["kind"] == "llm" and "orchestrator" in e["label"]))
        for e in parts:
            key = f"{e['kind']}:{e['label'].split(':')[-1]}"
            by_part[key] += e["ms"]
            count[key] += 1
    latencies = sorted(turn["ms"] for turn, _ in turns)
    p95 = latencies[min(len(latencies) - 1, int(round(0.95 * (len(latencies) - 1))))]
    print(f"Lượt: {len(turns)}   p50 {statistics.median(latencies) / 1000:.1f} s   "
          f"p95 {p95 / 1000:.1f} s   max {latencies[-1] / 1000:.1f} s")
    print(f"Vòng orchestrator mỗi lượt: trung bình {statistics.mean(rounds):.2f}, tối đa {max(rounds)}")
    print(f"{'Thành phần':40} {'số lần':>7} {'TB (s)':>8} {'% thời gian':>12}")
    for key, ms in by_part.most_common():
        print(f"{key:40} {count[key]:7d} {ms / count[key] / 1000:8.2f} {ms / total_ms * 100:11.1f}%")
    print(f"{'phần còn lại':40} {'':7} {'':8} {(total_ms - sum(by_part.values())) / total_ms * 100:11.1f}%")
    llm = [e for e in events if e["kind"] == "llm" and e.get("in")]
    for label in sorted({e["label"] for e in llm}):
        rows = [e for e in llm if e["label"] == label]
        tokens_in = sum(e["in"] for e in rows)
        cached = sum(e.get("cached") or 0 for e in rows)
        print(f"token {label}: vào TB {tokens_in // len(rows)}, ra TB "
              f"{sum(e.get('out') or 0 for e in rows) // len(rows)}, cache {cached / tokens_in * 100:.0f}%")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles default to cp1252, which cannot print Vietnamese.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", type=Path, help="ghi log sự kiện vào file này rồi chạy run_eval")
    parser.add_argument("--summary", type=Path, help="chỉ in bảng tổng hợp từ một log có sẵn")
    parser.add_argument("--dump-requests", type=Path,
                        help="lưu payload mỗi lời gọi orchestrator vào thư mục này (chẩn đoán cache)")
    parser.add_argument("--compare", type=Path, help="so sánh các payload đã lưu trong thư mục này")
    parser.add_argument("run_eval_args", nargs=argparse.REMAINDER,
                        help="tham số cho run_eval.py, đặt sau dấu --")
    args = parser.parse_args()
    if args.summary:
        summarize(args.summary)
        return 0
    if args.compare:
        compare_dumps(args.compare)
        return 0
    if not args.log:
        parser.error("cần --log, --summary hoặc --compare")
    sys.path.insert(0, str(REPO_ROOT))
    install(args.log, args.dump_requests)
    forwarded = [a for a in args.run_eval_args if a != "--"]
    sys.argv = [str(REPO_ROOT / "run_eval.py"), *forwarded]
    try:
        runpy.run_path(str(REPO_ROOT / "run_eval.py"), run_name="__main__")
    except SystemExit as exit_:
        code = exit_.code or 0
    else:
        code = 0
    summarize(args.log)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
