"""Run end-to-end realtime hotline voice evaluation (WebRTC loopback) and score TTFA + ASR WER/CER.

    python -X utf8 scripts/eval/run_voice_eval.py                                      # full 110-turn BTC eval -> outputs/voice/eval/...
    python -X utf8 scripts/eval/run_voice_eval.py --max-calls 2 --max-turns 2          # quick 2-call smoke run
    python -X utf8 scripts/eval/run_voice_eval.py --provider cpu --out runs/voice/cpu  # compare CPU vs CUDA STT
    python -X utf8 scripts/eval/run_voice_eval.py --report-only --out runs/voice/prev  # re-score an existing turns.jsonl
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv

from ecommerce_callcenter_agent.api.services import open_services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.catalog.provider import active_catalog
from ecommerce_callcenter_agent.voice.config import DEFAULT_CONFIG_PATH, load_voice_config
from ecommerce_callcenter_agent.voice.loopback import run_suite, scripts_from_scenarios
from ecommerce_callcenter_agent.voice.report import build, load_rows, markdown


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


async def _execute_loopback(args: argparse.Namespace, out_dir: Path) -> tuple[int, str]:
    """Run WebRTC loopback calls and return (row_count, active_stt_provider)."""
    os.environ["API_CHAT_DB"] = str(out_dir / "chat.sqlite3")
    os.environ["API_MEMORY_DB"] = str(out_dir / "memory.sqlite3")
    if args.provider:
        os.environ["VOICE_STT_PROVIDER"] = args.provider
    settings = Settings.from_env()
    if args.voice_config != DEFAULT_CONFIG_PATH:
        settings = Settings.model_validate({**settings.model_dump(), "voice_config": str(args.voice_config)})

    async with open_services(settings) as services:
        voice = services.voice
        if voice is None or not voice.audio_ready:
            raise RuntimeError("Voice models are not installed; run `python scripts/voice/setup_models.py` first.")
        if args.provider:
            voice.config = dataclasses.replace(
                voice.config, stt=dataclasses.replace(voice.config.stt, provider=args.provider)
            )
        engine = await voice.audio_engine()
        active_provider = getattr(engine.stt, "active_provider", voice.config.stt.provider)
        complete = getattr(engine.tts, "complete", None) or getattr(engine.tts, "warmed", None)
        if complete is not None:
            await asyncio.wait_for(complete.wait(), 600)

        total_turns = None if args.max_calls is not None and not args.total_turns_explicit else args.total_turns
        scripts = [
            s for s in scripts_from_scenarios(args.scenarios_dir, max_turns=total_turns)
            if not args.scenario or any(part in s.scenario for part in args.scenario)
        ]
        if args.max_calls is not None:
            scripts = scripts[:args.max_calls]
        if not scripts:
            raise ValueError(f"No hotline call scripts matched in {args.scenarios_dir}")

        print(
            f"Running voice eval: {len(scripts)} call(s), concurrency={args.concurrency}, "
            f"noise_ratio={args.noise_ratio}, stt_provider={active_provider} -> {out_dir}",
            flush=True,
        )
        rows = await run_suite(
            voice,
            engine.tts,
            scripts,
            out_dir,
            concurrency=args.concurrency,
            noise_ratio=args.noise_ratio,
            seed=args.seed,
            max_turns=args.max_turns,
        )
        return len(rows), str(active_provider)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--scenarios-dir",
        type=Path,
        default=ROOT / "dataset/generated/test_set/public",
        help="Scenario JSON directory (default: dataset/generated/test_set/public)",
    )
    parser.add_argument("--out", type=Path, help="Output directory (default: outputs/voice/eval/voice-<timestamp>)")
    parser.add_argument("--voice-config", type=Path, default=DEFAULT_CONFIG_PATH, help="Path to configs/voice.yaml")
    parser.add_argument(
        "--provider",
        choices=("auto", "cuda", "cpu"),
        default=None,
        help="Override stt.provider in voice.yaml without editing the file",
    )
    parser.add_argument("--concurrency", type=int, default=2, help="Simultaneous WebRTC calls (default: 2)")
    parser.add_argument("--noise-ratio", type=float, default=0.25, help="Fraction of noisy turns (default: 0.25)")
    parser.add_argument("--seed", type=int, default=7, help="RNG seed for voice/noise sampling (default: 7)")
    parser.add_argument(
        "--total-turns",
        type=int,
        default=110,
        help="Target total customer turns across selected calls (default: 110; pass 0 for all calls)",
    )
    parser.add_argument("--max-calls", type=int, default=None, help="Cap number of calls (for quick smoke runs)")
    parser.add_argument("--max-turns", type=int, default=None, help="Cap customer turns per call (for quick smoke runs)")
    parser.add_argument("--scenario", action="append", help="Filter scenario IDs containing substring (repeatable)")
    parser.add_argument("--skip", type=int, default=3, help="Warm-up turns skipped at start of run (BTC rule: 3)")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env", help="Path to .env file (default: .env)")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Skip WebRTC execution and re-score an existing <out>/turns.jsonl",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    args.total_turns_explicit = any(tok == "--total-turns" or tok.startswith("--total-turns=") for tok in raw_argv)
    if args.total_turns == 0:
        args.total_turns = None

    if args.env_file and Path(args.env_file).is_file():
        load_dotenv(args.env_file, override=False)

    if args.report_only:
        if args.out is None or not (args.out / "turns.jsonl").is_file():
            parser.error("--report-only requires --out pointing to a directory with turns.jsonl")
        out_dir = args.out
        started = perf_counter()
        active_provider = "report_only"
    else:
        if args.out is None:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            out_dir = ROOT / "outputs/voice/eval" / f"voice-{timestamp}"
        else:
            out_dir = args.out
        if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
            parser.error(f"Output must be a new or empty directory: {out_dir}")
        if not args.scenarios_dir.is_dir():
            parser.error(f"--scenarios-dir does not exist: {args.scenarios_dir}")
        out_dir.mkdir(parents=True, exist_ok=True)
        started = perf_counter()
        voice_cfg = load_voice_config(args.voice_config)
        manifest = {
            **active_catalog().metadata(),
            "status": "running",
            "config": {
                "scenarios_dir": str(args.scenarios_dir),
                "voice_config": str(args.voice_config),
                "requested_stt_provider": args.provider or voice_cfg.stt.provider,
                "concurrency": args.concurrency,
                "noise_ratio": args.noise_ratio,
                "seed": args.seed,
                "total_turns": args.total_turns,
                "max_calls": args.max_calls,
                "max_turns": args.max_turns,
                "skip_warmup_turns": args.skip,
            },
            "environment": {
                "python": sys.version,
                "executable": sys.executable,
                "platform": platform.platform(),
                "logical_cpus": os.cpu_count(),
            },
        }
        _write_json(out_dir / "run.json", manifest)
        try:
            _, active_provider = asyncio.run(_execute_loopback(args, out_dir))
        except Exception as exc:
            manifest["status"] = "failed"
            manifest["error"] = f"{type(exc).__name__}: {exc}"
            manifest["elapsed_s"] = round(perf_counter() - started, 2)
            _write_json(out_dir / "run.json", manifest)
            print(f"Voice evaluation failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1

    rows = load_rows(out_dir)
    report = build(rows, skip=args.skip)
    report["stt_provider"] = active_provider
    _write_json(out_dir / "report.json", report)
    md = markdown(report)
    (out_dir / "report.md").write_text(md + "\n", encoding="utf-8")

    if not args.report_only:
        manifest["status"] = "completed"
        manifest["active_stt_provider"] = active_provider
        manifest["elapsed_s"] = round(perf_counter() - started, 2)
        manifest["verdict"] = report["verdict"]
        manifest["asr"] = report["asr"]
        _write_json(out_dir / "run.json", manifest)

    sys.stdout.buffer.write((md + f"\n\nArtifacts written to: {out_dir}\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
