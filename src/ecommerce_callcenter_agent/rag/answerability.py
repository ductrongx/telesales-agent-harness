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
    # A shop-wide warranty table does not establish coverage for an arbitrary
    # product category named in the request. Require the purchased object,
    # rather than accepting a passage merely because it says "warranty".
    purchased_object = re.match(
        r"(.{2,60}?)\s+(?:mua|dat)\s+(?:o|tai)\s+(?:shop|cua hang)\b", q)
    if purchased_object and purchased_object[1].strip() not in evidence:
        return False, "missing_entity"
    # The source can explicitly document that a requested relation is unknown.
    # That is useful evidence for abstention, not support for a positive claim.
    relation_question = re.search(
        r"\b(?:tuong thich|fit|compatible)\b|"
        r"\b(?:vua|gan)\b|"
        r"\b(?:lap|dung duoc).{0,35}(?:voi|tren|cho|dong xe|xe)\b", q)
    if relation_question and re.search(
            r"khong co thong tin.{0,70}(?:tuong thich|dong xe|lap)", evidence):
        return False, "explicit_relation_gap"
    # Relational compatibility claims need explicit relation evidence.
    if relation_question:
        relation_terms = ("tuong thich", "lap duoc", "dung cho", "su dung cho", "khong tuong thich")
        if not any(term in evidence for term in relation_terms):
            return False, "unsupported_relation"
    # Identify model-like tokens rather than maintaining a brand allowlist.
    # Years, units, and order/transaction IDs (e.g. OD682780, ORDER-12) are not product identities.
    order_id = re.compile(r"^(?:(?:[a-z]{2,5}-)*od-?[a-z0-9]*\d[a-z0-9-]*|order-[a-z0-9-]*\d[a-z0-9-]*)$")
    identifiers = [token for token in re.findall(r"\b[a-z][a-z0-9-]*\d[a-z0-9-]*\b", q)
                   if not order_id.fullmatch(token)]
    if any(not re.search(r"\b" + re.escape(identifier) + r"\b", evidence)
           for identifier in identifiers):
        return False, "missing_entity"
    # Check the entity in common product-category constructions, without a
    # fixed brand list (for example, "màng lọc Sharp").
    category_entities = re.findall(
        r"\b(?:mang loc|may loc nuoc|may loc khong khi|may loc|xe day|san pham|ghe|may|xe)\s+([a-z][a-z0-9-]*)\b", q)
    category_entities = [entity for entity in category_entities
                         if entity not in {"nao", "gi", "loai", "tot", "nay", "kia", "ro", "o", "tre",
                                           "thi", "cho", "cua", "co", "khong", "va", "hay",
                                           "mua", "dat", "ban", "nam", "thang", "ngay", "gio"}
                         and "-" not in entity]
    if any(not re.search(r"\b" + re.escape(entity) + r"\b", evidence)
           for entity in category_entities):
        return False, "missing_entity"
    # Integration/power-source questions need the requested object in evidence.
    # Extract that object instead of enumerating benchmark brands/standards.
    for match in re.finditer(
            r"(?:tich hop|ket noi voi|ho tro giao thuc|chay bang|"
            r"dieu khien(?: truc tiep)? bang|giao hang bang|chung nhan|ma mau)\s+(.+?)"
            r"(?=\s+(?:khong|duoc khong|hay khong|den|toi|cho|cua)\b|[?!.]|$)", q):
        requested = re.findall(r"[a-z0-9]+", match[1])
        evidence_words = set(re.findall(r"[a-z0-9]+", evidence))
        if requested and not set(requested) <= evidence_words:
            return False, "unsupported_attribute"
    # Absolute lifetime/silence claims require explicit support. A finite
    # replacement interval or nonzero noise specification cannot justify them.
    for claim in ("vo thoi han", "vinh vien", "hoan toan khong phat ra tieng on"):
        if claim in q and claim not in evidence:
            return False, "unsupported_guarantee"
    if re.search(r"(?:san pham|may|thiet bi) nay", q) and re.search(
            r"bao hanh bao lau|thoi han bao hanh|cong suat|kich thuoc", q):
        # Standalone policy API has no conversational product binding.
        return False, "missing_entity_context"
    if re.search(r"moi (?:hang bay|tre em)|chac chan|bao dam", q):
        if re.search(r"tuy.{0,35}(?:hang bay|san bay)|khong.{0,25}(?:bao dam|dam bao)|"
                     r"chi neu thong so", evidence):
            return False, "unsupported_guarantee"
    return True, "sufficient"
