"""Catalog-driven normalization for spoken or transcribed SKU identifiers.

BTC does not prescribe a pronunciation. ASR can return the identifier joined
(``SKUAPX``), spelled (``S K U A P X``), or as its canonical catalog name.
This module accepts those forms without per-SKU rules.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

_CATALOG = Path(__file__).resolve().parents[3] / "dataset" / "btc" / "catalog" / "products.json"
SKU_READING_MODES = ("both", "spelled", "joined")

# Vietnamese names commonly returned by ASR when callers spell Latin letters.
# These are language-level pronunciations, not aliases tied to a specific SKU.
_LETTER = {
    "A": r"(?:a|\u00e2y)", "B": r"(?:b|b\u00ea|be)", "C": r"(?:c|x\u00ea|xe|ce)",
    "D": r"(?:d|\u0111|d\u00ea|de)", "E": r"(?:e|\u00e9)", "F": r"(?:f|\u00e9p|ep)",
    "G": r"(?:g|gi\u00ea|je)", "H": r"(?:h|h\u00e1t|hat)", "I": r"(?:i|\u00fd)",
    "J": r"(?:j|gi\u00e2y|jay)", "K": r"(?:k|ca|k\u00ea|ke)", "L": r"(?:l|l\u1edd|el)",
    "M": r"(?:m|em|m\u1edd)", "N": r"(?:n|en|n\u1edd)", "O": r"(?:o|\u00f4)",
    "P": r"(?:p|p\u00ea|pe)", "Q": r"(?:q|quy|kiu)", "R": r"(?:r|r\u1edd|ar)",
    "S": r"(?:s|\u00e9t|et|es)", "T": r"(?:t|t\u00ea|te)", "U": r"(?:u|\u01b0)",
    "V": r"(?:v|v\u00ea|ve)", "W": r"(?:w|v\u00ea\s+k\u00e9p|ve\s+kep|double\s+u)",
    "X": r"(?:x|\u00edch|ich|eks)", "Y": r"(?:y|i\s+d\u00e0i|i\s+zai)",
    "Z": r"(?:z|d\u00e9t|z\u00e9t|zed)",
}
_DIGIT = {
    "0": r"(?:0|kh\u00f4ng|khong|zero)", "1": r"(?:1|m\u1ed9t|mot|one)",
    "2": r"(?:2|hai|two)", "3": r"(?:3|ba|three)", "4": r"(?:4|b\u1ed1n|bon|four)",
    "5": r"(?:5|n\u0103m|nam|five)", "6": r"(?:6|s\u00e1u|sau|six)",
    "7": r"(?:7|b\u1ea3y|bay|seven)", "8": r"(?:8|t\u00e1m|tam|eight)",
    "9": r"(?:9|ch\u00edn|chin|nine)",
}
_LETTER_SEP = r"(?:[\s,;:/.-]+|\s*g\u1ea1ch(?:\s+ngang)?\s*)"


def _fold_code(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]", "", value)


@lru_cache(maxsize=1)
def _sku_patterns() -> tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...]:
    data = json.loads(_CATALOG.read_text(encoding="utf-8"))
    patterns = []
    seen = set()
    for row in data.get("products", []):
        sku = row.get("sku")
        if not isinstance(sku, str) or not sku.upper().startswith("SKU-"):
            continue
        canonical = sku.upper()
        if canonical in seen:
            continue
        seen.add(canonical)
        compact = _fold_code(canonical)
        joined = re.compile(r"(?<![\w])" + re.escape(compact) + r"(?![\w])", re.I)
        units = [_LETTER.get(char.upper()) or _DIGIT.get(char) or re.escape(char)
                 for char in compact[3:]]
        # Callers often say the product prefix as one token, then spell the suffix.
        # Accept that and a fully spelled prefix without encoding any particular SKU.
        prefix = r"(?:sku|s\s*k\s*u|s\s+ca\s+u)"
        spelled = re.compile(
            r"(?<!\w)" + prefix + _LETTER_SEP
            + _LETTER_SEP.join(f"(?:{unit})" for unit in units) + r"(?!\w)", re.I
        )
        patterns.append((canonical, joined, spelled))
    return tuple(patterns)


def find_spoken_sku_mentions(text: str, mode: str = "both") -> list[tuple[int, int, str]]:
    """Return (start, end, canonical SKU) spans for supported reading styles."""
    if mode not in SKU_READING_MODES:
        raise ValueError(f"sku reading mode must be one of {SKU_READING_MODES}")
    if not isinstance(text, str) or not text:
        return []
    found = []
    for sku, joined, spelled in _sku_patterns():
        if mode in ("both", "joined"):
            found.extend((m.start(), m.end(), sku) for m in joined.finditer(text))
        if mode in ("both", "spelled"):
            found.extend((m.start(), m.end(), sku) for m in spelled.finditer(text))
    found.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2]))
    selected = []
    for item in found:
        if selected and item[0] < selected[-1][1]:
            continue
        selected.append(item)
    return selected


def normalize_sku_value(value: object, mode: str = "both") -> str | None:
    """Map a code or product-name surface to a canonical catalog SKU."""
    if mode not in SKU_READING_MODES:
        raise ValueError(f"sku reading mode must be one of {SKU_READING_MODES}")
    if not isinstance(value, str) or not value.strip():
        return None
    canonical = value.strip().upper()
    if any(canonical == sku for sku, _, _ in _sku_patterns()):
        return canonical
    if mode in ("both", "joined"):
        # Also accept a separator between the SKU prefix and a joined suffix.
        joined = re.fullmatch(r"sku[ -]?([a-z0-9]+)", value.strip(), re.I)
        if joined:
            compact = _fold_code(value)
            for sku, _, _ in _sku_patterns():
                if _fold_code(sku) == compact:
                    return sku
    mentions = find_spoken_sku_mentions(value, mode)
    if len(mentions) == 1:
        return mentions[0][2]
    from ecommerce_callcenter_agent.perception.entity_schema import resolve_product_name_to_sku
    return resolve_product_name_to_sku(value)
