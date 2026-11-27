"""Copilot: what staff say to the customer, checked against the shop's own figures (design §8.2).

It reuses the agent's public checks without changing them: ``extract_claims`` finds the asserted numbers in
a sentence and ``unsupported_claims`` says which of them no source backs. The sources here are the current
quotes from ``pricing.get_quote`` for the products the sentence names, read through a client of its own so
the agent's tool session is never contended.

It also suggests a verified current price or asks staff to clarify an unresolved product. For typed
text staff see the mismatch alert first and choose to send or edit.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ecommerce_callcenter_agent.agent.verifier import extract_claims, unsupported_claims

LOGGER = logging.getLogger(__name__)
_PRICE_TOPIC = re.compile(r"\b(?:giá|bao nhiêu tiền|mấy tiền|khuyến mãi|ưu đãi|giảm giá)\b", re.IGNORECASE)
_PRODUCT_PRICE = re.compile(r"\b(?:giá|báo|còn|chốt)\s+(?:là\s+)?\d|\bgiá\b", re.IGNORECASE)
_OTHER_AMOUNT = re.compile(r"\b(?:phí|trả góp|đặt cọc|trả trước|ngân sách|tổng|hóa đơn|mỗi tháng|hoàn tiền|tặng)\b", re.IGNORECASE)
_PRODUCT_REFERENCE = re.compile(r"\b(?:máy|mẫu|dòng|sản phẩm|cái|chiếc)\s+(?:này|đó|ấy)\b", re.IGNORECASE)
_BARE_PRICE = re.compile(
    r"^\s*(?:(?:dạ|vâng|ờ|ừ)[, ]+)?(?:(?:bên|shop) em\s+)?"
    r"giá(?:\s+(?:hiện tại|hôm nay|bên em))?(?:\s+là)?\s+"
    r"(?:\d|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|nửa)",
    re.IGNORECASE,
)
_PRONOUN_TUI = re.compile(r"(?<!\w)tui(?!\w)", re.IGNORECASE)

#: ``(sku, call_date)`` → the quote's data (``final_price_vnd`` …) or ``None`` when there is none.
QuoteSource = Callable[[str, str], Awaitable["dict | None"]]
#: text → catalog SKUs the text names.
ProductFinder = Callable[[str], "list[str]"]


@dataclass(frozen=True)
class Alert:
    rule: str            # what is wrong, in words staff can read at a glance
    said: int            # the figure staff gave
    expected: str        # the figure the shop's tool gives
    sku: str | None
    sentence: str
    status: str = "mismatch"

    def as_fields(self) -> dict:
        fields = {"rule": self.rule, "expected": self.expected, "sku": self.sku, "said": self.said}
        if self.status != "mismatch":
            fields["status"] = self.status
        return fields


def vnd(amount: int | float) -> str:
    return f"{int(amount):,}".replace(",", ".") + " ₫"


def catalog_products(text: str) -> list[str]:
    """SKUs of the catalog products ``text`` names (the same matcher the speech rules use)."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    seen: list[str] = []
    # The catalog matcher folds “túi” to “tui”; preserve the spoken personal pronoun.
    for _index, sku in product_mentions(_PRONOUN_TUI.sub("tôi", text)):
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

    async def price_suggestions(self, text: str, *, call_date: str,
                                context_sku: str | None = None) -> list[tuple[str | None, str]]:
        if not _PRICE_TOPIC.search(text) or _OTHER_AMOUNT.search(text):
            return []
        skus = self.products(text)
        if not skus:
            if context_sku and _PRODUCT_REFERENCE.search(text):
                skus = [context_sku]
            else:
                return [(None, "Anh/chị cho em xin tên mẫu hoặc mã sản phẩm để em báo đúng giá ạ.")]
        suggestions = []
        for sku in skus:
            quote = await self.quote(sku, call_date)
            if quote and (price := _expected(quote)) != "—":
                suggestions.append((sku, price))
        return suggestions

    async def check(self, text: str, *, call_date: str, context_sku: str | None = None,
                    report_unverified: bool = False) -> list[Alert]:
        """Alerts for money/percent claims in ``text`` that the current quotes do not support."""
        claims = [c for c in extract_claims(text) if c.kind in ("money", "percent")]
        turn_skus = self.products(text)
        fallback = turn_skus[0] if len(turn_skus) == 1 else None
        quotes: dict[str, dict | None] = {}
        alerts: list[Alert] = []
        by_sentence = {}
        for claim in claims:
            by_sentence.setdefault(claim.sentence, claim)
        for sentence, first_claim in by_sentence.items():
            if sentence.endswith("?") or _OTHER_AMOUNT.search(sentence):
                continue
            skus = self.products(sentence)
            if not skus and _PRODUCT_PRICE.search(sentence):
                follows_product = _PRODUCT_REFERENCE.search(sentence) or (
                    report_unverified and _BARE_PRICE.search(sentence)
                )
                reference = fallback or (context_sku if not turn_skus and follows_product else None)
                if reference:
                    skus = [reference]
            if len(skus) != 1:
                if report_unverified and _PRICE_TOPIC.search(sentence):
                    alerts.append(_unverified(first_claim, "needs_product"))
                continue
            sku = skus[0]
            if sku not in quotes:
                quotes[sku] = await self.quote(sku, call_date)
            quote = quotes[sku]
            if not quote or _expected(quote) == "—":
                if report_unverified and _PRICE_TOPIC.search(sentence):
                    alerts.append(_unverified(first_claim, "quote_unavailable", sku))
                continue
            state = {"tool_calls": [{"name": "pricing_get_quote", "result": quote}]}
            for claim in unsupported_claims(sentence, state):
                if claim.kind not in ("money", "percent"):
                    continue
                alerts.append(Alert(rule=_rule(claim), said=claim.value,
                                    expected=_expected(quote), sku=sku, sentence=sentence))
        return alerts


def _expected(quote: dict) -> str:
    final, listed = quote.get("final_price_vnd"), quote.get("list_price_vnd")
    if isinstance(final, (int, float)) and isinstance(listed, (int, float)) and listed != final:
        return f"{vnd(final)} (giá niêm yết {vnd(listed)})"
    value = final if isinstance(final, (int, float)) else listed
    return vnd(value) if isinstance(value, (int, float)) else "—"


def _rule(claim) -> str:
    return f"Con số {_spoken_value(claim)} không khớp dữ liệu của hệ thống"


def _spoken_value(claim) -> str:
    return vnd(claim.value) if claim.kind == "money" else f"{claim.value}%"


def _unverified(claim, status: str, sku: str | None = None) -> Alert:
    reason = "chưa xác định được mẫu sản phẩm" if status == "needs_product" else "chưa có báo giá đối chiếu"
    return Alert(rule=f"Đã nghe {_spoken_value(claim)}, {reason}.", said=claim.value,
                 expected="", sku=sku, sentence=claim.sentence, status=status)
