"""One command to get a fresh clone ready: config, policy index and models.

    uv run python scripts/setup.py            # everything evaluation and the demo need
    uv run python scripts/setup.py --all      # also the speaker-diarization models
    uv run python scripts/setup.py --check    # report only; change and download nothing

Steps, each reported as ok / fail with what to do next:

1. ``.env`` exists (copied from ``.env.example`` when missing) and the runtime model has a key.
2. The policy index is built (``outputs/rag/index.json``).
3. Local models are downloaded: Jina v3 for policy search, Whisper for ASR.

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
        return False, ".env created from .env.example: open it, set OPENAI_API_KEY, rerun setup"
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
        groups = download_models.GROUPS if args.all else download_models.DEFAULT_GROUPS
        jobs = {"rag": lambda: download_models._rag(args.check),
                "asr": lambda: download_models._asr(args.check, "small"),
                "diarization": lambda: download_models._diarization(args.check)}
        for group in groups:
            def run(job=jobs[group]):
                line = job()
                return not line.endswith("MISSING"), line
            steps.append((group, run))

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
