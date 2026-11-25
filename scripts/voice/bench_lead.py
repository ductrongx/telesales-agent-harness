"""How much audio to hold before playing a sentence (``tts.lead_ms``): first-audio delay against stalls.

ZeroTTS may make audio slower than it plays. The chunk arrival times of each sentence are recorded once; for every
lead the playout is then simulated: playing starts once ``lead`` ms of audio has arrived, and every moment the
player runs out of audio before the next chunk is a stall. A stall-free sentence with the smallest lead wins.

    python scripts/voice/bench_lead.py --out outputs/voice-lead-bench.json
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import prepare_cuda  # noqa: E402
from ecommerce_callcenter_agent.voice.tts import ZeroTTSProvider  # noqa: E402
from ecommerce_callcenter_agent.voice.tts_text import to_spoken  # noqa: E402

TEXTS = [
    "Dạ em chào chị ạ.", "Dạ chị chờ em một chút nhé.", "Dạ em kiểm tra giá mới nhất cho chị nhé.",
    "Dạ máy lọc không khí AirPure X hiện có giá 4.890.000đ ạ.",
    "Dạ bên em hỗ trợ đổi trả trong 7 ngày nếu sản phẩm còn nguyên tem ạ.",
    "Dạ size L màu trắng hiện vẫn còn hàng, chị muốn em giữ đơn giúp chị không ạ?",
    "Dạ đơn hàng của chị sẽ được giao trong 2 đến 3 ngày làm việc, phí giao hàng là 30.000đ ạ.",
    "Dạ khuyến mãi tặng bộ lọc chỉ áp dụng tới hết chủ nhật này, chị đặt hôm nay là được tặng luôn ạ.",
    "Dạ em xin lỗi chị, em chưa nghe rõ, chị nói lại giúp em được không ạ?",
    "Dạ em chuyển máy cho nhân viên hỗ trợ ngay đây ạ, chị giữ máy giúp em nhé.",
]


async def timeline(provider: ZeroTTSProvider, text: str) -> list[tuple[float, float]]:
    """``(arrival ms since the request, chunk duration ms)`` for each chunk."""
    started = time.perf_counter()
    out = []
    async for chunk in provider.speak(to_spoken(text), role="bot"):
        out.append(((time.perf_counter() - started) * 1000, chunk.duration_ms))
    return out


def simulate(chunks: list[tuple[float, float]], lead_ms: float) -> dict:
    """First-audio delay and total stall time when playing starts after ``lead_ms`` of audio has arrived."""
    produced, start = 0.0, None
    for arrival, duration in chunks:
        produced += duration
        if start is None and produced >= lead_ms:
            start = arrival
    if start is None:                                   # shorter than the lead: plays when it is all there
        start = chunks[-1][0]
    clock, stalls, played = start, 0.0, 0.0              # clock: when the player is ready for the next chunk
    for arrival, duration in chunks:
        if arrival > clock:                              # the chunk was not there yet
            if played > 0:
                stalls += arrival - clock
            clock = arrival
        clock += duration
        played += duration
    return {"first_audio_ms": start, "stall_ms": stalls}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--leads", default="0,100,200,300,450,600,900")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--max-chunk-frames", type=int, default=None, help="ZeroTTS chunk cap in 80 ms frames")
    parser.add_argument("--first-chunk-frames", type=int, default=None)
    parser.add_argument("--out", default=str(ROOT / "outputs" / "voice-lead-bench.json"))
    args = parser.parse_args()
    prepare_cuda()
    tts_config = load_voice_config().tts
    overrides = {k: v for k, v in (("max_chunk_frames", args.max_chunk_frames),
                                   ("first_chunk_frames", args.first_chunk_frames)) if v is not None}
    provider = ZeroTTSProvider(dataclasses.replace(tts_config, **overrides))
    await provider.load()
    await timeline(provider, "Dạ.")                      # warm-up
    runs = []
    for _ in range(args.repeat):
        for text in TEXTS:
            runs.append((text, await timeline(provider, text)))
    summary = []
    for lead in (float(x) for x in args.leads.split(",")):
        sims = [simulate(chunks, lead) for _, chunks in runs]
        first = [s["first_audio_ms"] for s in sims]
        stalls = [s["stall_ms"] for s in sims]
        summary.append({"lead_ms": lead, "first_audio_p50_ms": round(float(np.percentile(first, 50))),
                        "first_audio_p95_ms": round(float(np.percentile(first, 95))),
                        "stall_free_sentences": f"{sum(1 for x in stalls if x < 50)}/{len(stalls)}",
                        "stall_p50_ms": round(float(np.percentile(stalls, 50))),
                        "stall_p95_ms": round(float(np.percentile(stalls, 95)))})
    rtf = [sum(d for _, d in c) and c[-1][0] / sum(d for _, d in c) for _, c in runs]
    result = {"sentences": len(runs), "rtf_p50": round(float(np.percentile(rtf, 50)), 2),
              "rtf_p95": round(float(np.percentile(rtf, 95)), 2),
              "ttfb_p50_ms": round(float(np.percentile([c[0][0] for _, c in runs], 50))), "leads": summary}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
