"""ZeroTTS streaming benchmark for realtime voice: time to first audio chunk and real-time factor.

    python scripts/voice/bench_tts.py --threads 4,8 --out outputs/voice-tts-bench.json

Sentences are already in spoken form (what voice/tts_text.py will produce). A few WAVs are
written next to the JSON so a native speaker can rate pronunciation of numbers and names.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import prepare_cuda  # noqa: E402

SENTENCES = [
    "Dạ em chào chị Hoa ạ.",
    "Dạ, shop xin nghe ạ, em là trợ lý ảo của shop.",
    "Dạ mẫu máy lọc không khí X hiện có giá bốn triệu tám trăm chín mươi nghìn đồng ạ.",
    "Hôm mười hai tháng ba bên em có tư vấn chị mẫu máy lọc cho phòng hai mươi lăm mét vuông.",
    "Dạ chị chờ em chút, em kiểm tra giá mới nhất cho chị nhé.",
    "Dạ số điện thoại của chị là không chín tám hai, một hai ba, bốn năm sáu, đúng không ạ?",
    "Khuyến mãi tặng bộ lọc chỉ áp dụng tới hết chủ nhật này thôi ạ.",
    "Dạ size L màu trắng hiện vẫn còn hàng ạ.",
    "Đơn hàng của anh sẽ được giao trong hai đến ba ngày làm việc.",
    "Dạ bên em hỗ trợ đổi trả trong bảy ngày nếu sản phẩm còn nguyên tem ạ.",
    "Giày chạy bộ này đang giảm còn sáu trăm chín mươi nghìn đồng.",
    "Dạ em xin lỗi chị, em kiểm tra ngay đơn hàng cho chị ạ.",
    "Chị có muốn em giữ đơn và thanh toán khi nhận hàng không ạ?",
    "Dạ vâng ạ.",
    "Máy hút sữa này dùng được cho mẹ đang cho con bú ạ.",
    "Dạ em hẹn gọi lại cho chị lúc chín giờ sáng thứ hai tuần sau nhé.",
    "Tổng đơn của chị là năm triệu hai trăm nghìn đồng, miễn phí vận chuyển ạ.",
    "Dạ mẫu này lọc tốt cho phòng tới ba mươi mét vuông và có khóa trẻ em.",
    "Em chuyển máy cho nhân viên hỗ trợ chị ngay ạ, chị chờ em một chút.",
    "Dạ chị đã trao đổi với anh nhà chưa ạ, hay còn băn khoăn điểm nào để em hỗ trợ thêm?",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--threads", default="4")
    parser.add_argument("--voice", default=None, help="voice id (default: configured bot voice)")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--providers", default="CPUExecutionProvider",
                        help="comma list for onnxruntime, e.g. CUDAExecutionProvider,CPUExecutionProvider")
    parser.add_argument("--out", default=str(ROOT / "outputs" / "voice-tts-bench.json"))
    args = parser.parse_args()

    prepare_cuda()  # DLL search path for the CUDA execution provider (Windows)
    from zerotts import ZeroTTS

    config = load_voice_config()
    voice_id = args.voice or config.tts.voices["bot"]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    samples = out.with_suffix("")
    samples.mkdir(parents=True, exist_ok=True)
    report = {"voice": voice_id, "providers": args.providers, "runs": []}
    for threads in [int(t) for t in args.threads.split(",")]:
        model = ZeroTTS.from_pretrained(config.tts.model_source, cache_dir=str(config.tts.model_dir),
                                        providers=args.providers.split(","),
                                        intra_op_num_threads=threads)
        model.add_voices(config.tts.voices_dir)
        voice = model.load_voice(voice_id)
        rate = model.sample_rate
        list(model.synthesize_stream("Dạ.", voice=voice))  # warm-up
        first, rtf, totals = [], [], []
        for rep in range(args.repeat):
            for index, text in enumerate(SENTENCES):
                started = time.perf_counter()
                chunks, ttfb = [], None
                for chunk in model.synthesize_stream(text, voice=voice):
                    if ttfb is None:
                        ttfb = time.perf_counter() - started
                    chunks.append(chunk)
                total = time.perf_counter() - started
                audio = np.concatenate(chunks, axis=1)[0] if chunks else np.zeros(0, np.float32)
                duration = len(audio) / rate
                first.append(ttfb * 1000)
                totals.append(total * 1000)
                rtf.append(total / duration if duration else float("nan"))
                if rep == 0 and threads == int(args.threads.split(",")[0]) and index < 8:
                    sf.write(samples / f"{index:02d}.wav", audio, rate)
        run = {"threads": threads, "sentences": len(first),
               "ttfb_p50_ms": round(float(np.percentile(first, 50))),
               "ttfb_p95_ms": round(float(np.percentile(first, 95))),
               "total_p50_ms": round(float(np.percentile(totals, 50))),
               "rtf_p50": round(float(np.nanpercentile(rtf, 50)), 3),
               "rtf_p95": round(float(np.nanpercentile(rtf, 95)), 3)}
        report["runs"].append(run)
        print(json.dumps(run), flush=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
