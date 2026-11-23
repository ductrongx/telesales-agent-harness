"""Convert official VinAI PhoWhisper-small to a local CTranslate2 int8 model.

    uv run python scripts/audio/prepare_phowhisper.py

The destination must be absent. This command downloads the public checkpoint on
first use; no API key is required. It never changes the configured ASR default.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parents[2] / "models/asr/phowhisper-small-ct2"
DEFAULT_CACHE = Path(__file__).resolve().parents[2] / "data/huggingface-cache"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="vinai/PhoWhisper-small",
                        help="Official Hugging Face checkpoint or a local Transformers directory")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE,
                        help="Writable Hugging Face cache; default is inside this repo")
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"Output already exists: {args.out}. Choose a new --out directory.")
    os.environ.setdefault("HF_HOME", str(args.cache_dir.resolve()))
    # On managed Windows machines the HTTPS proxy CA is often in the OS trust
    # store but absent from certifi. Keep certificate verification enabled.
    try:
        import truststore
    except ImportError:
        pass
    else:
        truststore.inject_into_ssl()
    from ctranslate2.converters import TransformersConverter
    converter = TransformersConverter(args.model,
                                      copy_files=["tokenizer.json", "preprocessor_config.json"])
    path = converter.convert(str(args.out), quantization="int8")
    print(f"PhoWhisper-small CTranslate2 int8 ready: {path}")


if __name__ == "__main__":
    main()
