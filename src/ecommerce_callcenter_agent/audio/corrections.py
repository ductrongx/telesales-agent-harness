"""Product-name correction through canonical-name pronunciation regex patterns."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata


DEFAULT_CORRECTIONS_PATH = Path(__file__).resolve().parents[3] / "configs" / "asr_product_patterns.json"
_DIGITS = re.compile(r"\d+")


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _json_object(pairs: list[tuple[str, str]]) -> dict[str, str]:
    result = {}
    for canonical, pattern in pairs:
        if canonical in result:
            raise ValueError("product correction dictionary contains a duplicate canonical name")
        result[canonical] = pattern
    return result


class ProductNameCorrector:
    """Apply declared pronunciation regexes without fuzzy matching or cascading."""

    def __init__(self, patterns: dict[str, str]):
        if not isinstance(patterns, dict) or not patterns:
            raise ValueError("product correction patterns must be a nonempty JSON object")
        self._compiled: list[
            tuple[str, str, re.Pattern[str], re.Pattern[str]]
        ] = []
        for canonical, expression in patterns.items():
            if (not isinstance(canonical, str) or not canonical.strip()
                    or not isinstance(expression, str) or not expression.strip()):
                raise ValueError("product correction names and patterns must be nonblank strings")
            target = unicodedata.normalize("NFC", canonical).strip()
            try:
                validation_pattern = re.compile(expression, re.IGNORECASE)
                if validation_pattern.match(""):
                    raise ValueError(
                        f"product correction regex for {canonical!r} matches empty text"
                    )
                compiled = re.compile(
                    r"(?<!\w)(?:" + expression + r")(?!\w)", re.IGNORECASE
                )
                canonical_expression = r"(?<!\w)(?:" + r"\s+".join(
                    re.escape(part) for part in target.split()
                ) + r")(?!\w)"
                canonical_pattern = re.compile(canonical_expression, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"invalid regex for product correction {canonical!r}: {exc}") from exc
            self._compiled.append((target, _key(target), compiled, canonical_pattern))

    @classmethod
    def from_json(cls, path: Path) -> ProductNameCorrector:
        with Path(path).open("r", encoding="utf-8-sig") as stream:
            patterns = json.load(stream, object_pairs_hook=_json_object)
        return cls(patterns)

    def correct(self, text: str) -> str:
        original = unicodedata.normalize("NFC", text)
        candidates: list[tuple[int, int, str, str]] = []
        canonical_spans: list[tuple[int, int]] = []
        for target, target_key, pattern, canonical_pattern in self._compiled:
            canonical_spans.extend(
                (match.start(), match.end()) for match in canonical_pattern.finditer(original)
                if match.start() < match.end()
            )
            for match in pattern.finditer(original):
                if match.start() == match.end():
                    continue
                if _key(match[0]) == target_key:
                    canonical_spans.append((match.start(), match.end()))
                else:
                    source_digits = _DIGITS.findall(match[0])
                    target_digits = _DIGITS.findall(target)
                    if source_digits and "".join(source_digits) != "".join(target_digits):
                        continue
                    candidates.append((match.start(), match.end(), target, target_key))

        selected: list[tuple[int, int, str]] = []
        for start, end, target, target_key in sorted(
            candidates, key=lambda item: (item[0], -(item[1] - item[0]), item[3])
        ):
            if any(start >= protected_start and end <= protected_end
                   for protected_start, protected_end in canonical_spans):
                continue
            if selected and start < selected[-1][1]:
                continue
            selected.append((start, end, target))

        pieces: list[str] = []
        cursor = 0
        for start, end, target in selected:
            pieces.extend((original[cursor:start], target))
            cursor = end
        pieces.append(original[cursor:])
        return "".join(pieces)


@lru_cache(maxsize=1)
def _default_corrector() -> ProductNameCorrector:
    return ProductNameCorrector.from_json(DEFAULT_CORRECTIONS_PATH)


def correct_asr_terms(text: str, *, corrector: ProductNameCorrector | None = None) -> str:
    """Correct declared product-name pronunciation patterns; preserve other speech."""
    return (corrector if corrector is not None else _default_corrector()).correct(text)
