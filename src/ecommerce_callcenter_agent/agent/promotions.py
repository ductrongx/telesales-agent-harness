"""Promotion validity next to a quote: when each promotion the quote names runs.

The pricing tool reports which promotions apply, expired or were ineligible, but not their
dates. Asked "quà tặng đến hết hôm nào?", the agent had no
source and answered "em chưa có thông tin", although the public promotion catalogue says.
This adds, to a successful quote, the start and end date of every promotion the quote
names. Data only; nothing here decides a price.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from ecommerce_callcenter_agent.agent.working import normalise
from ecommerce_callcenter_agent.catalog.provider import BTC_CATALOG

PROMOTIONS = BTC_CATALOG.with_name("promotions.json")

_PROMOTION_QUERY = re.compile(
    r"\b(?:uu dai|khuyen mai|giam gia|mien phi van chuyen|tang kem)\b")
_ALTERNATIVE_PROMOTION = re.compile(
    r"\b(?:uu dai|khuyen mai|chuong trinh|qua tang|ma giam gia)"
    r"(?: [a-z0-9-]+){0,5} (?:khac|thay the|nao nua)\b")
_EXISTING_PURCHASE = re.compile(
    r"\b(?:don (?:hang )?(?:da dat|moi dat)"
    r"|(?:hom qua|hom truoc|da|vua) (?:anh |chi |em |minh )?(?:dat|mua|chot)"
    r"|(?:dat|mua|chot) .{1,50}\broi)\b")
_HYPOTHETICAL_PURCHASE = re.compile(
    r"\b(?:(?:neu|chua|khong|uu dai|chuong trinh) (?:dat|mua|chot|tao don)"
    r"|khong (?:phu hop|hop|lay|mua))\b")


def asks_about_promotion(text: str) -> bool:
    return bool(_PROMOTION_QUERY.search(normalise(text)) or mentioned_promo_codes(text))


def existing_order_promotion(text: str) -> bool:
    words = normalise(text)
    if not (asks_about_promotion(text) or re.search(r"\b(?:qua tang|tang dau|tang gi)\b", words)):
        return False
    return any(_EXISTING_PURCHASE.search(clause) and not _HYPOTHETICAL_PURCHASE.search(clause)
               for clause in map(normalise, re.split(r"[,.!?;]", text)))


def _quote_for_answer(state: dict, *, current_turn: bool = True) -> dict | None:
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events

    view = checkout_view(state)
    sku = view.get("target_sku") or (view.get("focus") or {}).get("parent_sku")
    if not sku:
        return None
    return next((e["data"] for e in reversed(tool_events(state))
                 if e["ok"] and e["name"] == "pricing_get_quote"
                 and (not current_turn or e["turn_id"] == state.get("turn_id"))
                 and (e["args"].get("on") or state.get("call_date")) == state.get("call_date")
                 and e["data"].get("sku") == sku), None)


def alternative_promotion_answer(state: dict) -> str | None:
    """State a negative only from the quote for the quantity and item under discussion."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    words = normalise(current_customer_message(state))
    if not _ALTERNATIVE_PROMOTION.search(words) or re.search(
        r"\b(?:ngay mai|hom sau|ngay kia|tuan sau|thang sau|sau ngay)\b", words,
    ):
        return None
    quote = _quote_for_answer(state)
    if quote is None or not isinstance(quote.get("applied_promos"), list):
        return None
    # COD handling is a payment fee and a shipping gift is not a merchandise discount.
    discount_only = bool(re.search(r"\b(?:uu dai giam gia|ma giam gia|giam them)\b", words))
    unrelated = {"freecod", "freeship", "gift"} if discount_only else {"freecod"}
    if any(not isinstance(promo, dict) or promo.get("type") not in unrelated
           for promo in quote["applied_promos"]):
        return None
    if quote.get("not_applied_exclusive"):
        return None
    gaps = {promo.get("reason") for promo in quote.get("ineligible_promos") or []}
    no_alternative = "Hiện không có ưu đãi thay thế áp dụng cho lựa chọn này ạ."
    if "region" in gaps:
        from ecommerce_callcenter_agent.agent.checkout import quote_address

        if not quote_address(state):
            return "Theo báo giá hiện tại chưa có ưu đãi thay thế. Phí giao còn tùy địa chỉ nhận hàng ạ."
    return no_alternative


def bind_promotion_answer(reply: str, state: dict, *, prior_reply: str = "") -> str:
    """Ground the current status, keeping past eligibility separate from today's quote."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, sentences

    asked = current_customer_message(state)
    events = tool_events(state)
    purchase = existing_order_promotion(asked)
    if purchase and not any(e["ok"] and e["name"] in {"order_status", "order_create"} for e in events) \
            and not (state.get("call_brief") or {}).get("orders"):
        msg = ("Dạ, hiện em chưa có thông tin xác nhận đơn mình nhắc tới. "
               "Mình cho em xin mã đơn để em kiểm tra ưu đãi theo ngày tạo đơn nhé.")
        return "" if prior_reply and normalise(msg) in normalise(prior_reply) else msg
    if any(e["ok"] and e["name"] == "order_create" and e["turn_id"] == state.get("turn_id") for e in events):
        return reply
    if answer := alternative_promotion_answer(state):
        if prior_reply and normalise(answer) in normalise(prior_reply):
            return ""
        gift = verified_gift_status(state)
        extra = ""
        if re.search(r"\b(?:gia bao nhieu|bao gia|gia hien tai|gia hom nay)\b", normalise(asked)):
            price = (_quote_for_answer(state) or {}).get("final_price_vnd")
            if isinstance(price, int):
                extra = f"Giá hiện tại là {price:,}đ một sản phẩm ạ.".replace(",", ".")
        return " ".join(part for part in (gift, answer, extra) if part)
    codes = mentioned_promo_codes(asked)
    if len(codes) == 1 and (quote := _quote_for_answer(state)):
        code, = codes
        applied = next((p for p in quote.get("applied_promos") or []
                        if p.get("promo_code") == code), None)
        if applied and applied.get("type") == "freeship" and re.search(
            r"\b(?:phi (?:giao|ship)|mien phi (?:giao|van chuyen)|cuoc (?:ship|van chuyen))\b",
            normalise(asked),
        ):
            benefit = f"Dạ, giao tới địa chỉ này thì mã {code} miễn phí vận chuyển ạ."
            rest = [s for s in sentences(reply) if code not in mentioned_promo_codes(s)
                    and not re.search(r"\b(?:ship|phi thu ho|phi giao|van chuyen)\b", normalise(s))
                    and normalise(s).strip(" .,!") not in {"da", "da co a", "da duoc a", "co a"}]
            return " ".join([benefit, *rest])
    if not re.search(r"\b(?:sao|tai sao|vi sao|giai thich)\b", normalise(asked)):
        return reply
    current = _quote_for_answer(state, current_turn=False)
    expired = set((current or {}).get("expired_promos") or [])
    if not expired:
        return reply
    # Keep the historical price explanation but lead with the date-scoped current fact.
    for sentence in sentences(reply):
        gone = expired.intersection(mentioned_promo_codes(sentence))
        if len(gone) != 1 or not re.search(r"\b(?:luc do|hoi do|hom truoc|da bao)\b", normalise(sentence)):
            continue
        code, = gone
        if not re.search(r"\b(?:con hieu luc|con ap dung|dang ap dung)\b", normalise(sentence)):
            continue
        prior_reason = re.search(
            rf"(?i)\s+(?:vì|do)\s+(?:lúc đó|hồi đó)\s+(?:mã\s+)?{re.escape(code)}\b", sentence,
        )
        price = current.get("final_price_vnd")
        if prior_reason and isinstance(price, int):
            historical = sentence[:prior_reason.start()].rstrip(" ,.")
            formatted = f"{price:,}".replace(",", ".")
            return reply.replace(sentence, f"Mã {code} hiện đã hết hạn ạ. "
                                 f"{historical}, đó là giá khuyến mãi khi báo. "
                                 f"Hôm nay giá là {formatted}đ ạ.", 1)
    return reply


@lru_cache(maxsize=1)
def _catalogue() -> dict[str, dict]:
    if not PROMOTIONS.exists():
        return {}
    payload = json.loads(PROMOTIONS.read_text(encoding="utf-8"))
    rows = payload["promotions"] if isinstance(payload, dict) else payload
    return {row["promo_code"]: row for row in rows if isinstance(row, dict) and row.get("promo_code")}


def _codes(quote: dict) -> set[str]:
    codes = set()
    for key in ("applied_promos", "ineligible_promos", "not_applied_exclusive"):
        for item in quote.get(key) or []:
            code = item.get("promo_code") if isinstance(item, dict) else item
            if isinstance(code, str):
                codes.add(code)
    codes.update(code for code in quote.get("expired_promos") or [] if isinstance(code, str))
    for unit in quote.get("units") or []:
        if isinstance(unit, dict):
            codes |= _codes(unit)
    return codes


def with_validity(quote: dict, sku: str | None, on: str) -> dict:
    """The quote plus ``promo_validity`` for the promotions it names."""
    catalogue = _catalogue()
    if not catalogue or not isinstance(quote, dict):
        return quote
    validity = {code: {"start": catalogue[code].get("start"), "end": catalogue[code].get("end")}
                for code in sorted(_codes(quote)) if code in catalogue}
    enriched = dict(quote)
    if validity:
        enriched["promo_validity"] = validity
    # Promotions that have not started are deliberately not listed: a programme that is
    # not yet running is not announced, and the agent must not promise it.
    return enriched


def handoff_promo_code(quote: dict, customer_text: str) -> str | None:
    """Select the quoted offer relevant to the handoff, especially when fees also apply."""
    codes = [code for code in quote.get("applied_promos") or [] if isinstance(code, str) and code]
    price_code = quote.get("price_promo")
    saved_code = quote.get("promo_code")
    codes.extend(code for code in (price_code, saved_code)
                 if isinstance(code, str) and code and code not in codes)
    mentioned = set(mentioned_promo_codes(customer_text))
    if match := next((code for code in codes if code in mentioned), None):
        return match
    text = normalise(customer_text)
    catalog = _catalogue()
    for kind, pattern in (("gift", r"\b(?:qua tang|tang (?:kem|mang|loi)|uu dai tang)\b"),
                          ("freecod", r"\b(?:phi cod|phi thu ho|mien phi cod)\b"),
                          ("freeship", r"\b(?:phi giao hang|phi van chuyen|freeship)\b")):
        if re.search(pattern, text):
            matching = [code for code in codes if catalog.get(code, {}).get("type") == kind]
            if len(matching) == 1:
                return matching[0]
    if price_code in codes:
        return price_code
    return next((code for code in codes if catalog.get(code, {}).get("type") not in
                 {"freecod", "freeship"}), codes[0] if codes else None)


def promo_applies_to(code: str, sku: str, category: str = "", *, include_wildcard: bool = False) -> bool:
    """Whether a catalog promotion code targets ``sku`` (or its ``category``)."""
    row = _catalogue().get(code)
    if not isinstance(row, dict):
        return False
    targets = row.get("applies_to") or []
    for target in targets:
        if target == "*":
            if include_wildcard:
                return True
            continue
        if target == sku:
            return True
        if isinstance(target, str) and target.startswith("category:") and category:
            if category.startswith(target.split(":", 1)[1]):
                return True
    return False



def gift_quote_focus(text: str, named: set[str], remembered: list[str]) -> str | None:
    """Resolve the purchased product for a gift enquiry, not the gift's retail SKU."""
    import re

    from ecommerce_callcenter_agent.agent.working import normalise

    flat = normalise(text)
    if not re.search(r"\b(?:qua|tang kem|chuong trinh tang)\b", flat):
        return None
    if not re.search(r"\b(?:ap dung|het han|tang|khuyen mai|chuong trinh|qua\s+(?:mang|loi|kem|tang))\b", flat):
        return None
    if re.search(r"\b(?:mua rieng|bao gia rieng|gia thay)\b", flat):
        return None
    gifts = [row for row in _catalogue().values() if row.get("type") == "gift"]
    targets = {sku for row in gifts for sku in row.get("applies_to") or [] if sku.startswith("SKU-")}
    explicit = named & targets
    if explicit:
        return next(iter(explicit)) if len(explicit) == 1 else None
    gift_skus = {row.get("gift_sku") for row in gifts}
    if named - gift_skus:
        return None
    candidates = set(remembered) & targets
    if named:
        matching = {sku for row in gifts if row.get("gift_sku") in named
                    for sku in row.get("applies_to") or []}
        candidates &= matching
    return next(iter(candidates)) if len(candidates) == 1 else None


def verified_gift_status(state: dict) -> str | None:
    """Render dated gift status only when the current quote identifies one gift offer."""
    from ecommerce_callcenter_agent.agent.checkout import gift_purchase_product, tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    text = current_customer_message(state)
    if existing_order_promotion(text):
        return None
    sku = gift_purchase_product(state, {sku for _, sku in product_mentions(text)})
    if not sku:
        return None
    event = next((record for record in reversed(tool_events(state))
                  if record["ok"] and record["name"] == "pricing_get_quote"
                  and record["data"].get("sku") == sku), None)
    if not event:
        return None
    quote = event["data"]
    catalogue = _catalogue()
    statuses = []
    for code in _codes(quote):
        row = catalogue.get(code) or {}
        if row.get("type") != "gift" or sku not in (row.get("applies_to") or []):
            continue
        end = row.get("end")
        if not isinstance(end, str) or len(end) != 10:
            continue
        day = end[8:10] + "/" + end[5:7]
        if end < state["call_date"]:
            statuses.append(f"Chương trình quà tặng đã hết hạn từ sau ngày {day} ạ.")
        elif any(isinstance(promo, dict) and promo.get("promo_code") == code
                 for promo in quote.get("applied_promos") or []):
            statuses.append(f"Chương trình quà tặng còn áp dụng đến hết ngày {day} ạ.")
    return statuses[0] if len(statuses) == 1 else None


def mentioned_promo_codes(text: str) -> list[str]:
    """Catalog promo codes named in text (including spoken digits like 'RUN mười' -> 'RUN-10')."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import name_digits, normalize

    if not text:
        return []
    folded = normalize(name_digits(text))
    found: list[str] = []
    codes = _catalogue()
    for code in codes:
        parts = [re.escape(part) for part in code.lower().split("-") if part]
        if not parts:
            continue
        pattern = r"(?<![a-z0-9])" + r"[\s-]*".join(parts) + r"(?![a-z0-9])"
        if re.search(pattern, folded):
            found.append(code)
            continue
        # Some transcripts leave the trailing zero in words. Match only after “mã”
        # and only when no other catalog code owns the same prefix.
        prefix = code.removesuffix("0").rstrip("-")
        if not re.search(r"[A-Z]0$", code) or sum(candidate.startswith(prefix) for candidate in codes) != 1:
            continue
        spoken = r"[\s-]*".join(re.escape(part.lower()) for part in prefix.split("-"))
        if re.search(rf"(?<![a-z0-9])ma\s+{spoken}[\s-]+(?:0|khong)(?![a-z0-9])", folded):
            found.append(code)
    return found

