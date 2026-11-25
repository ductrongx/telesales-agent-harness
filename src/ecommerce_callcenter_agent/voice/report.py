"""TTFA report from loopback rows (BTC rule: end of the customer's speech → first audio byte).

p95 is the nearest rank, as in the BTC reference evaluation. The first ``skip`` turns of every call are left out
(warm-up: the first decode and first synthesis pay for graph setup).
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

TARGET_P95_MS = 2500
CALL_BRIEF_TARGET_MS = 3000
MIN_TURNS = 100
WATERFALL = (("turn_commit_ms", "chốt lượt"), ("stt_final_ms", "STT cuối"),
             ("harness_first_sentence_ms", "câu đầu (agent/đệm)"), ("tts_first_chunk_ms", "TTS chunk đầu"),
             ("first_audio_sent_ms", "byte audio đầu"))


def percentile(values: list[float], p: float) -> float | None:
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def stats(values: list[float]) -> dict:
    values = [v for v in values if v is not None]
    return {"n": len(values), "p50": percentile(values, 50), "p95": percentile(values, 95),
            "max": max(values) if values else None}


def load_rows(directory: str | Path) -> list[dict]:
    path = Path(directory) / "turns.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def usable(rows: list[dict], skip: int = 3) -> list[dict]:
    """Turns with a result, leaving out the first ``skip`` turns of the run (warm-up, BTC rule 2): the earliest
    ones in the file, which is the order calls finished in."""
    return [r for r in rows[skip:] if not r.get("error")]


def _norm_words(text: str) -> list[str]:
    from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text

    cleaned = normalize_asr_text(text or "")
    return cleaned.split() if cleaned else []


def _edit_distance(a: list[str], b: list[str]) -> int:
    if not a:
        return len(b)
    if not b:
        return len(a)
    dp = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, dp[0] = dp[0], i
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (ai != b[j - 1]))
            prev = cur
    return dp[-1]


def utterance_error_rates(reference: str, hypothesis: str) -> tuple[float | None, float | None]:
    """(WER %, CER %) for one turn under symmetric representation-only ASR normalization."""
    ref_w = _norm_words(reference)
    if not ref_w:
        return None, None
    hyp_w = _norm_words(hypothesis)
    wer = round(100.0 * _edit_distance(ref_w, hyp_w) / len(ref_w), 2)
    ref_c = list(" ".join(ref_w))
    hyp_c = list(" ".join(hyp_w))
    cer = round(100.0 * _edit_distance(ref_c, hyp_c) / len(ref_c), 2) if ref_c else None
    return wer, cer


def _asr_block(items: list[dict]) -> dict:
    """Corpus micro-averaged WER/CER across rows comparing spoken_text and asr_raw_text."""
    word_err = word_total = char_err = char_total = counted = 0
    for r in items:
        if "asr_raw_text" not in r or r.get("asr_raw_text") is None:
            continue
        if not r.get("spoken_text") and not r.get("asr_raw_text"):
            continue
        ref_text = r.get("spoken_text") or r.get("customer_text") or ""
        ref_w = _norm_words(ref_text)
        if not ref_w:
            continue
        hyp_w = _norm_words(r.get("asr_raw_text") or "")
        word_err += _edit_distance(ref_w, hyp_w)
        word_total += len(ref_w)
        ref_c = list(" ".join(ref_w))
        hyp_c = list(" ".join(hyp_w))
        char_err += _edit_distance(ref_c, hyp_c)
        char_total += len(ref_c)
        counted += 1
    if not counted or not word_total:
        return {"n": 0, "wer": None, "cer": None, "word_errors": 0, "words": 0}
    return {
        "n": counted,
        "wer": round(100.0 * word_err / word_total, 2),
        "cer": round(100.0 * char_err / char_total, 2) if char_total else None,
        "word_errors": word_err,
        "words": word_total,
    }


def build(rows: list[dict], *, skip: int = 3) -> dict:
    kept = usable(rows, skip)
    groups: dict[str, dict[str, list[dict]]] = {
        "condition": defaultdict(list), "region": defaultdict(list), "concurrent": defaultdict(list)}
    for row in kept:
        groups["condition"][row["condition"]].append(row)
        groups["region"][row["region"]].append(row)
        groups["concurrent"][str(row.get("concurrent", 1))].append(row)

    def block(items: list[dict]) -> dict:
        return {"ttfa_server": stats([r["server_ttfa_ms"] for r in items]),
                "ttfa_client": stats([r["client_ttfa_ms"] for r in items]),
                "ttfa_content": stats([r["server_ttfa_content_ms"] for r in items]),
                "asr": _asr_block(items)}

    briefs = {r["call_id"]: r["brief_ms"] for r in rows if r.get("brief_ms") is not None}
    first_kinds = defaultdict(int)
    for r in kept:
        first_kinds[(r.get("voice") or {}).get("first_sentence_kind") or "none"] += 1
    gaps = [g for r in kept for g in (r.get("gaps_ms") or [])]
    clips = [r for r in rows if r.get("turn", 0) > 0 and r.get("clip_ms")]
    report = {
        "false_cuts": {"clips": len(clips), "cut": sum(1 for r in clips if r.get("segments", 1) > 1)},
        "errors": dict(sorted({e: sum(1 for r in rows if r.get("error") == e)
                               for e in {r["error"] for r in rows if r.get("error")}}.items())),
        "dead_air": {"turns_with_gap": sum(1 for r in kept if r.get("gaps_ms")), "gaps": len(gaps),
                     "median_ms": percentile(gaps, 50), "max_ms": max(gaps) if gaps else None},
        "turns_total": len(rows), "turns_used": len(kept), "skipped_first": skip,
        "failed": sum(1 for r in rows if r.get("error")),
        "overall": block(kept),
        "asr": _asr_block(kept),
        "waterfall": {key: stats([(r.get("voice") or {}).get(key) for r in kept]) for key, _ in WATERFALL},
        "call_brief": stats(list(briefs.values())),
        "first_sentence": dict(first_kinds),
        "by": {name: {key: block(items) for key, items in sorted(group.items())} for name, group in groups.items()},
    }
    p95 = report["overall"]["ttfa_server"]["p95"]
    report["verdict"] = {
        "ttfa_p95_ms": p95, "ttfa_target_ms": TARGET_P95_MS,
        "ttfa_ok": p95 is not None and p95 <= TARGET_P95_MS,
        "call_brief_ok": (report["call_brief"]["p95"] or 0) <= CALL_BRIEF_TARGET_MS if briefs else None,
        "enough_turns": len(kept) >= MIN_TURNS,
    }
    return report


def _ms(value) -> str:
    return "—" if value is None else f"{value:,.0f}".replace(",", ".") + " ms"


def _pct(value) -> str:
    return "—" if value is None else f"{value:.2f}".replace(".", ",") + " %"


def markdown(report: dict) -> str:
    verdict, overall = report["verdict"], report["overall"]
    asr = report.get("asr") or {}
    lines = ["# Báo cáo TTFA loopback", ""]
    if not verdict["enough_turns"]:
        lines += [f"> ⚠ Chỉ có {report['turns_used']} lượt dùng được (< {MIN_TURNS}): p95 chưa đáng tin.", ""]
    lines += [f"- Lượt: {report['turns_used']} dùng / {report['turns_total']} (bỏ {report['skipped_first']} lượt đầu của lần chạy, "
              f"{report['failed']} lỗi)",
              f"- **TTFA p95 (server): {_ms(verdict['ttfa_p95_ms'])}** — mục tiêu ≤ {TARGET_P95_MS} ms: "
              f"{'ĐẠT' if verdict['ttfa_ok'] else 'CHƯA ĐẠT'}",
              f"- Call Brief p95: {_ms(report['call_brief']['p95'])} — mục tiêu ≤ {CALL_BRIEF_TARGET_MS} ms"]
    if asr.get("n"):
        lines.append(f"- **ASR (spoken vs raw): WER {_pct(asr['wer'])} | CER {_pct(asr['cer'])}** (n={asr['n']})")
    lines += ["", "## TTFA", "", "| | n | p50 | p95 | max |", "|---|---:|---:|---:|---:|"]
    for label, key in (("Server (VAD → byte đầu rời server)", "ttfa_server"),
                       ("Client (nhận được âm thanh)", "ttfa_client"),
                       ("Nội dung (bỏ câu đệm)", "ttfa_content")):
        s = overall[key]
        lines.append(f"| {label} | {s['n']} | {_ms(s['p50'])} | {_ms(s['p95'])} | {_ms(s['max'])} |")
    lines += ["", "## Từng chặng (mốc tính từ lúc khách nói xong)", "", "| Mốc | p50 | p95 |", "|---|---:|---:|"]
    for key, label in WATERFALL:
        s = report["waterfall"][key]
        lines.append(f"| {label} | {_ms(s['p50'])} | {_ms(s['p95'])} |")
    cuts = report["false_cuts"]
    lines += ["", f"Clip bị chốt lượt cắt giữa chừng thành ≥ 2 lượt: {cuts['cut']}/{cuts['clips']}"]
    if report["errors"]:
        lines += [f"Lỗi: {report['errors']}"]
    air = report["dead_air"]
    lines += ["", f"Câu đầu tiên: {report['first_sentence']}", "",
              f"Khoảng lặng ≥ 600 ms giữa lời bot: {air['gaps']} chỗ trong {air['turns_with_gap']} lượt "
              f"(trung vị {_ms(air['median_ms'])}, lớn nhất {_ms(air['max_ms'])})", ""]
    for name, title in (("condition", "Sạch / nhiễu"), ("region", "Miền"), ("concurrent", "Số cuộc song song")):
        lines += [f"## {title}", "", "| | n | TTFA p50 | TTFA p95 | nội dung p95 | WER | CER |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for key, b in report["by"][name].items():
            s = b["ttfa_server"]
            a = b.get("asr") or {}
            lines.append(f"| {key} | {s['n']} | {_ms(s['p50'])} | {_ms(s['p95'])} | {_ms(b['ttfa_content']['p95'])} "
                         f"| {_pct(a.get('wer'))} | {_pct(a.get('cer'))} |")
        lines.append("")
    return "\n".join(lines)
