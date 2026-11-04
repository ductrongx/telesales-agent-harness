"""CLI orchestration: ground truth -> model once -> one WAV per dialogue."""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from .load_data import load_data
from .model import load_model
from .synthesizer import Synthesizer, Voice

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = Path(__file__).with_name("config.yml")


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate Vietnamese dialogue WAVs from ASR ground truth.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--input", type=str, help="Ground-truth JSON; relative paths use repository root")
    parser.add_argument("--output-dir", type=str)
    parser.add_argument("--dialogue-id", action="append", help="Select an ID; repeat for multiple dialogues")
    parser.add_argument("--max-samples", type=positive_int, help="Limit pending dialogues; 0 in config means all")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"))
    parser.add_argument("--speed", type=float)
    parser.add_argument("--nfe-step", type=positive_int)
    parser.add_argument("--pause-ms", type=int)
    parser.add_argument("--overwrite", action="store_true", help="Regenerate existing WAVs")
    parser.add_argument("--dry-run", action="store_true", help="Validate input/voices and list work without loading model")
    args = parser.parse_args(argv)
    config = yaml.safe_load(args.config.read_text(encoding="utf-8-sig"))
    dataset = config["dataset"]
    generation = config.get("generation", {})
    model_config = config["model"]
    if model_config.get("vocoder", "vocos") != "vocos":
        raise ValueError("This Vietnamese F5TTS_Base checkpoint requires the vocos vocoder")
    output_dir = resolve_path(args.output_dir or dataset["output_dir"])
    dialogues = load_data(resolve_path(args.input or dataset["input_file"]), args.dialogue_id)
    resume = generation.get("resume", True) and not args.overwrite
    pending = [dialogue for dialogue in dialogues if not (resume and (output_dir / f"{dialogue.id}.wav").is_file())]
    limit = args.max_samples if args.max_samples is not None else generation.get("max_samples", 0)
    if not isinstance(limit, int) or limit < 0:
        raise ValueError("generation.max_samples must be a nonnegative integer")
    if limit:
        pending = pending[:limit]
    speed = args.speed if args.speed is not None else generation.get("speed", 1.0)
    steps = args.nfe_step if args.nfe_step is not None else generation.get("nfe_step", 32)
    pause = args.pause_ms if args.pause_ms is not None else generation.get("pause_ms", 300)
    unknown = generation.get("unknown_gender")
    if not 0 < speed <= 3 or not isinstance(steps, int) or steps < 1 or not isinstance(pause, int) or pause < 0:
        raise ValueError("Require 0 < speed <= 3, positive nfe_step, and nonnegative integer pause_ms")
    if unknown not in (None, "m", "f"):
        raise ValueError("generation.unknown_gender must be m, f, or null")
    voices = {}
    for name, row in config["reference"].items():
        path = resolve_path(row["audio"])
        text = row["text"]
        if not path.is_file() or not isinstance(text, str) or not text.strip():
            raise ValueError(f"Reference {name}: require an existing audio and its nonblank transcript")
        voices[name] = Voice(path, text)
    synthesizer = Synthesizer(None, voices, speed=speed, nfe_step=steps, pause_ms=pause, unknown_gender=unknown)
    for dialogue in pending:
        for turn in dialogue.turns:
            synthesizer.voice_for(dialogue, turn.speaker)
    print(f"Selected {len(dialogues)} dialogues; pending {len(pending)}; output: {output_dir}", flush=True)
    if args.dry_run:
        for dialogue in pending:
            print(f"{dialogue.id}: {len(dialogue.turns)} turns; C={dialogue.customer_gender}, A={dialogue.agent_gender}")
        return
    if not pending:
        return
    synthesizer.model = load_model(
        repo_id=model_config["repo_id"], cache_dir=resolve_path(model_config.get("cache_dir", ".cache/tts")),
        model_type=model_config.get("model_type", "F5TTS_Base"), device=args.device or model_config.get("device", "auto"),
    )
    for index, dialogue in enumerate(pending, start=1):
        target = output_dir / f"{dialogue.id}.wav"
        synthesizer.synthesize(dialogue, target, report=lambda message: print(message, flush=True))
        print(f"Saved {index}/{len(pending)}: {target}", flush=True)


if __name__ == "__main__":
    main()
