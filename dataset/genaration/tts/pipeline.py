"""CLI orchestration: ground truth -> model once -> one WAV per dialogue."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import yaml

from .load_data import load_data
from .model import load_model
from .synthesizer import Synthesizer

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
    parser.add_argument("--pause-ms", type=int)
    parser.add_argument("--overwrite", action="store_true", help="Regenerate existing WAVs")
    parser.add_argument("--voice-pack", action="append", default=[], help="Downloaded ZeroTTS voice ZIP; repeatable")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs, routes, and pack paths without loading model")
    args = parser.parse_args(argv)
    config = yaml.safe_load(args.config.read_text(encoding="utf-8-sig"))
    dataset = config["dataset"]
    generation = config.get("generation", {})
    model_config = config["model"]
    voices_dir = resolve_path(model_config["voices_dir"]) if model_config.get("voices_dir") else None
    configured_packs = model_config.get("voice_packs", [])
    if not isinstance(configured_packs, list) or any(not isinstance(path, str) or not path.strip() for path in configured_packs):
        raise ValueError("model.voice_packs must be a list of ZIP paths")
    voice_packs = [resolve_path(path) for path in [*configured_packs, *args.voice_pack]]
    for pack in voice_packs:
        if not pack.is_file() or pack.suffix.lower() != ".zip":
            raise FileNotFoundError(f"Voice pack must be an existing ZIP file: {pack}")
    if voices_dir is not None and not (
        voices_dir.is_dir() or (voices_dir.is_file() and voices_dir.suffix.lower() == ".zip")
    ):
        raise ValueError(f"model.voices_dir must be a voice directory or ZIP: {voices_dir}")
    output_dir = resolve_path(args.output_dir or dataset["output_dir"])
    input_file = resolve_path(args.input or dataset["input_file"])
    dialogues = load_data(input_file, args.dialogue_id)
    resume = generation.get("resume", True) and not args.overwrite
    pending = [dialogue for dialogue in dialogues if not (resume and (output_dir / f"{dialogue.id}.wav").is_file())]
    limit = args.max_samples if args.max_samples is not None else generation.get("max_samples", 0)
    if not isinstance(limit, int) or limit < 0:
        raise ValueError("generation.max_samples must be a nonnegative integer")
    if limit:
        pending = pending[:limit]
    pause = args.pause_ms if args.pause_ms is not None else generation.get("pause_ms", 300)
    unknown = generation.get("unknown_gender")
    if not isinstance(pause, int) or pause < 0:
        raise ValueError("Require nonnegative integer pause_ms")
    if unknown not in (None, "m", "f"):
        raise ValueError("generation.unknown_gender must be m, f, or null")
    threads = model_config.get("num_threads", 4)
    if not isinstance(threads, int) or threads < 1:
        raise ValueError("model.num_threads must be a positive integer")
    voices = config["voices"]
    if not isinstance(voices, dict) or any(not isinstance(value, str) or not value.strip() for value in voices.values()):
        raise ValueError("voices must map role/gender keys to nonblank ZeroTTS voice names")
    synthesizer = Synthesizer(
        None, voices, pause_ms=pause, unknown_gender=unknown,
        generation_metadata={
            "config_sha256": hashlib.sha256(args.config.read_bytes()).hexdigest(),
            "input_sha256": hashlib.sha256(input_file.read_bytes()).hexdigest(),
            "model_repo_id": model_config["repo_id"],
            "model_revision": None,
            "threads": threads,
        })
    for dialogue in pending:
        synthesizer.validate_distinct_voices(dialogue)
        for turn in dialogue.turns:
            synthesizer.voice_for(dialogue, turn.speaker)
    print(f"Selected {len(dialogues)} dialogues; pending {len(pending)}; output: {output_dir}", flush=True)
    if args.dry_run:
        for dialogue in pending:
            customer = synthesizer.voice_for(dialogue, "C")
            agent = synthesizer.voice_for(dialogue, "A")
            print(f"{dialogue.id}: {len(dialogue.turns)} turns; C={customer} (gender={dialogue.customer_gender}, region={dialogue.customer_region}); A={agent} (gender=f, region=nam)")
        print("Real voice availability is checked during generation.")
        return
    importing = bool(voice_packs) or (voices_dir is not None and voices_dir.is_file())
    if not pending and not importing:
        return
    synthesizer.model = load_model(
        repo_id=model_config["repo_id"],
        model_dir=resolve_path(model_config.get("model_dir", "models/zerotts")),
        num_threads=threads,
        voices_dir=voices_dir,
        voice_packs=voice_packs,
    )
    # Resolve every selected voice before creating any output.
    synthesizer.voices = {key: synthesizer.model.load_voice(name) for key, name in voices.items()}
    for index, dialogue in enumerate(pending, start=1):
        target = output_dir / f"{dialogue.id}.wav"
        synthesizer.synthesize(dialogue, target, report=lambda message: print(message, flush=True),
                               turn_labels_output=target.with_suffix(".turns.json"))
        print(f"Saved {index}/{len(pending)}: {target}", flush=True)


if __name__ == "__main__":
    main()
