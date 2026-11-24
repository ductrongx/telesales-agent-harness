"""Voice ASR benchmark: decode VAD-split utterances (the realtime regime) and time each one.

Models: "small" (faster-whisper) or a CTranslate2 dir such as models/asr/phowhisper-small-ct2, made with
  ct2-transformers-converter --model vinai/PhoWhisper-small --output_dir models/asr/phowhisper-small-ct2
      --copy_files tokenizer.json preprocessor_config.json --quantization float16
GPU needs cuBLAS 12 + cuDNN 9 DLLs on PATH.

Usage: python scripts/voice/bench_asr.py --models small,models/asr/phowhisper-base-ct2 --device cuda --compute float16
       --conditions clean,noisy,phone --n 12 --out outputs/voice-asr-bench.json
"""
from __future__ import annotations

import argparse, json, random, re, sys, time, unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text  # noqa: E402
from ecommerce_callcenter_agent.voice.denoise import denoise_16k  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import prepare_cuda  # noqa: E402

prepare_cuda()                       # Windows: make the cuBLAS/cuDNN DLLs of the nvidia-* wheels loadable
from faster_whisper import WhisperModel  # noqa: E402
from faster_whisper.vad import VadOptions, get_speech_timestamps  # noqa: E402

SR = 16000


def decode_audio(path: str, sampling_rate: int = SR) -> np.ndarray:
    from math import gcd
    from scipy.signal import resample_poly
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    g = gcd(sr, sampling_rate)
    return resample_poly(x, sampling_rate // g, sr // g).astype(np.float32)


def norm(t: str) -> list[str]:
    t = normalize_asr_text(t)
    t = unicodedata.normalize("NFC", t.lower())
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip().split()


def ed(a, b) -> int:
    dp = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, len(b) + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return dp[-1]


def colored(n: int, rng, exponent: float) -> np.ndarray:
    """1/f^exponent noise (1 = pink, 2 = brown)."""
    spec = rng.standard_normal(n // 2 + 1) + 1j * rng.standard_normal(n // 2 + 1)
    f = np.arange(n // 2 + 1); f[0] = 1
    x = np.fft.irfft(spec / f ** (exponent / 2), n)
    return x / (np.std(x) + 1e-9)


def mix(sig, noise, snr_db):
    ps = np.mean(sig ** 2) + 1e-12
    pn = np.mean(noise ** 2) + 1e-12
    return sig + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))


def condition(audio: np.ndarray, kind: str, rng, babble: np.ndarray) -> np.ndarray:
    if kind == "clean":
        return audio
    if kind == "noisy":   # street-like: traffic rumble + hiss + background voices
        n = len(audio)
        street = 0.7 * colored(n, rng, 2.0) + 0.3 * colored(n, rng, 1.0)
        b = np.resize(babble, n)
        out = mix(audio, street, 10.0)
        return mix(out, b, 15.0).astype(np.float32)
    if kind == "phone":   # 8 kHz narrowband G.711-ish + weak-signal noise
        from scipy.signal import resample_poly, butter, sosfilt
        x = resample_poly(audio, 1, 2)
        sos = butter(4, [300, 3400], btype="band", fs=8000, output="sos")
        x = sosfilt(sos, x)
        x = np.sign(x) * np.log1p(255 * np.abs(np.clip(x, -1, 1))) / np.log1p(255)  # mu-law companding
        x = np.round(x * 127) / 127
        x = np.sign(x) * (np.expm1(np.abs(x) * np.log1p(255)) / 255)
        x = mix(x, colored(len(x), rng, 1.0), 20.0)
        return resample_poly(x, 2, 1).astype(np.float32)
    raise ValueError(kind)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--compute", default="float16")
    ap.add_argument("--conditions", default="clean")
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--max-utts", type=int, default=0, help="cap utterances per file (latency-only runs)")
    ap.add_argument("--audio-dir", default=str(ROOT / "dataset/generated/audio_zerotts/cloned"),
                    help="generated dialogue audio (git-ignored: point at the main checkout from a worktree)")
    ap.add_argument("--denoise", default="none", choices=["none", "rnnoise"],
                    help="noise suppression applied to the conditioned audio before VAD split + decode")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    gt = json.loads((ROOT / "dataset/generated/asr/ground_truth.json").read_text(encoding="utf-8"))["dialogues"]
    rng = random.Random(7)
    by_region: dict[str, list] = {}
    for d in gt:
        by_region.setdefault(d["customer_region"], []).append(d)
    picked = []
    for reg in sorted(by_region):
        picked += rng.sample(by_region[reg], a.n // 3)
    audio_dir = Path(a.audio_dir)
    babble = decode_audio(str(audio_dir / "S001-1.wav"), sampling_rate=SR)

    results = {"device": a.device, "compute": a.compute, "beam": a.beam, "denoise": a.denoise,
               "files": [d["id"] for d in picked], "runs": []}
    for model_name in a.models.split(","):
        t0 = time.perf_counter()
        model = WhisperModel(model_name, device=a.device, compute_type=a.compute)
        load_s = time.perf_counter() - t0
        # warm-up
        list(model.transcribe(np.zeros(SR * 2, dtype=np.float32), language="vi", beam_size=a.beam)[0])
        for cond in a.conditions.split(","):
            nrng = np.random.default_rng(11)
            S = N = Sc = Nc = 0
            lat, durs = [], []
            for d in picked:
                audio = decode_audio(str(audio_dir / f"{d['id']}.wav"), sampling_rate=SR)
                audio = condition(audio, cond, nrng, babble)
                if a.denoise == "rnnoise":
                    audio = denoise_16k(audio)
                spans = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=250, speech_pad_ms=150, max_speech_duration_s=10))
                if a.max_utts:
                    spans = spans[: a.max_utts]
                hyp = []
                for sp in spans:
                    chunk = audio[sp["start"]: sp["end"]]
                    t = time.perf_counter()
                    segs, _ = model.transcribe(chunk, language="vi", beam_size=a.beam, vad_filter=False,
                                               condition_on_previous_text=False, without_timestamps=True)
                    text = " ".join(s.text.strip() for s in segs)
                    lat.append((time.perf_counter() - t) * 1000)
                    durs.append(len(chunk) / SR)
                    hyp.append(text)
                if a.max_utts:
                    continue
                ref = norm(" ".join(t["text"] for t in d["turns"]))
                h = norm(" ".join(hyp))
                S += ed(ref, h); N += len(ref)
                rc, hc = list(" ".join(ref)), list(" ".join(h))
                Sc += ed(rc, hc); Nc += len(rc)
            lat_a = np.array(lat); dur_a = np.array(durs)
            run = {"model": model_name, "condition": cond, "denoise": a.denoise, "load_s": round(load_s, 1),
                   "utterances": len(lat), "utt_dur_p50_s": round(float(np.median(dur_a)), 2),
                   "decode_p50_ms": round(float(np.percentile(lat_a, 50))),
                   "decode_p95_ms": round(float(np.percentile(lat_a, 95))),
                   "rtf": round(float(lat_a.sum() / 1000 / dur_a.sum()), 3)}
            if N:
                run.update(wer=round(100 * S / N, 1), cer=round(100 * Sc / Nc, 1))
            results["runs"].append(run)
            print(json.dumps(run, ensure_ascii=False), flush=True)
        del model
    Path(a.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
