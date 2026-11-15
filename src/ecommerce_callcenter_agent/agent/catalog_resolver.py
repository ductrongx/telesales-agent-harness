"""Product Resolver: one answer to "which product, which variant" for every guard.

Every layer that compares a SKU used to compare raw strings, so ``SKU-X-41-DEN`` and its
parent ``SKU-X`` looked like two different products and a correct order could be refused
by whichever guard noticed first. This module is the single place that knows the catalog's
parent/variant structure, and every comparison goes through it.

The catalog file is the same one the commerce server serves; reading it here is reading
public product data, never prices (prices only ever come from the pricing tool).
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from ecommerce_callcenter_agent.catalog.search import DEFAULT_CATALOG


def _fold(text: str) -> str:
    text = (text or "").casefold().replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[dict, ...]:
    with Path(path).open(encoding="utf-8") as stream:
        return tuple(json.load(stream)["products"])


class ProductResolver:
    """Normalise any product reference to ``(parent_sku, variant_sku | None)``."""

    def __init__(self, products: tuple[dict, ...] | list[dict]):
        self.products = {p["sku"]: p for p in products}
        self._variant_parent = {
            v["variant_sku"]: p["sku"] for p in products for v in p.get("variants") or []}
        self.categories = sorted({p["category"] for p in products if p.get("category")})

    # -- identity ------------------------------------------------------------------
    def parent_of(self, sku: object) -> str | None:
        if not isinstance(sku, str):
            return None
        sku = sku.strip()
        if sku in self.products:
            return sku
        return self._variant_parent.get(sku)

    def is_variant(self, sku: object) -> bool:
        return isinstance(sku, str) and sku.strip() in self._variant_parent

    def same_product(self, a: object, b: object) -> bool:
        parent = self.parent_of(a)
        return parent is not None and parent == self.parent_of(b)

    def product(self, sku: object) -> dict | None:
        parent = self.parent_of(sku)
        return self.products.get(parent) if parent else None

    def variants(self, sku: object) -> list[dict]:
        product = self.product(sku)
        return list(product.get("variants") or []) if product else []

    def has_variants(self, sku: object) -> bool:
        return bool(self.variants(sku))

    def variant(self, sku: object) -> dict | None:
        return next((v for v in self.variants(sku) if v["variant_sku"] == sku), None)

    # -- choosing a variant ----------------------------------------------------------
    def resolve_variant(self, sku: object, *, size: object = None,
                        color: object = None) -> str | None:
        """The one variant matching the stated attributes, else ``None``.

        A variant SKU resolves to itself. A parent resolves only when the attributes the
        customer gave narrow its variants to exactly one: two candidates are a question
        for the customer, never a guess.
        """
        if self.is_variant(sku):
            return str(sku).strip()
        variants = self.variants(sku)
        if not variants:
            return None
        candidates = variants
        if size is not None:
            wanted = _fold(str(size)).upper()
            candidates = [v for v in candidates if _fold(str(v.get("size"))).upper() == wanted]
        if color is not None:
            wanted = _fold(str(color))
            candidates = [v for v in candidates if _fold(str(v.get("color"))) == wanted]
        if size is None and color is None:
            return variants[0]["variant_sku"] if len(variants) == 1 else None
        return candidates[0]["variant_sku"] if len(candidates) == 1 else None

    def missing_attributes(self, sku: object, *, size: object = None,
                           color: object = None) -> list[str]:
        """Which attributes the customer still has to choose for this product."""
        variants = self.variants(sku)
        if not variants or self.is_variant(sku):
            return []
        missing = []
        if size is None and len({str(v.get("size")) for v in variants}) > 1:
            missing.append("size")
        if color is None and len({str(v.get("color")) for v in variants}) > 1:
            missing.append("color")
        return missing

    # -- catalog query hygiene ----------------------------------------------------------
    def normalise_category(self, value: object) -> str | None:
        """Map a model-written category to a real catalog prefix, or drop it."""
        if not isinstance(value, str) or not value.strip():
            return None
        folded = re.sub(r"[^a-z0-9/]+", "-", _fold(value)).strip("-")
        if any(c.startswith(folded) for c in self.categories):
            return folded
        tail = folded.rsplit("/", 1)[-1]
        matches = [c for c in self.categories if c.rsplit("/", 1)[-1] == tail
                   or tail and tail in c]
        return matches[0] if len(matches) == 1 else None


@lru_cache(maxsize=1)
def default_resolver() -> ProductResolver:
    return ProductResolver(_load(str(DEFAULT_CATALOG)))
