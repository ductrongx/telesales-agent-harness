"""Prepare a fresh checkout for the API, demo and BTC evaluation.

    uv run --no-sync python scripts/setup.py            # config, RAG, Zipformer and diarization
    uv run --no-sync python scripts/setup.py --check    # check local files without downloading

ZeroTTS is prepared when both the tts and voice extras are installed.
The API key check is local and does not call the model provider.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from importlib.util import find_spec
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def _env(check: bool) -> tuple[bool, str]:
    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists():
        if check:
            return False, ".env missing: copy .env.example to .env and set your API key"
        shutil.copyfile(example, env)
        return False, ".env created from .env.example: set DEEPSEEK_API_KEY for the default model, then rerun setup"
    import yaml
    from ecommerce_callcenter_agent.api.settings import Settings

    settings = Settings.from_env()
    config_path = ROOT / settings.model_config_path
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    needed = {d["litellm_params"]["api_key"] for d in config["model_list"]
              if d["model_name"] == settings.model}
    if not needed:
        return False, f"API_MODEL alias '{settings.model}' is not defined in {config_path}"
    if not any(os.environ.get(name, "").strip() for name in needed):
        return False, f"set {' or '.join(sorted(needed))} for API_MODEL '{settings.model}'"
    return True, f"API key for '{settings.model}' present (not tested against the provider)"


def _index(check: bool) -> tuple[bool, str]:
    from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_INDEX, ensure_policy_index

    if check:
        return DEFAULT_INDEX.is_file(), f"policy index {'present' if DEFAULT_INDEX.is_file() else 'MISSING'}"
    ensure_policy_index()
    return True, f"policy index ready at {DEFAULT_INDEX.relative_to(ROOT)}"


def _zipformer(check: bool) -> tuple[bool, str]:
    from voice import setup_models
    from ecommerce_callcenter_agent.voice.config import load_voice_config

    config = replace(load_voice_config().stt, backend="zipformer")
    if not check:
        setup_models.prepare_stt(config)
    ok = setup_models.stt_model_present(config) if check else setup_models.check_stt(config)
    return ok, f"Zipformer files {'present' if ok else 'missing or unusable'} at {config.model_dir}"


def _voice(check: bool) -> tuple[bool, str]:
    has_voice = find_spec("pipecat") is not None
    has_tts = find_spec("zerotts") is not None
    install = "uv sync --locked --extra tts --extra voice"
    if not has_voice:
        return True, f"skipped: to enable hotline audio, run {install} and rerun setup"
    if not has_tts:
        return False, f"voice extra is installed but tts is missing; run {install}"
    from voice import setup_models
    from ecommerce_callcenter_agent.voice.config import load_voice_config

    config = load_voice_config()
    setup_models.check_onnx_runtime()
    if not check:
        setup_models.prepare_stt(config.stt)
    if not setup_models.stt_model_present(config.stt):
        return False, f"hotline {config.stt.backend} files missing; rerun setup without --check"
    if not setup_models.configured_zerotts_installed(config.tts):
        if check:
            return False, f"ZeroTTS files missing at {config.tts.model_dir}"
        setup_models.download_tts(config.tts.repo_id, config.tts.model_dir)
    ok = check or ((config.stt.backend.lower() == "zipformer" or setup_models.check_stt(config.stt))
                   and setup_models.check_tts(config))
    return ok, f"hotline STT={config.stt.backend}; ZeroTTS source={config.tts.model_source}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="legacy option; full setup is now the default")
    parser.add_argument("--check", action="store_true", help="report only; change nothing")
    parser.add_argument("--skip-models", action="store_true", help="prepare/check only config and policy index")
    args = parser.parse_args(argv)

    import download_models

    steps = [("config", lambda: _env(args.check)), ("index", lambda: _index(args.check))]
    if not args.skip_models:
        def model_result(line: str) -> tuple[bool, str]:
            return not line.endswith("MISSING"), line

        steps += [
            ("rag", lambda: model_result(download_models._rag(args.check, use_runtime_config=True))),
            ("asr", lambda: _zipformer(args.check)),
            ("diarization", lambda: model_result(download_models._diarization(args.check, use_runtime_config=True))),
            ("voice", lambda: _voice(args.check)),
        ]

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
    if args.skip_models:
        print("\nConfig and index ready. Model checks were skipped.")
    else:
        print("\nReady. See README.md for app startup, cross-grading, and the demo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
