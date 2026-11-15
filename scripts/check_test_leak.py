"""Fail if runtime code contains material from the held-out test set.

A rule that only works because it names a test's SKU, order id, promotion code or a
customer's exact sentence is overfitting, whatever it is called. This check makes that
visible in CI: it collects those identifiers and sentences from ``dataset/btc/test_set``
(and any extra directories given) and searches ``src/`` for them.

Exit code 1 lists every hit. Catalog SKUs that also appear in the public catalog are still
reported: code must look products up, never name them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEST_DIRS = [ROOT / "dataset" / "btc" / "test_set"]
SKU = re.compile(r"\bSKU-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
ORDER = re.compile(r"\bOD\d{5,}\b")
PROMO = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")
MIN_SENTENCE_WORDS = 6


def _fold(text: str) -> str:
    text = text.casefold().replace("đ", "d")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def collect(test_dirs: list[Path]) -> tuple[set[str], set[str]]:
    identifiers: set[str] = set()
    sentences: set[str] = set()
    for directory in test_dirs:
        for path in directory.rglob("*.json"):
            data = json.loads(path.read_text(encoding="utf8"))
            for text in _strings(data):
                identifiers.update(SKU.findall(text))
                identifiers.update(ORDER.findall(text))
                identifiers.update(code for code in PROMO.findall(text) if not code.startswith("SKU-")
                                   and not code.startswith("SAMPLE-"))
            for call in (data.get("calls") or {}).values():
                for key in ("customer_turns", "customer_turns_asr"):
                    for turn in call.get(key) or []:
                        for part in re.split(r"(?<=[.!?,])\s+", turn):
                            folded = _fold(part)
                            if len(folded.split()) >= MIN_SENTENCE_WORDS:
                                sentences.add(folded)
    return identifiers, sentences


def scan(source: Path, identifiers: set[str], sentences: set[str]) -> list[tuple[str, str]]:
    hits = []
    for path in sorted(source.rglob("*.py")):
        text = path.read_text(encoding="utf8")
        relative = str(path.relative_to(ROOT))
        for identifier in sorted(identifiers):
            if re.search(rf"(?<![\w-]){re.escape(identifier)}(?![\w-])", text):
                hits.append((relative, identifier))
        folded = _fold(text)
        for sentence in sorted(sentences):
            if sentence in folded:
                hits.append((relative, f"sentence: {sentence[:60]}"))
    return hits


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--src", default=str(ROOT / "src"))
    parser.add_argument("--test-dir", action="append", default=None,
                        help="held-out directory to protect (repeatable)")
    args = parser.parse_args(argv)
    test_dirs = [Path(p) for p in args.test_dir] if args.test_dir else DEFAULT_TEST_DIRS
    identifiers, sentences = collect(test_dirs)
    hits = scan(Path(args.src), identifiers, sentences)
    for path, what in hits:
        print(f"LEAK {path}: {what}")
    print(f"checked {len(identifiers)} identifiers and {len(sentences)} sentences: {len(hits)} leak(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
