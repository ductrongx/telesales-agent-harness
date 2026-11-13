"""Restore model quotations to exact safe-source spans, without fuzzy word repair."""
from __future__ import annotations

from difflib import SequenceMatcher
import re


_TOKEN = re.compile(r"\[\[[A-Za-z]+_\d+\]\]|\d+(?:[.,:/-]\d+)*|\w+")


def _matches(values: list[str], query: list[str]):
    size = len(query)
    for start in range(len(values) - size + 1):
        if values[start:start + size] == query:
            yield start, start + size


class EvidenceIndex:
    """Map case/spacing/punctuation and trusted local ITN back to the source.

    Numeric punctuation and PII tokens are indivisible tokens. A quotation may
    not take only part of a transformed number/date or insert unspoken words.
    """

    def __init__(self, source: str, canonical: str):
        self.source = source
        self._source_tokens = list(_TOKEN.finditer(source))
        self._canonical_tokens = list(_TOKEN.finditer(canonical))
        self._source_values = [m.group().casefold() for m in self._source_tokens]
        self._canonical_values = [m.group().casefold() for m in self._canonical_tokens]
        self._mapping = None

    def literal(self, quote: str) -> str | None:
        if not isinstance(quote, str) or not quote.strip() or quote not in self.source:
            return None
        query = [m.group().casefold() for m in _TOKEN.finditer(quote)]
        if not query:
            return None
        for start, end in _matches(self._source_values, query):
            return self.source[self._source_tokens[start].start():self._source_tokens[end - 1].end()]
        return None

    def restore(self, quote: str) -> str | None:
        if not isinstance(quote, str) or not quote.strip():
            return None
        query = [m.group().casefold() for m in _TOKEN.finditer(quote)]
        if not query:
            return None
        for start, end in _matches(self._source_values, query):
            return self.source[self._source_tokens[start].start():self._source_tokens[end - 1].end()]
        if self._mapping is None:
            self._mapping = SequenceMatcher(
                None, self._source_values, self._canonical_values, autojunk=False,
            ).get_opcodes()
        for start, end in _matches(self._canonical_values, query):
            spans = []
            for tag, a, b, c, d in self._mapping:
                if d <= start or c >= end:
                    continue
                if tag == "equal":
                    spans.append((a + max(start, c) - c, a + min(end, d) - c))
                elif tag == "replace" and start <= c and end >= d and a < b:
                    spans.append((a, b))
                else:
                    break
            else:
                if spans:
                    first, last = spans[0][0], spans[-1][1]
                    return self.source[self._source_tokens[first].start():self._source_tokens[last - 1].end()]
        return None
