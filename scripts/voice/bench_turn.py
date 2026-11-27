"""End-of-turn benchmark: false cuts inside a hesitation, and how long a real end of turn takes to commit.

Each sample is one customer turn from the generated dialogues, split at a clause boundary into A and B,
synthesized by ZeroTTS in a voice of the customer's region (3 regions), and played as

    A  +  pause (300-900 ms, planted)  +  B  +  2.5 s of silence

The pause is a hesitation inside the turn, so a commit before B starts is a **false cut**; the commit after
B is the **true end**, and its ``endpoint_ms`` is what the customer waits on top of the audio.
Silero VAD, Smart Turn v3 and PhoWhisper base are the real models; time is counted in samples, so the run is
faster than real time with the same decisions as live (voice/turn.py).

    python scripts/voice/bench_turn.py --n 12 --out outputs/voice-turn-bench.json
    python scripts/voice/bench_turn.py --n 8 --grid --out outputs/voice-turn-grid.json
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import itertools
import json
import random
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ecommerce_callcenter_agent.voice.config import load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.denoise import denoise_16k  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import prepare_cuda  # noqa: E402

SR = 16000
REGION_VOICE = {"bac": "scrLAi6oWfqId99l7yt6", "trung": "gmelhwHQFKAzmobB8eSo", "nam": "anhquan"}
TRAILING_S = 2.5
FRAME = 320  # 20 ms, what WebRTC delivers


def to_spoken_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


#: Where the customer hesitates. ``sentence``: after a full sentence (the pause is a real end as far as
#: anyone can tell; reported for reference, not counted as a failure). ``clause``: after a comma.
#: ``phrase``: inside a clause, where the sentence is plainly unfinished.
KINDS = ("clause", "phrase", "sentence")


def split_turn(text: str, kind: str, rng: random.Random) -> tuple[str, str] | None:
    """Two halves of a turn, each at least 4 words, cut where ``kind`` says; the cut nearest the middle."""
    if kind == "sentence":
        cuts = [m.end() for m in re.finditer(r"[.?!]\s", text)]
    elif kind == "clause":
        cuts = [m.end() for m in re.finditer(r"[,;]\s", text)]
    else:
        words = text.split()
        cuts, position = [], 0
        for index, word in enumerate(words[:-1]):
            position += len(word) + 1
            if not re.search(r"[,;.?!]$", word) and 4 <= index + 1 <= len(words) - 4:
                cuts.append(position)
    best = None
    for end in cuts:
        a, b = text[:end].strip(" ,;"), text[end:].strip()
        if len(a.split()) >= 4 and len(b.split()) >= 4:
            score = abs(len(a) - len(b)) + (rng.random() * 8 if kind == "phrase" else 0)
            if best is None or score < best[0]:
                best = (score, a, b)
    return None if best is None else (best[1], best[2])


def synthesize(model, voice, text: str) -> np.ndarray:
    parts = [np.asarray(s, np.float32).reshape(-1) for s in model.synthesize_stream(text, voice=voice)]
    from scipy.signal import resample_poly

    rate = int(getattr(model, "sample_rate", 48000))
    audio = np.concatenate(parts)
    return resample_poly(audio, SR, rate).astype(np.float32) if rate != SR else audio


def build_samples(args) -> list[dict]:
    cache = Path(args.clips)
    cache.mkdir(parents=True, exist_ok=True)
    gt = json.loads((ROOT / "dataset/generated/asr/ground_truth.json").read_text(encoding="utf-8"))["dialogues"]
    rng = random.Random(args.seed)
    model = voices = None
    samples = []
    for kind in KINDS:
        chosen: dict[str, list] = {r: [] for r in REGION_VOICE}
        for d in gt:
            for turn in d["turns"]:
                if turn["speaker"] != "C" or d["customer_region"] not in chosen:
                    continue
                halves = split_turn(to_spoken_text(turn["text"]), kind, rng)
                if halves:
                    chosen[d["customer_region"]].append((f"{d['id']}-{turn['idx']}", *halves))
        for region, rows in chosen.items():
            for key, a, b in rng.sample(rows, min(args.n, len(rows))):
                # The whole turn is synthesized once, so it keeps one natural prosody; the hesitation is
                # silence inserted into the waveform. (Two halves synthesized apart would each end like a
                # finished sentence, and Smart Turn would rightly call the first one complete.)
                path = cache / f"{region}-{key}.wav"
                if not path.exists():
                    if model is None:
                        model, voices = load_tts()
                    sf.write(path, synthesize(model, voices[region], f"{a} {b}"), SR)
                clip = sf.read(path, dtype="float32")[0]
                cut = quietest_near(clip, len(a) / (len(a) + len(b) + 1))
                pause_ms = rng.randint(300, 900)
                samples.append({"id": f"{region}-{kind}-{key}", "region": region, "kind": kind, "a": a, "b": b,
                                "pause_ms": pause_ms,
                                "audio": [clip[:cut], np.zeros(int(pause_ms * SR / 1000), np.float32), clip[cut:],
                                          np.zeros(int(TRAILING_S * SR), np.float32)],
                                "a_end_ms": round(cut * 1000 / SR)})
    return samples


def quietest_near(clip: np.ndarray, fraction: float, search_ms: int = 300) -> int:
    """Sample index of the quietest 20 ms within ``search_ms`` of where ``fraction`` of the text has been said."""
    frame = SR // 50
    target = int(len(clip) * fraction)
    lo, hi = max(frame, target - search_ms * SR // 1000), min(len(clip) - frame, target + search_ms * SR // 1000)
    best, best_energy = target, float("inf")
    for start in range(lo, hi, frame // 2):
        energy = float(np.mean(clip[start:start + frame] ** 2))
        if energy < best_energy:
            best, best_energy = start + frame // 2, energy
    return best


def load_tts():
    from zerotts import ZeroTTS

    cfg = load_voice_config().tts
    prepare_cuda()
    model = ZeroTTS.from_pretrained(cfg.model_source, cache_dir=str(cfg.model_dir),
                                    providers=["CPUExecutionProvider"], intra_op_num_threads=cfg.num_threads)
    model.add_voices(cfg.voices_dir)
    return model, {r: model.load_voice(v) for r, v in REGION_VOICE.items()}


def condition_audio(sample: dict, args, rng) -> np.ndarray:
    audio = np.concatenate(sample["audio"]).astype(np.float32)
    if args.condition != "clean":
        import bench_asr

        babble = sample["audio"][0]
        audio = bench_asr.condition(audio, args.condition, rng, babble)
    if args.denoise == "rnnoise":                    # VAD and STT both hear the cleaned audio
        audio = denoise_16k(audio)
    return audio


def detect_audio(audio: np.ndarray, args) -> np.ndarray | None:
    """What the VAD hears when only it gets the cleaned copy (STT keeps the original)."""
    if args.denoise == "vad-only":
        return denoise_16k(audio)
    return None


class Memo:
    """Model answers depend on the stream so far, not on the thresholds: reuse them across a grid."""

    def __init__(self, inner):
        self.inner, self.table = inner, {}

    def key(self, sample_id, audio):
        return sample_id, len(audio)

    async def call(self, sample_id, audio, *a, **kw):
        k = self.key(sample_id, audio)
        if k not in self.table:
            self.table[k] = await self.inner(audio, *a, **kw)
        return self.table[k]


def to_pcm16(audio: np.ndarray) -> np.ndarray:
    return np.clip(audio * 32767, -32768, 32767).astype(np.int16)


async def run_sample(sample, pcm16, detect16, turn_cfg, stt_cfg, vad, smart, stt):
    from ecommerce_callcenter_agent.voice.turn import Commit, TurnManager

    vad.reset()

    async def transcribe(audio, *, call_id, final, generation):
        return await stt.call(sample["id"], audio, call_id=call_id, final=final, generation=generation)

    async def smart_turn(audio):
        return await smart.call(sample["id"], audio)

    tm = TurnManager(turn_cfg, stt_cfg, vad, smart_turn, transcribe, call_id=sample["id"], settle=True)
    events = []
    for start in range(0, len(pcm16), FRAME):
        events += await tm.feed(pcm16[start:start + FRAME],
                                None if detect16 is None else detect16[start:start + FRAME])
    events += await tm.drain()
    tm.close()
    commits = [e for e in events if isinstance(e, Commit)]
    b_start = sample["a_end_ms"] + sample["pause_ms"]
    false_cuts = [c for c in commits if c.speech_end_ms < b_start - 50]
    final = [c for c in commits if c.speech_end_ms >= b_start - 50]
    # ``planted``: the commit landed in the inserted pause. ``natural``: the TTS voice's own breath at a
    # comma was long enough to open the check, earlier in the turn.
    planted = [c for c in false_cuts if c.speech_end_ms >= sample["a_end_ms"] - 100]
    return {"id": sample["id"], "region": sample["region"], "kind": sample["kind"],
            "tail": " ".join(sample["a"].split()[-3:]), "pause_ms": sample["pause_ms"],
            "false_cut": bool(false_cuts), "planted_cut": bool(planted), "committed": bool(final),
            "endpoint_ms": final[-1].endpoint_ms if final else None,
            "smart_turn": final[-1].smart_turn if final else None}


def summarize(rows: list[dict]) -> dict:
    def block(items):
        eps = [r["endpoint_ms"] for r in items if r["endpoint_ms"] is not None]
        return {"n": len(items),
                "false_cut_pct": round(100 * sum(r["false_cut"] for r in items) / max(1, len(items)), 1),
                "planted_cut_pct": round(100 * sum(r["planted_cut"] for r in items) / max(1, len(items)), 1),
                "missed_pct": round(100 * sum(not r["committed"] for r in items) / max(1, len(items)), 1),
                "endpoint_p50_ms": round(float(np.percentile(eps, 50))) if eps else None,
                "endpoint_p95_ms": round(float(np.percentile(eps, 95))) if eps else None}
    # The headline excludes ``sentence``: a pause after a full sentence is a real end as far as anyone can tell.
    counted = [r for r in rows if r["kind"] != "sentence"]
    out = {"all": block(counted)}
    for kind in KINDS:
        out[kind] = block([r for r in rows if r["kind"] == kind])
    for region in sorted({r["region"] for r in rows}):
        out[region] = block([r for r in counted if r["region"] == region])
    return out


async def main_async(args) -> None:
    from ecommerce_callcenter_agent.voice.stt import ZipformerSTT
    from ecommerce_callcenter_agent.voice.turn import SileroActivity, SmartTurnV3

    cfg = load_voice_config()
    prepare_cuda()
    samples = build_samples(args)
    print(f"{len(samples)} samples", flush=True)
    stt_model = ZipformerSTT(cfg.stt)
    await stt_model.load()
    stt, smart = Memo(stt_model.transcribe), Memo(SmartTurnV3())
    vad = SileroActivity()
    nrng = np.random.default_rng(5)
    clips = []
    for s in samples:
        audio = condition_audio(s, args, nrng)
        detect = detect_audio(audio, args)
        clips.append((s, to_pcm16(audio), None if detect is None else to_pcm16(detect)))

    if args.grid:
        configs = [dataclasses.replace(cfg.turn, commit_confident_ms=c, commit_max_ms=m, smart_turn_threshold=t)
                   for c, m, t in itertools.product((200, 350, 500, 700, 900), (1000, 1300, 1600), (0.5, 0.95))]
    else:
        configs = [cfg.turn]
    report = []
    for turn_cfg in configs:
        rows = [await run_sample(s, pcm, det, turn_cfg, cfg.stt, vad, smart, stt) for s, pcm, det in clips]
        summary = summarize(rows)
        report.append({"turn": dataclasses.asdict(turn_cfg), "summary": summary, "rows": rows if not args.grid else []})
        a = summary["all"]
        print(f"confident={turn_cfg.commit_confident_ms} max={turn_cfg.commit_max_ms} "
              f"thr={turn_cfg.smart_turn_threshold}: false_cut={a['false_cut_pct']}% planted={a['planted_cut_pct']}% "
              f"(clause {summary['clause']['planted_cut_pct']}%, phrase {summary['phrase']['planted_cut_pct']}%, "
              f"sentence {summary['sentence']['planted_cut_pct']}%) missed={a['missed_pct']}% "
              f"endpoint p50={a['endpoint_p50_ms']} p95={a['endpoint_p95_ms']}", flush=True)
    stt_model.close()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"condition": args.condition, "denoise": args.denoise,
                                          "samples": len(clips), "results": report}, ensure_ascii=False, indent=2),
                              encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12, help="samples per region")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--condition", default="clean", choices=["clean", "noisy", "phone"])
    ap.add_argument("--denoise", default="none", choices=["none", "rnnoise", "vad-only"],
                    help="rnnoise: VAD and STT hear cleaned audio; vad-only: only the VAD does")
    ap.add_argument("--grid", action="store_true", help="sweep commit_confident_ms x commit_max_ms x threshold")
    ap.add_argument("--clips", default=str(ROOT / "outputs" / "voice-turn-clips"))
    ap.add_argument("--out", default=str(ROOT / "outputs" / "voice-turn-bench.json"))
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
