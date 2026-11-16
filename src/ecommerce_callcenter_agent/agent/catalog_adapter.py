"""Catalog lookup with a strategy, instead of one free-text shot.

The catalog tool matches every query token as a substring (token-AND) without accent
folding. A model that writes "giày RunLite size 41 màu đen" or guesses a category such as
"giày" gets ``total: 0``, and after an empty result it either invents specifications or
asks the customer again for something already known.

This adapter is the host's side of the call:

1. attributes (size, colour, area, price words) are taken out of the free-text query --
   they select a variant or filter, they are not part of a product name;
2. ``category`` must be a real catalog prefix, or it is dropped;
3. an empty result is relaxed step by step: without category, then the best whole-name
   candidate from the local fuzzy index, then the product already in focus this call;
4. a still-empty result carries a *negative fact* telling the model not to state
   specifications for the product it could not find.

Only the call that produced the returned result is traced.
"""
from __future__ import annotations

import dataclasses
import re

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.working import normalise

_ATTRIBUTE = re.compile(
    r"\bsize\s*\w+|\b(?:cỡ|sai)\s+\d+\w*|\b(?:mau|màu)\s+\w+|"
    r"\b\d+(?:[.,]\d+)?\s*(?:m2|m²|met vuong|mét vuông|k|nghin|nghìn|trieu|triệu|tr|d|đ|dong|đồng)\b|"
    r"\b(?:den|đen|trang|trắng|xam|xám|navy)\b|"
    r"\b(?:gia|giá|bao nhieu|bao nhiêu|re|rẻ|tot|tốt|loai|loại|cai|cái|chiec|chiếc|mau|mẫu)\b",
    re.IGNORECASE)
_STOPWORDS = frozenset({
    "cho", "phong", "cua", "nao", "nhe", "nha", "voi", "tam", "duoi", "tren", "khoang",
    "can", "muon", "tim", "hoi", "em", "anh", "chi", "shop", "ben", "minh", "co", "khong",
    "la", "va", "hay", "dang", "con", "hang", "phu", "hop"})
NEGATIVE_FACT = ("Không tìm thấy sản phẩm khớp trong catalog. Không nêu thông số, giá hay tồn kho "
                 "cho sản phẩm này; hỏi khách tên/mẫu chính xác hoặc gợi ý sản phẩm có trong catalog.")


def clean_query(query: object) -> str | None:
    if not isinstance(query, str):
        return None
    cleaned = _ATTRIBUTE.sub(" ", query)
    cleaned = " ".join(word for word in cleaned.split()
                       if normalise(word).strip(",.?!") not in _STOPWORDS)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    return cleaned or None


def _total(result) -> int:
    data = result.data if result.ok else None
    if not isinstance(data, dict):
        return 0
    total = data.get("total")
    return total if isinstance(total, int) else len(data.get("items") or [])


def _candidates(args: dict, state: dict) -> list[dict]:
    """Relaxation ladder after a miss, most specific first."""
    resolver = default_resolver()
    ladder = []
    base = {key: value for key, value in args.items() if key != "category"}
    if args.get("category") and base != args:
        ladder.append(base)
    query = args.get("query")
    if isinstance(query, str) and query.strip():
        from ecommerce_callcenter_agent.perception.entity_schema import resolve_product_name_to_sku

        sku = resolve_product_name_to_sku(query)
        if sku is None:
            from ecommerce_callcenter_agent.catalog.search import default_search

            ranked = default_search().search(query, top_k=2)
            if ranked and ranked[0]["score"] >= 1.0 and (
                    len(ranked) == 1 or ranked[1]["score"] < 0.75 * ranked[0]["score"]):
                sku = ranked[0]["sku"]
        if sku:
            ladder.append({"sku": sku})
        words = query.split()
        if len(words) > 2:
            ladder.append({**base, "query": " ".join(words[:2])})
    from ecommerce_callcenter_agent.agent.checkout import checkout_view

    focus = (checkout_view(state).get("focus") or {}).get("parent_sku")
    if focus and resolver.parent_of(focus):
        ladder.append({"sku": focus})
    seen, unique = set(), []
    for item in ladder:
        key = tuple(sorted(item.items()))
        if key not in seen and item != args:
            seen.add(key)
            unique.append(item)
    return unique


async def search_catalog(client, args: dict, state: dict, *, timeout, correlation_id):
    """Run catalog_search with argument hygiene and relaxation. Returns (result, args)."""
    resolver = default_resolver()
    args = dict(args)
    if "category" in args:
        category = resolver.normalise_category(args.get("category"))
        if category:
            args["category"] = category
        else:
            args.pop("category")
    if "query" in args and not args.get("sku"):
        cleaned = clean_query(args["query"])
        if cleaned and normalise(cleaned) != normalise(args["query"]):
            args["query"] = cleaned
        elif not cleaned:
            args.pop("query")
    result = await client.call_tool("catalog_search", args, timeout=timeout,
                                    correlation_id=correlation_id)
    if not result.ok or _total(result) > 0:
        return result, args
    for relaxed in _candidates(args, state):
        retry = await client.call_tool("catalog_search", relaxed, timeout=timeout,
                                       correlation_id=correlation_id)
        if retry.ok and _total(retry) > 0:
            return retry, relaxed
    data = dict(result.data) if isinstance(result.data, dict) else {"items": [], "total": 0}
    data["note"] = NEGATIVE_FACT
    return dataclasses.replace(result, data=data), args
