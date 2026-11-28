"""One command to get a fresh clone ready: config, policy index and models (the hotline voice too, when installed).

    uv run --no-sync python scripts/setup.py            # everything evaluation and the demo need
    uv run --no-sync python scripts/setup.py --all      # also the speaker-diarization models
    uv run --no-sync python scripts/setup.py --check    # report only; change and download nothing

Steps, each reported as ok / fail with what to do next:

1. ``.env`` exists (copied from ``.env.example`` when missing) and the runtime model has a key.
2. The policy index is built (``outputs/rag/index.json``).
3. Local models are downloaded: Jina v3 for policy search, Whisper for ASR.
4. The hotline voice models (speech recognition and the bot's voice, about 1.1 GB) are downloaded and tried out, but only
   when the voice libraries are installed (``uv sync --extra tts --extra voice``); otherwise the step says it was skipped.

Exits non-zero while anything evaluation needs is missing.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

RUNTIME_ALIAS = "fast"


def _env(check: bool) -> tuple[bool, str]:
    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists():
        if check:
            return False, ".env missing: copy .env.example to .env and set your API key"
        shutil.copyfile(example, env)
        return False, ".env created from .env.example: set the key for API_MODEL (DEEPSEEK_API_KEY for fast), then rerun setup"
    from dotenv import load_dotenv
    import yaml

    load_dotenv(env)
    config = yaml.safe_load((ROOT / "configs" / "model.yaml").read_text(encoding="utf-8"))
    needed = {d["litellm_params"]["api_key"] for d in config["model_list"]
              if d["model_name"] == os.environ.get("API_MODEL", RUNTIME_ALIAS)}
    optional = {d["litellm_params"]["api_key"] for d in config["model_list"]} - needed
    missing = sorted(name for name in needed if not os.environ.get(name, "").strip())
    if missing:
        return False, f"set {', '.join(missing)} in .env (key for the runtime model)"
    unset = sorted(name for name in optional if not os.environ.get(name, "").strip())
    note = f"; fallback disabled, no {', '.join(unset)}" if unset else ""
    return True, f"API key for '{RUNTIME_ALIAS}' present{note}"


def _index(check: bool) -> tuple[bool, str]:
    from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_INDEX, ensure_policy_index

    if check:
        return DEFAULT_INDEX.is_file(), f"policy index {'present' if DEFAULT_INDEX.is_file() else 'MISSING'}"
    ensure_policy_index()
    return True, f"policy index ready at {DEFAULT_INDEX.relative_to(ROOT)}"


def _voice(check: bool) -> tuple[bool, str]:
    """Hotline voice: download what is missing and load every model once (scripts/voice/setup_models.py does the work)."""
    try:
        import pipecat  # noqa: F401 - installed by the `voice` extra
    except ImportError:
        return True, "skipped: voice libraries not installed (uv sync --extra tts --extra voice, then rerun, to enable the hotline voice)"
    import importlib.util

    spec = importlib.util.spec_from_file_location("voice_setup_models", ROOT / "scripts" / "voice" / "setup_models.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from ecommerce_callcenter_agent.voice.config import load_voice_config

    config = load_voice_config()
    if not check:
        if not module.stt_installed(config.stt.model_dir):
            module.download_stt(config.stt.source_repo, config.stt.model_dir)
        if not module.zerotts_installed(config.tts.model_dir):
            module.download_tts(config.tts.repo_id, config.tts.model_dir)
    if module.check_stt(config) & module.check_tts(config):
        return True, "speech recognition and the bot's voices load and run"
    return False, "see the [FAIL] lines above (python scripts/voice/setup_models.py shows the same check)"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="also download diarization models")
    parser.add_argument("--check", action="store_true", help="report only; change nothing")
    parser.add_argument("--skip-models", action="store_true", help="skip model downloads")
    args = parser.parse_args(argv)

    import download_models

    steps = [("config", lambda: _env(args.check)), ("index", lambda: _index(args.check))]
    if not args.skip_models:
        steps_voice = ("voice", lambda: _voice(args.check))
        groups = download_models.GROUPS if args.all else download_models.DEFAULT_GROUPS
        jobs = {"rag": lambda: download_models._rag(args.check),
                "asr": lambda: download_models._asr(args.check, "small"),
                "diarization": lambda: download_models._diarization(args.check)}
        for group in groups:
            def run(job=jobs[group]):
                line = job()
                return not line.endswith("MISSING"), line
            steps.append((group, run))
        steps.append(steps_voice)

    failed = 0
    for name, step in steps:
        print(f"... {name}", flush=True)
        try:
            ok, message = step()
        except Exception as error:  # noqa: BLE001 - report every step, then fail once
            ok, message = False, str(error)
        failed += not ok
        print(f"{'[ok]  ' if ok else '[FAIL]'} {name}: {message}", flush=True)
        if name == "config" and not ok and not args.check:
            break  # nothing else is useful without a key
    if failed:
        print("\nSetup incomplete; fix the [FAIL] lines above and rerun.")
        return 1
    print("\nReady. Next: README section 2 (evaluation) or section 4 (demo).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
