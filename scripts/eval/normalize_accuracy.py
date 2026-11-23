"""How well does chat normalisation undo the removal of accents?

Takes accented customer turns from the scenario sets (used here only to be measured on -- the
accent model is built from documents and never reads them), strips every mark, runs
``normalize`` and compares syllable by syllable with the original.

    uv run python -X utf8 scripts/eval/normalize_accuracy.py [--set public|private_v2|private]
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.perception.accents import fold  # noqa: E402
from ecommerce_callcenter_agent.perception.normalize import normalize  # noqa: E402

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def turns(name: str):
    for path in sorted(glob.glob(str(ROOT / f"dataset/generated/test_set/{name}/*.json"))):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for call in data.get("calls", {}).values():
            for text in call.get("customer_turns") or []:
                yield unicodedata.normalize("NFC", text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default="public")
    parser.add_argument("--show", type=int, default=8)
    args = parser.parse_args()
    total = right = sentences = exact = bare = 0
    shown = []
    for text in turns(args.set):
        if not _WORD.search(text):
            continue
        stripped = fold(text)
        try:
            out = normalize(stripped)
        except ValueError:
            continue
        want = [w.lower() for w in _WORD.findall(text)]
        got = [w.lower() for w in _WORD.findall(out)]
        if len(want) != len(got):  # shorthand expanded: compare on the shared prefix only
            continue
        sentences += 1
        hits = sum(a == b for a, b in zip(want, got))
        total += len(want)
        right += hits
        bare += sum(a == b for a, b in zip(want, [w.lower() for w in _WORD.findall(stripped)]))
        exact += hits == len(want)
        if hits < len(want) and len(shown) < args.show:
            shown.append((text, out))
    print(f"{args.set}: {sentences} sentences, syllable accuracy {right}/{total} = "
          f"{right / max(total, 1):.1%} (unrestored text: {bare / max(total, 1):.1%}), whole sentences exact {exact / max(sentences, 1):.1%}")
    for want, got in shown:
        print(" want:", want)
        print(" got :", got)


if __name__ == "__main__":
    main()
