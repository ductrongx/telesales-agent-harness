"""Deterministic evidence sufficiency checks for grounded policy answers."""
from __future__ import annotations

import re

from .applicability import fold
from .schemas import SearchResult


def evidence_sufficiency(query: str, result: SearchResult) -> tuple[bool, str]:
    """Return whether retrieved public passages support the requested relation.

    Retrieval similarity alone is not evidence: compatibility and other
    relational questions require the relation to occur in the retrieved text.
    """
    if result.status != "ok" or not result.items:
        return False, "no_applicable_evidence"
    q = fold(query)
    evidence = fold("\n".join(h.chunk.title + " " + h.chunk.content for h in result.items))
    # The source can explicitly document that a requested relation is unknown.
    # That is useful evidence for abstention, not support for a positive claim.
    relation_question = re.search(r"\b(?:lap|tuong thich|dung duoc|gan duoc|vua|fit|compatible)\b", q)
    if relation_question and re.search(
            r"khong co thong tin.{0,70}(?:tuong thich|dong xe|lap)", evidence):
        return False, "explicit_relation_gap"
    # Relational compatibility claims need explicit relation evidence.
    if relation_question:
        relation_terms = ("tuong thich", "lap duoc", "dung cho", "su dung cho", "khong tuong thich")
        if not any(term in evidence for term in relation_terms):
            return False, "unsupported_relation"
    # Questions about availability for a named product need that product in
    # the passages; generic category similarity does not establish existence.
    product = re.search(r"\b(?:sharp|chicco|toyota|kangaroo|runlite|airpure|pigeon|spectra)\b", q)
    if product and product.group(0) not in evidence:
        return False, "missing_entity"
    return True, "sufficient"
