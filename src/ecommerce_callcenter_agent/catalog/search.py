"""Dependency-free fuzzy product search over the BTC mock catalog.

Combines BM25 (token) and character n-gram Jaccard similarity so that both
phonetic variants ("sen cô" vs "Senko") and partial mis-hearings ("senkote" vs
"Senko TS16") still surface the right product. Serves the LLM with a short
candidate list instead of the full catalog.
"""
from __future__ import annotations

from collections import Counter
import json
import math
import re
import unicodedata
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CATALOG = ROOT / "dataset" / "btc" / "catalog" / "products.json"


def fold(text: str) -> str:
    # Strip Vietnamese diacritics so "sen cô" ~ "senco" and "đà" ~ "da" share tokens.
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def _char_ngrams(text: str, n: int) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9]", "", fold(text))
    return {cleaned[i:i + n] for i in range(len(cleaned) - n + 1)}


def _ngram_sim(a: str, b: str, n: int = 3) -> float:
    ga, gb = _char_ngrams(a, n), _char_ngrams(b, n)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


class ProductSearch:
    """Rank products by BM25 token score plus character n-gram overlap."""

    def __init__(self, products: list[dict]):
        self.products = products
        self._docs = [tokens(p["name"] + " " + p["brand"] + " " + p["category"]) for p in products]
        self._df: Counter[str] = Counter()
        for doc in self._docs:
            for term in set(doc):
                self._df[term] += 1
        self._n = len(products)
        self._avgdl = sum(len(d) for d in self._docs) / max(1, self._n)

    def _bm25(self, query_terms: list[str], doc: list[str]) -> float:
        k1, b = 1.5, 0.75
        tf = Counter(doc)
        dl = len(doc)
        score = 0.0
        for term in query_terms:
            if term not in tf:
                continue
            df = self._df[term]
            idf = math.log(1 + (self._n - df + 0.5) / (df + 0.5))
            f = tf[term]
            score += idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / self._avgdl))
        return score

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        terms = tokens(query)
        scored = []
        for product, doc in zip(self.products, self._docs):
            name_field = product["name"] + " " + product["brand"]
            bm25 = self._bm25(terms, doc) if terms else 0.0
            ngram = max(_ngram_sim(query, name_field, 3), _ngram_sim(query, name_field, 2))
            score = bm25 + 3.0 * ngram
            if score > 0.0:
                scored.append((score, product))
        scored.sort(key=lambda item: -item[0])
        return [{"sku": p["sku"], "name": p["name"], "brand": p["brand"],
                 "score": round(s, 4)} for s, p in scored[:top_k]]


@lru_cache(maxsize=1)
def _load_products(path: str) -> tuple[tuple[str, str, str, tuple[str, ...]], ...]:
    with Path(path).open(encoding="utf-8") as stream:
        data = json.load(stream)
    rows = []
    for p in data["products"]:
        if p.get("attributes", {}).get("discontinued"):
            continue
        rows.append((p["sku"], p["name"], p["brand"], tuple(p.get("attributes", {}).get("bundle_of", ()))))
    return tuple(rows)


def default_search() -> ProductSearch:
    return ProductSearch([
        {"sku": sku, "name": name, "brand": brand, "category": "", "attributes": {"bundle_of": bundle}}
        for sku, name, brand, bundle in _load_products(str(DEFAULT_CATALOG))
    ])
