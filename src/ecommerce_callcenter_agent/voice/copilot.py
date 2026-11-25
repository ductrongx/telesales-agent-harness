"""Copilot: what staff say to the customer, checked against the shop's own figures (design §8.2).

It reuses the agent's public checks without changing them: ``extract_claims`` finds the asserted numbers in
a sentence and ``unsupported_claims`` says which of them no source backs. The sources here are the current
quotes from ``pricing.get_quote`` for the products the sentence names, read through a client of its own so
the agent's tool session is never contended.

It only checks: a claim it cannot verify (no product named, no quote available, a tool error) is left alone,
and it never blocks speech by itself; for typed text staff see the alert first and choose to send or edit.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ecommerce_callcenter_agent.agent.verifier import extract_claims, unsupported_claims

LOGGER = logging.getLogger(__name__)

#: ``(sku, call_date)`` → the quote's data (``final_price_vnd`` …) or ``None`` when there is none.
QuoteSource = Callable[[str, str], Awaitable["dict | None"]]
#: text → catalog SKUs the text names.
ProductFinder = Callable[[str], "list[str]"]


@dataclass(frozen=True)
class Alert:
    rule: str            # what is wrong, in words staff can read at a glance
    said: int            # the figure staff gave
    expected: str        # the figure the shop's tool gives
    sku: str
    sentence: str

    def as_fields(self) -> dict:
        return {"rule": self.rule, "expected": self.expected, "sku": self.sku, "said": self.said}


def vnd(amount: int | float) -> str:
    return f"{int(amount):,}".replace(",", ".") + " ₫"


def catalog_products(text: str) -> list[str]:
    """SKUs of the catalog products ``text`` names (the same matcher the speech rules use)."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    seen: list[str] = []
    for _index, sku in product_mentions(text):
        if sku not in seen:
            seen.append(sku)
    return seen


def mcp_quote_source(client: Any) -> QuoteSource:
    """Quotes through an MCP client (``CommerceMCPClient``): a failed call is "no quote", never an error."""

    async def quote(sku: str, call_date: str) -> dict | None:
        try:
            result = await client.call_tool("pricing.get_quote", {"sku": sku, "on": call_date})
        except Exception:  # noqa: BLE001 - the copilot must never break the call
            LOGGER.exception("copilot quote for %s failed", sku)
            return None
        data = getattr(result, "data", None)
        return data if getattr(result, "ok", False) and isinstance(data, dict) else None

    return quote


class Copilot:
    def __init__(self, quote: QuoteSource, *, products: ProductFinder = catalog_products) -> None:
        self.quote = quote
        self.products = products

    async def check(self, text: str, *, call_date: str) -> list[Alert]:
        """Alerts for money/percent claims in ``text`` that the current quotes do not support."""
        claims = [c for c in extract_claims(text) if c.kind in ("money", "percent")]
        skus = self.products(text)
        if not claims or not skus:
            return []
        quotes: dict[str, dict] = {}
        for sku in skus:
            data = await self.quote(sku, call_date)
            if data:
                quotes[sku] = data
        if not quotes:
            return []
        state = {"tool_calls": [{"name": "pricing_get_quote", "result": data} for data in quotes.values()]}
        alerts: list[Alert] = []
        for sentence in dict.fromkeys(c.sentence for c in claims):
            sentence_skus = [s for s in self.products(sentence) if s in quotes]
            if not sentence_skus:
                continue                                  # a figure about something else (shipping, a gift)
            for claim in unsupported_claims(sentence, state):
                if claim.kind not in ("money", "percent"):
                    continue
                sku = sentence_skus[0]
                alerts.append(Alert(rule=_rule(claim), said=claim.value,
                                    expected=_expected(quotes[sku]), sku=sku, sentence=sentence))
        return alerts


def _expected(quote: dict) -> str:
    final, listed = quote.get("final_price_vnd"), quote.get("list_price_vnd")
    if isinstance(final, (int, float)) and isinstance(listed, (int, float)) and listed != final:
        return f"{vnd(final)} (giá niêm yết {vnd(listed)})"
    value = final if isinstance(final, (int, float)) else listed
    return vnd(value) if isinstance(value, (int, float)) else "—"


def _rule(claim) -> str:
    said = vnd(claim.value) if claim.kind == "money" else f"{claim.value}%"
    return f"Con số {said} không khớp dữ liệu của hệ thống"
