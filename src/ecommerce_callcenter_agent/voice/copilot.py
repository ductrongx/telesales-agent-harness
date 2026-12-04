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

from ecommerce_callcenter_agent.agent.turn_kind import sentences
from ecommerce_callcenter_agent.agent.verifier import Claim, extract_claims, unsupported_claims
from ecommerce_callcenter_agent.perception.accents import fold
from ecommerce_callcenter_agent.perception.numbers import normalize_money

LOGGER = logging.getLogger(__name__)
_PRICE_TOPIC = re.compile(r"\b(?:giá|bao nhiêu tiền|mấy tiền|khuyến mãi|ưu đãi|giảm giá)\b", re.IGNORECASE)
_PRODUCT_PRICE = re.compile(r"\b(?:giá|báo|còn|chốt)\s+(?:là\s+)?\d|\bgiá\b", re.IGNORECASE)
_OTHER_AMOUNT = re.compile(r"\b(?:phí|trả góp|đặt cọc|trả trước|ngân sách|tổng|hóa đơn|mỗi tháng|hoàn tiền|tặng)\b", re.IGNORECASE)
_PRODUCT_REFERENCE = re.compile(r"\b(?:máy|mẫu|dòng|sản phẩm|cái|chiếc)\s+(?:này|đó|ấy)\b", re.IGNORECASE)
_DISCOUNT_AMOUNT = re.compile(
    r"\b(?:giam(?: gia)?|bot|chiet khau)\s+"
    r"(?:(?:them|luon|la|duoc|cho|anh|chi|em|minh|ban|c|a|e)\s+){0,5}"
    r"(?:(?P<amount>\d+)\s+dong\b|"
    r"(?P<hundreds>[1-9]|mot|hai|ba|bon|tu|nam|sau|bay|tam|chin)\s+tram\b(?:\s+(?:nghin|ngan))?"
    r"(?=\s*(?:[,.!?;]|$|(?:a|nha|nhe|ne|thoi|cho|giup|gium|di|luon)\b)))"
)
_NEGATED_DISCOUNT = re.compile(r"\b(?:khong(?: the| duoc| con)?|chua|dung)\s*$")
_HUNDREDS_WORDS = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5,
                   "sau": 6, "bay": 7, "tam": 8, "chin": 9}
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
    claim_kind: str = "money"

    def as_fields(self) -> dict:
        fields = {"rule": self.rule, "expected": self.expected, "sku": self.sku, "said": self.said}
        if self.claim_kind == "discount":
            fields["claim_kind"] = "discount"
        if self.status != "mismatch":
            fields["status"] = self.status
        return fields


def vnd(amount: int | float) -> str:
    return f"{int(amount):,}".replace(",", ".") + " ₫"


from functools import lru_cache

from ecommerce_callcenter_agent.catalog.provider import Catalog, active_catalog


@lru_cache(maxsize=4)
def _voice_resolver(catalog: Catalog):
    from .phonetics import VoiceTranscriptResolver

    return VoiceTranscriptResolver(catalog=catalog)


def catalog_products(text: str) -> list[str]:
    """SKUs of the catalog products ``text`` names (the same matcher the speech rules use, with phonetic fallback)."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    cleaned = _PRONOUN_TUI.sub("tôi", text)
    seen: list[str] = []
    # The catalog matcher folds “túi” to “tui”; preserve the spoken personal pronoun.
    for _index, sku in product_mentions(cleaned):
        if sku not in seen:
            seen.append(sku)
    if not seen and cleaned.strip():
        resolved = _voice_resolver(active_catalog()).correct(cleaned)
        if resolved != cleaned:
            for _index, sku in product_mentions(resolved):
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


def _other_amount(sentence: str) -> bool:
    """A fee/total/gift amount, judged per clause: "giá 4.200.000đ, miễn phí vận chuyển" is a price."""
    return any(_OTHER_AMOUNT.search(clause) for clause in re.split(r"[,;]", sentence)
               if re.search(r"\d", clause))


def _discount_amounts(sentence: str, asserted: set[int]) -> tuple[set[int], set[int]]:
    """Read 'giảm 200k' and context-specific shorthand 'giảm 2 trăm'."""
    amounts, mentioned = set(), set()
    normalized = fold(normalize_money(sentence))
    for match in _DISCOUNT_AMOUNT.finditer(normalized):
        if match["amount"]:
            amount = int(match["amount"])
        else:
            hundreds = match["hundreds"]
            count = int(hundreds) if hundreds.isdigit() else _HUNDREDS_WORDS[hundreds]
            amount = count * 100_000
        mentioned.add(amount)
        if (not match["amount"] or amount in asserted) and not _NEGATED_DISCOUNT.search(normalized[:match.start()]):
            amounts.add(amount)
    return amounts, mentioned


class Copilot:
    def __init__(
        self,
        quote: QuoteSource,
        *,
        products: ProductFinder = catalog_products,
        llm_client: Any = None,
        model: str = "fast",
        product_name_fn: Callable[[str], str | None] | None = None,
    ) -> None:
        self.quote = quote
        self.products = products
        self.llm_client = llm_client
        self.model = model
        self.product_name_fn = product_name_fn

    async def suggest_opening(
        self,
        *,
        who: str = "anh/chị",
        call_date: str = "",
        handoff_brief: dict | None = None,
        staff_context: dict | None = None,
        transcript_turns: list[dict] | None = None,
        product_name_fn: Callable[[str], str | None] | None = None,
    ) -> str:
        """Generate a context-accurate opening suggestion from Handoff Brief, Call Brief, and live turns."""
        name_fn = product_name_fn or self.product_name_fn
        fallback = compose_opening_suggestion(
            who=who,
            handoff_brief=handoff_brief,
            staff_context=staff_context,
            transcript_turns=transcript_turns,
            product_name_fn=name_fn,
        )
        if self.llm_client is None or not _has_substantive_context(handoff_brief, staff_context, transcript_turns):
            return fallback

        skus = _collect_context_skus(handoff_brief, staff_context, transcript_turns, self.products)
        verified_quotes: dict[str, dict] = {}
        if call_date:
            for sku in skus[:3]:
                q = await self.quote(sku, call_date)
                if q:
                    verified_quotes[sku] = q

        ctx_block = _format_copilot_prompt_context(
            who=who,
            handoff_brief=handoff_brief,
            staff_context=staff_context,
            transcript_turns=transcript_turns,
            verified_quotes=verified_quotes,
            product_name_fn=name_fn,
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý Copilot cho nhân viên telesale vừa tiếp nhận cuộc gọi hotline. "
                    "Hãy soạn ĐÚNG 1 lời mở đầu (1–2 câu ngắn gọn, tự nhiên, lịch sự theo văn nói tiếng Việt, "
                    "xưng 'em' và gọi khách đúng danh xưng) để nhân viên nói ngay khi bắt máy.\n"
                    "Quy tắc bắt buộc:\n"
                    "1. Ưu tiên hiểu đúng nội dung trong Handoff Brief (lý do chuyển máy, tóm tắt, câu hỏi/vướng mắc cụ thể của khách). "
                    "Nếu Handoff Brief không có chi tiết nghiệp vụ, hãy bám sát Hồ sơ/Lịch sử khách (Call Brief) và Lời thoại thực tế trước đó.\n"
                    "2. Nếu khách đã nêu sản phẩm, nhu cầu, đơn hàng hoặc câu hỏi cụ thể: xác nhận ngắn gọn đúng điểm đó để tiếp nối ngay, "
                    "KHÔNG hỏi lại thông tin đã biết, KHÔNG dùng câu sáo rỗng kiểu 'em đã nắm nội dung vừa trao đổi với trợ lý ảo' mà không nói rõ việc gì.\n"
                    "3. Nếu khách mới gọi, chưa nêu bất kỳ nhu cầu hay sản phẩm nào mà chỉ xin gặp nhân viên: chào lịch sự và hỏi mở xem khách cần hỗ trợ sản phẩm hay đơn hàng nào.\n"
                    "4. Tuyệt đối KHÔNG tự bịa giá, khuyến mãi hay tồn kho. Chỉ nêu con số nếu có sẵn trong 'Bảng giá hiện hành đã xác minh' hoặc nói rõ là mức giá đã báo lần trước. Không đọc mã SKU/mã phiếu kỹ thuật.\n"
                    "5. Chỉ trả về nguyên văn câu nói gợi ý cho nhân viên, không ngoặc kép, không giải thích."
                ),
            },
            {"role": "user", "content": ctx_block},
        ]
        drafted = await _call_copilot_llm(self.llm_client, self.model, messages)
        if drafted and _draft_claims_valid(drafted, verified_quotes, handoff_brief, staff_context):
            return drafted
        return fallback

    async def suggest_reply(
        self,
        text: str,
        *,
        call_date: str,
        context_sku: str | None = None,
        handoff_brief: dict | None = None,
        staff_context: dict | None = None,
        transcript_turns: list[dict] | None = None,
    ) -> list[tuple[str | None, str]]:
        """Suggest a grounded reply for staff when the customer speaks during a staff-held call."""
        base_quotes = await self.price_suggestions(text, call_date=call_date, context_sku=context_sku)
        if self.llm_client is None:
            return base_quotes

        cleaned_text = _redact_for_llm(text).strip()
        if len(cleaned_text) < 2:
            return base_quotes

        skus = list(dict.fromkeys([*self.products(text), *([context_sku] if context_sku else []),
                                   *_collect_context_skus(handoff_brief, staff_context, transcript_turns, self.products)]))
        verified_quotes: dict[str, dict] = {}
        for sku in skus[:3]:
            if sku:
                q = await self.quote(sku, call_date)
                if q:
                    verified_quotes[sku] = q

        ctx_block = _format_copilot_prompt_context(
            who="anh/chị",
            handoff_brief=handoff_brief,
            staff_context=staff_context,
            transcript_turns=transcript_turns,
            verified_quotes=verified_quotes,
            product_name_fn=self.product_name_fn,
            latest_customer_text=cleaned_text,
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "Bạn là Copilot hỗ trợ nhân viên người thật đang trực tiếp trò chuyện với khách hàng (nhân viên ĐÃ tiếp nhận cuộc gọi/phiên chat rồi). "
                    "Dựa trên câu khách vừa nói, ngữ cảnh bàn giao/hồ sơ và dữ liệu giá đã xác minh, "
                    "hãy gợi ý 1 câu trả lời ngắn gọn (1–2 câu tự nhiên, xưng 'em') để nhân viên phản hồi khách.\n"
                    "Quy tắc bắt buộc:\n"
                    "1. Nhân viên người thật đang trực tiếp hỗ trợ khách, TUYỆT ĐỐI KHÔNG nói 'chuyển máy', 'chuyển cho nhân viên' hay tự nhận là trợ lý ảo; hãy trực tiếp giải đáp hoặc hỗ trợ khách chốt đơn.\n"
                    "2. Tuyệt đối KHÔNG tự bịa giá tiền, phần trăm giảm giá, tồn kho hay chính sách không có trong dữ liệu cung cấp.\n"
                    "3. Nếu khách hỏi giá hoặc nêu mức giá sai so với 'Bảng giá hiện hành đã xác minh', hãy báo/đính chính nhẹ nhàng bằng ĐÚNG mức giá hiện hành trong bảng giá xác minh (KHÔNG lặp lại con số sai khách vừa nói để tránh nhầm lẫn).\n"
                    "4. Nếu khách hỏi giá nhưng chưa rõ mẫu sản phẩm hoặc chưa có dữ liệu giá xác minh, gợi ý nhân viên hỏi xác nhận lại tên mẫu / xin phép kiểm tra bảng giá hiện hành.\n"
                    "5. Nếu khách hỏi thông tin ngoài dữ liệu hiện có (ví dụ chi tiết kỹ thuật/y tế chuyên sâu hoặc trạng thái đơn chưa tra cứu), gợi ý nhân viên phản hồi lịch sự và kiểm tra trên hệ thống cho khách.\n"
                    "6. Không đọc mã SKU/mã kỹ thuật. Chỉ trả về nguyên văn câu gợi ý, không ngoặc kép, không giải thích."
                ),
            },
            {"role": "user", "content": ctx_block},
        ]
        drafted = await _call_copilot_llm(self.llm_client, self.model, messages)
        if drafted and _draft_claims_valid(drafted, verified_quotes, handoff_brief, staff_context):
            return [(None, drafted)]
        return base_quotes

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
                    report_unverified: bool = False, allow_questions: bool = False,
                    verified_quotes: dict | None = None) -> list[Alert]:
        """Alerts for money/percent claims in ``text`` that the current quotes do not support."""
        turn_skus = self.products(text)
        fallback = turn_skus[0] if len(turn_skus) == 1 else None
        quotes: dict[str, dict | None] = {}
        alerts: list[Alert] = []
        for sentence in sentences(text):
            if sentence.endswith("?") and not allow_questions:
                continue
            claims = [c for c in extract_claims(sentence) if c.kind in ("money", "percent")]
            discounts, discount_mentions = _discount_amounts(
                sentence, {c.value for c in claims if c.kind == "money"})
            other_amount = _other_amount(sentence)
            if not discounts and (not claims or other_amount):
                continue
            first_claim = claims[0] if claims else Claim("money", min(discounts), sentence)
            skus = self.products(sentence)
            if not skus and (_PRODUCT_PRICE.search(sentence) or discounts):
                follows_product = discounts or _PRODUCT_REFERENCE.search(sentence) or (
                    report_unverified and _BARE_PRICE.search(sentence)
                )
                reference = fallback or (context_sku if not turn_skus and follows_product else None)
                if reference:
                    skus = [reference]
            if len(skus) != 1:
                if report_unverified and (_PRICE_TOPIC.search(sentence) or discounts):
                    alerts.append(_unverified(first_claim, "needs_product"))
                continue
            sku = skus[0]
            if sku not in quotes:
                quotes[sku] = await self.quote(sku, call_date)
            quote = quotes[sku]
            if not quote or _expected(quote) == "—":
                if report_unverified and (_PRICE_TOPIC.search(sentence) or discounts):
                    alerts.append(_unverified(first_claim, "quote_unavailable", sku))
                continue
            if verified_quotes is not None:
                verified_quotes[sku] = quote
            listed, final = quote.get("list_price_vnd"), quote.get("final_price_vnd")
            if discounts and isinstance(listed, int) and isinstance(final, int):
                applied = max(0, listed - final)
                for amount in sorted(discounts - {applied}):
                    alerts.append(Alert(rule=f"Báo giá hiện tại không có mức giảm {vnd(amount)}",
                                        said=amount, expected=vnd(applied), sku=sku, sentence=sentence,
                                        claim_kind="discount"))
            if other_amount:
                continue
            state = {"tool_calls": [{"name": "pricing_get_quote", "result": quote}]}
            for claim in unsupported_claims(sentence, state):
                if claim.kind not in ("money", "percent"):
                    continue
                if claim.kind == "money" and claim.value in discount_mentions:
                    continue
                alerts.append(Alert(rule=_rule(claim), said=claim.value,
                                    expected=_expected(quote), sku=sku, sentence=sentence,
                                    claim_kind=claim.kind))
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


_GENERIC_HANDOFF_WORDS = re.compile(
    r"^(?:cho\s+|tôi\s+|tui\s+|mình\s+|anh\s+|chị\s+|em\s+|ơi\s+|dạ\s+|vâng\s+|ờ\s+|ừ\s+|alo\s+)*"
    r"(?:muốn\s+|cần\s+|xin\s+|hãy\s+)?(?:gặp|chuyển(?:\s+máy)?(?:\s+cho|\s+qua|\s+sang)?|nói\s+chuyện\s+với|kết\s+nối(?:\s+với)?)\s+"
    r"(?:nhân\s+viên(?:\s+tư\s+vấn)?|người(?:\s+thật)?|tư\s+vấn\s+viên|nhân\s+\w{1,4})[\s?.!,ạnhéơi]*$",
    re.IGNORECASE,
)
_GENERIC_SUMMARY_PREFIX = re.compile(
    r"^Khách\s+(?:(?:yêu\s+cầu|đòi|muốn|xin|cần)\s+gặp\s+(?:nhân\s+viên|người(?:\s+thật)?)|cần\s+nhân\s+viên\s+hỗ\s+trợ)\.?\s*(?:Khách\s+nói:\s*«([^»]*)»)?\s*$",
    re.IGNORECASE,
)
_PII_REDACT_RE = re.compile(
    r"\[\[[A-Z0-9_]+\]\]|(?<!\w)(?:\+84|0084|0)(?:[\s.-]*\d){8,10}(?!\d)|(?<!\d)\d{12}(?!\d)|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
)


def _redact_for_llm(text: str) -> str:
    return _PII_REDACT_RE.sub("[đã ẩn]", str(text or "")).strip()


def _is_generic_handoff_utterance(text: str) -> bool:
    s = " ".join(str(text or "").strip().split())
    if not s or len(s) <= 3:
        return True
    if _GENERIC_HANDOFF_WORDS.match(s):
        return True
    low = s.lower()
    return low in {"alo", "dạ", "vâng", "cho gặp nhân viên", "gặp nhân viên", "gặp người thật"}


def _usable_profile_facts(staff_context: dict | None) -> dict[str, Any]:
    ctx = staff_context if isinstance(staff_context, dict) else {}
    mem_data = ((ctx.get("memory") or {}).get("data")) or {}
    raw_facts = ((mem_data.get("profile") or {}).get("data")) or {}
    usable: dict[str, Any] = {}
    for k, v in raw_facts.items():
        if isinstance(v, dict):
            if v.get("status") == "disputed":
                continue
            usable[k] = v
        elif v is not None and v != "":
            usable[k] = v
    return usable


def _meaningful_summary_from_brief(hb: dict) -> str:
    summary = str(hb.get("conversation_summary") or hb.get("summary") or "").strip()
    if not summary:
        return ""
    m = _GENERIC_SUMMARY_PREFIX.match(summary)
    if m:
        quoted = (m.group(1) or "").strip()
        if not quoted or _is_generic_handoff_utterance(quoted):
            return ""
        return quoted
    # Strip trailing generic quote if customer only said "cho gặp nhân viên" at the end
    summary = re.sub(
        r"\s*Khách\s+nói:\s*«([^»]*)»\s*$",
        lambda match: "" if _is_generic_handoff_utterance(match.group(1)) else match.group(0),
        summary,
    ).strip()
    if summary in ("Khách yêu cầu gặp nhân viên.", "Khách cần nhân viên hỗ trợ."):
        return ""
    return summary


def _substantive_customer_lines(transcript_turns: list[dict] | None) -> list[str]:
    out: list[str] = []
    for item in transcript_turns or []:
        if item.get("speaker") == "customer":
            txt = str(item.get("text") or "").strip()
            if txt and not _is_generic_handoff_utterance(txt):
                out.append(txt)
    return out


def _has_substantive_context(
    handoff_brief: dict | None,
    staff_context: dict | None,
    transcript_turns: list[dict] | None,
) -> bool:
    hb = handoff_brief if isinstance(handoff_brief, dict) else {}
    reason = str(hb.get("escalation_reason") or hb.get("reason") or "").strip()
    if reason in ("cau_hoi_y_te", "safety_PB06", "ngoai_pham_vi_tai_lieu", "repeat_unresolved"):
        return True
    if hb.get("product_advised") or hb.get("price_quoted_vnd") or (hb.get("facts_confirmed") and len(hb["facts_confirmed"]) > 0):
        return True
    if any(isinstance(q, str) and not _is_generic_handoff_utterance(q) for q in (hb.get("open_questions") or [])):
        return True
    if _meaningful_summary_from_brief(hb):
        return True
    ctx = staff_context if isinstance(staff_context, dict) else {}
    mem_data = ((ctx.get("memory") or {}).get("data")) or {}
    usable = _usable_profile_facts(staff_context)
    meaningful_keys = {k for k in usable if k not in ("honorific", "preferred_channel")}
    if meaningful_keys:
        return True
    if ((mem_data.get("episodic") or {}).get("items")) or ((mem_data.get("commerce") or {}).get("quotes_history")) or ((mem_data.get("commerce") or {}).get("orders")):
        return True
    if _substantive_customer_lines(transcript_turns):
        return True
    return False


def _collect_context_skus(
    handoff_brief: dict | None,
    staff_context: dict | None,
    transcript_turns: list[dict] | None,
    finder: ProductFinder,
) -> list[str]:
    skus: list[str] = []

    def _add(s: str | None) -> None:
        if s and s.upper().startswith("SKU-") and s.upper() not in skus:
            skus.append(s.upper())

    hb = handoff_brief if isinstance(handoff_brief, dict) else {}
    _add(hb.get("product_advised") if isinstance(hb.get("product_advised"), str) else None)
    for q in hb.get("open_questions") or []:
        if isinstance(q, str) and not _is_generic_handoff_utterance(q):
            for s in finder(q):
                _add(s)
    msum = _meaningful_summary_from_brief(hb)
    if msum:
        for s in finder(msum):
            _add(s)

    usable = _usable_profile_facts(staff_context)
    for k in ("product_advised", "product_interest", "variant_sku"):
        val = _clean_fact_val(usable.get(k))
        if isinstance(val, str):
            _add(val)
            for s in finder(val):
                _add(s)

    for txt in reversed(_substantive_customer_lines(transcript_turns)):
        for s in finder(txt):
            _add(s)
    return skus


def _format_copilot_prompt_context(
    *,
    who: str,
    handoff_brief: dict | None,
    staff_context: dict | None,
    transcript_turns: list[dict] | None,
    verified_quotes: dict[str, dict],
    product_name_fn: Callable[[str], str | None] | None,
    latest_customer_text: str = "",
) -> str:
    hb = handoff_brief if isinstance(handoff_brief, dict) else {}
    ctx = staff_context if isinstance(staff_context, dict) else {}
    mem_data = ((ctx.get("memory") or {}).get("data")) or {}
    usable = _usable_profile_facts(staff_context)
    episodic = ((mem_data.get("episodic") or {}).get("items")) or []
    commerce = mem_data.get("commerce") or {}

    def _pname(val: Any) -> str:
        s = str(val or "").strip()
        if s.upper().startswith("SKU-") and product_name_fn is not None:
            return product_name_fn(s.upper()) or s
        return s

    parts: list[str] = [f"Cách xưng hô với khách: {who if who and who != 'anh chị' else 'anh/chị'}"]

    # 1. Handoff Brief
    hb_lines: list[str] = []
    reason = str(hb.get("escalation_reason") or hb.get("reason") or "").strip()
    reason_map = {
        "cau_hoi_y_te": "Khách hỏi về an toàn / y tế cần tư vấn viên chuyên môn",
        "khach_yeu_cau_gap_nguoi": "Khách yêu cầu gặp nhân viên",
        "ngoai_pham_vi_tai_lieu": "Vấn đề ngoài phạm vi trợ lý ảo / chưa giải quyết xong",
    }
    if reason:
        hb_lines.append(f"- Lý do chuyển máy: {reason_map.get(reason, reason)}")
    msum = _meaningful_summary_from_brief(hb)
    if msum:
        hb_lines.append(f"- Tóm tắt bàn giao: {_redact_for_llm(msum)}")
    open_qs = [
        _redact_for_llm(q)
        for q in (hb.get("open_questions") or [])
        if isinstance(q, str) and not _is_generic_handoff_utterance(q)
    ]
    if open_qs:
        hb_lines.append(f"- Câu hỏi / yêu cầu còn mở của khách: {'; '.join(open_qs[:3])}")
    if hb.get("product_advised"):
        hb_lines.append(f"- Sản phẩm đang bàn: {_pname(hb['product_advised'])}")
    if isinstance(hb.get("price_quoted_vnd"), (int, float)):
        hb_lines.append(f"- Giá đã báo trước đó: {vnd(hb['price_quoted_vnd'])}")
    if isinstance(hb.get("facts_confirmed"), dict) and hb["facts_confirmed"]:
        fc = ", ".join(f"{k}={_redact_for_llm(str(v))}" for k, v in list(hb["facts_confirmed"].items())[:6])
        hb_lines.append(f"- Thông tin khách đã xác nhận: {fc}")
    parts.append("HANDOFF BRIEF:\n" + ("\n".join(hb_lines) if hb_lines else "(Không có thông tin nghiệp vụ trong Handoff Brief — khách chỉ yêu cầu gặp nhân viên)"))

    # 2. Call Brief / Customer Memory
    cb_lines: list[str] = []
    for k, raw_v in usable.items():
        val = raw_v.get("product_name") if isinstance(raw_v, dict) and raw_v.get("product_name") else _clean_fact_val(raw_v)
        if k in ("product_advised", "product_interest"):
            val = _pname(val)
        elif k.endswith("_vnd") and isinstance(val, (int, float)):
            val = vnd(val)
        elif k.endswith("_m2") and isinstance(val, (int, float)):
            val = f"{val} m²"
        cb_lines.append(f"- {k}: {_redact_for_llm(str(val))}")
    if episodic and isinstance(episodic[-1], dict) and episodic[-1].get("summary"):
        ep_date = episodic[-1].get("date") or ""
        cb_lines.append(f"- Lần liên hệ trước ({ep_date}): {_redact_for_llm(str(episodic[-1]['summary']))}")
    for qh in (commerce.get("quotes_history") or [])[-2:]:
        if isinstance(qh, dict) and isinstance(qh.get("price_quoted_vnd"), (int, float)):
            cb_lines.append(f"- Lịch sử báo giá ({qh.get('quoted_on') or 'trước đó'}): {_pname(qh.get('product_name') or qh.get('sku'))} = {vnd(qh['price_quoted_vnd'])}")
    for od in (commerce.get("orders") or [])[:2]:
        if isinstance(od, dict):
            cb_lines.append(f"- Đơn hàng đã ghi nhận: {od.get('order_id') or ''} (trạng thái: {od.get('status') or 'chưa rõ'})")
    parts.append("HỒ SƠ & LỊCH SỬ KHÁCH (CALL BRIEF):\n" + ("\n".join(cb_lines) if cb_lines else "(Khách mới hoặc chưa định danh, chưa có lịch sử lưu trữ)"))

    # 3. Live transcript turns
    t_lines: list[str] = []
    for t in (transcript_turns or [])[-8:]:
        sp = {"customer": "Khách", "bot": "Trợ lý AI", "staff": "Nhân viên"}.get(t.get("speaker") or "", "Khách")
        txt = _redact_for_llm(t.get("text") or "")
        # Strip internal handoff ticket codes from bot announcement so LLM doesn't repeat them
        txt = re.sub(r",?\s*mã\s+tiếp\s+nhận\s+HO-[A-Za-z0-9-]+", "", txt, flags=re.I)
        if txt:
            t_lines.append(f"- {sp}: {txt}")
    parts.append("LỜI THOẠI TRONG CUỘC GỌI NÀY:\n" + ("\n".join(t_lines) if t_lines else "(Chưa có lời thoại)"))

    # 4. Verified current quotes from MCP tool
    q_lines: list[str] = []
    for sku, q in verified_quotes.items():
        pname = _pname(sku)
        q_lines.append(f"- {pname}: giá hiện hành {_expected(q)}")
    parts.append("BẢNG GIÁ HIỆN HÀNH ĐÃ XÁC MINH TỪ HỆ THỐNG:\n" + ("\n".join(q_lines) if q_lines else "(Chưa tra cứu sản phẩm cụ thể)"))

    if latest_customer_text:
        parts.append(f"CÂU KHÁCH VỪA NÓI CẦN PHẢN HỒI NGAY:\n{_redact_for_llm(latest_customer_text)}")
    return "\n\n".join(parts)


async def _call_copilot_llm(llm_client: Any, model: str, messages: list[dict[str, str]]) -> str:
    from ecommerce_callcenter_agent.llm.client import hard_timeout

    try:
        resp = await hard_timeout(
            llm_client.acompletion(model=model, messages=messages, max_tokens=170, temperature=0.2),
            4.5,
        )
        choices = getattr(resp, "choices", None) or []
        content = getattr(choices[0].message, "content", "") if choices else ""
        cleaned = " ".join(str(content or "").strip().strip('"\'«»“”').split())
        # Never expose raw SKU or ticket IDs in spoken suggestion
        cleaned = re.sub(r"\s*\(?\bSKU-[A-Z0-9-]+\b\)?", "", cleaned, flags=re.I)
        cleaned = re.sub(r",?\s*mã\s+tiếp\s+nhận\s+HO-[A-Za-z0-9-]+", "", cleaned, flags=re.I)
        return " ".join(cleaned.split())
    except Exception:  # noqa: BLE001
        LOGGER.debug("copilot LLM draft skipped, falling back to deterministic suggestion", exc_info=True)
        return ""


def _draft_claims_valid(
    draft: str,
    verified_quotes: dict[str, dict],
    handoff_brief: dict | None,
    staff_context: dict | None,
) -> bool:
    """Reject any LLM draft that invents a money/percent figure not backed by verified quotes or brief."""
    normalized_draft = re.sub(r"(\d)\s*₫", r"\1đ", draft)
    claims = [c for c in extract_claims(normalized_draft) if c.kind in ("money", "percent")]
    if not claims:
        return True
    allowed_numbers: set[int] = set()
    tool_calls = []
    for q in verified_quotes.values():
        tool_calls.append({"name": "pricing_get_quote", "result": q})
        for key in ("final_price_vnd", "list_price_vnd", "discount_percent"):
            if isinstance(q.get(key), (int, float)):
                allowed_numbers.add(int(q[key]))
        for promo in q.get("promotions") or q.get("applied_promotions") or []:
            if isinstance(promo, dict):
                for pk in ("discount_percent", "discount_vnd", "value"):
                    if isinstance(promo.get(pk), (int, float)):
                        allowed_numbers.add(int(promo[pk]))
    hb = handoff_brief if isinstance(handoff_brief, dict) else {}
    if isinstance(hb.get("price_quoted_vnd"), (int, float)):
        allowed_numbers.add(int(hb["price_quoted_vnd"]))
    usable = _usable_profile_facts(staff_context)
    for k in ("price_quoted_vnd", "budget_vnd"):
        val = _clean_fact_val(usable.get(k))
        if isinstance(val, (int, float)):
            allowed_numbers.add(int(val))
    ctx = staff_context if isinstance(staff_context, dict) else {}
    mem_data = ((ctx.get("memory") or {}).get("data")) or {}
    for qh in ((mem_data.get("commerce") or {}).get("quotes_history")) or []:
        if isinstance(qh, dict) and isinstance(qh.get("price_quoted_vnd"), (int, float)):
            allowed_numbers.add(int(qh["price_quoted_vnd"]))
    if tool_calls and not unsupported_claims(normalized_draft, {"tool_calls": tool_calls}):
        return True
    return all(int(c.value) in allowed_numbers for c in claims)


def _clean_fact_val(raw: Any) -> Any:
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return raw


def compose_opening_suggestion(
    *,
    who: str = "anh/chị",
    handoff_brief: dict | None = None,
    staff_context: dict | None = None,
    recent_product_names: list[str] | None = None,
    transcript_turns: list[dict] | None = None,
    product_name_fn: Callable[[str], str | None] | None = None,
) -> str:
    """Context-faithful deterministic opening suggestion (used directly when no substantive context exists, or as LLM fallback)."""
    hb = handoff_brief if isinstance(handoff_brief, dict) else {}
    ctx = staff_context if isinstance(staff_context, dict) else {}
    mem_data = ((ctx.get("memory") or {}).get("data")) or {}
    profile_facts = _usable_profile_facts(staff_context)
    episodic_items = ((mem_data.get("episodic") or {}).get("items")) or []
    commerce = mem_data.get("commerce") or {}

    salute = (who or "").strip()
    if not salute or salute in ("anh chị", "mình"):
        hon = str(_clean_fact_val(profile_facts.get("honorific")) or "").strip().lower()
        cname = str(hb.get("customer_name") or _clean_fact_val(profile_facts.get("customer_name")) or "").strip()
        if cname and not cname.startswith("["):
            short_name = cname.split()[-1] if len(cname.split()) > 1 and hon in ("anh", "chị") else cname
            salute = f"{hon} {short_name}".strip() if hon in ("anh", "chị") and not cname.lower().startswith(("anh ", "chị ")) else cname
        elif hon in ("anh", "chị"):
            salute = hon
        else:
            salute = "anh/chị"

    # Case 0: Customer has NO substantive handoff brief, NO memory, and NO prior topic (e.g. just said "cho tôi gặp nhân viên")
    if not _has_substantive_context(handoff_brief, staff_context, transcript_turns) and not recent_product_names:
        return (
            f"Dạ em chào {salute}, em là nhân viên tư vấn của shop xin nghe ạ. "
            f"Hiện {salute} đang cần bên em hỗ trợ về sản phẩm hay đơn hàng nào để em kiểm tra giúp mình ngay ạ?"
        )

    def _resolve_prod(val: Any) -> str:
        s = str(val or "").strip()
        if not s:
            return ""
        if s.upper().startswith("SKU-") and product_name_fn is not None:
            return product_name_fn(s.upper()) or ""
        return "" if s.upper().startswith("SKU-") else s

    product = ""
    if recent_product_names:
        product = next((p for p in recent_product_names if p), "")
    if not product:
        for raw_p in (
            hb.get("product_advised"),
            (profile_facts.get("product_advised") or {}).get("product_name") if isinstance(profile_facts.get("product_advised"), dict) else None,
            _clean_fact_val(profile_facts.get("product_advised")),
            (profile_facts.get("product_interest") or {}).get("product_name") if isinstance(profile_facts.get("product_interest"), dict) else None,
            _clean_fact_val(profile_facts.get("product_interest")),
        ):
            product = _resolve_prod(raw_p)
            if product:
                break
    if not product and transcript_turns:
        for line in reversed(_substantive_customer_lines(transcript_turns)):
            for sku in catalog_products(line):
                product = _resolve_prod(sku)
                if product:
                    break
            if product:
                break

    details: list[str] = []
    room = _clean_fact_val(profile_facts.get("room_area_m2"))
    if isinstance(room, (int, float)) and room > 0:
        details.append(f"cho phòng {int(room) if float(room).is_integer() else room} m²")
    size = str(_clean_fact_val(profile_facts.get("size")) or "").strip()
    if size and len(size) <= 12:
        details.append(f"size {size}")

    quoted_price = hb.get("price_quoted_vnd")
    if not isinstance(quoted_price, (int, float)):
        quotes = commerce.get("quotes_history") or []
        if quotes and isinstance(quotes[-1], dict):
            qp = quotes[-1].get("price_quoted_vnd")
            qname = _resolve_prod(quotes[-1].get("product_name") or quotes[-1].get("sku"))
            if isinstance(qp, (int, float)) and (not product or not qname or qname == product):
                quoted_price = qp
                if not product and qname:
                    product = qname
    if isinstance(quoted_price, (int, float)) and quoted_price > 0:
        details.append(f"mức giá đã báo {vnd(quoted_price)}")

    orders = commerce.get("orders") or []
    order_id = str(_clean_fact_val(profile_facts.get("order_id")) or "").strip()
    if not order_id and orders and isinstance(orders[0], dict):
        order_id = str(orders[0].get("order_id") or "").strip()
    if not order_id:
        m_ord = re.search(r"\b(ORD-[A-Z0-9-]+|DH[0-9A-Z-]+)\b", str(hb.get("conversation_summary") or ""))
        if m_ord:
            order_id = m_ord.group(1)

    reason = str(hb.get("escalation_reason") or hb.get("reason") or "").strip()
    open_qs = [
        _redact_for_llm(q).rstrip(".")
        for q in (hb.get("open_questions") or [])
        if isinstance(q, str) and q.strip() and not _is_generic_handoff_utterance(q)
    ]
    msum = _meaningful_summary_from_brief(hb)
    cust_lines = _substantive_customer_lines(transcript_turns)
    blocker = str(_clean_fact_val(profile_facts.get("blocker")) or _clean_fact_val(profile_facts.get("objection")) or "").strip()

    if order_id and not product:
        context_clause = f"em nắm được mình đang cần hỗ trợ về đơn hàng {order_id}"
    elif product:
        detail_str = (" " + ", ".join(details[:2])) if details else ""
        context_clause = f"em nắm được mình đang quan tâm {product}{detail_str}"
    elif episodic_items and isinstance(episodic_items[-1], dict) and episodic_items[-1].get("summary"):
        ep_sum = _redact_for_llm(str(episodic_items[-1]["summary"])).rstrip(".")
        if len(ep_sum) > 90:
            ep_sum = ep_sum[:89].rstrip() + "…"
        context_clause = f"em nắm được lần trước mình đã trao đổi về {ep_sum[:1].lower() + ep_sum[1:] if ep_sum else ep_sum}"
    elif open_qs:
        q0 = open_qs[0] if len(open_qs[0]) <= 85 else open_qs[0][:84].rstrip() + "…"
        return (
            f"Dạ em chào {salute}, em là nhân viên tư vấn xin phép tiếp nối hỗ trợ mình ạ. "
            f"Em thấy mình đang hỏi «{q0}», để em kiểm tra và giải đáp chi tiết ngay cho {salute} nhé ạ?"
        )
    elif cust_lines:
        last_c = _redact_for_llm(cust_lines[-1])
        if len(last_c) > 85:
            last_c = last_c[:84].rstrip() + "…"
        return (
            f"Dạ em chào {salute}, em là nhân viên tư vấn xin phép tiếp nối hỗ trợ mình ạ. "
            f"Về nội dung mình vừa nêu «{last_c}», để em tư vấn và xử lý trực tiếp ngay cho {salute} nhé ạ?"
        )
    elif msum:
        ms = _redact_for_llm(msum).rstrip(".")
        if len(ms) > 90:
            ms = ms[:89].rstrip() + "…"
        context_clause = f"em đã nhận thông tin bàn giao ({ms})"
    else:
        return (
            f"Dạ em chào {salute}, em là nhân viên tư vấn của shop xin nghe ạ. "
            f"Hiện {salute} đang cần bên em hỗ trợ về sản phẩm hay đơn hàng nào để em kiểm tra giúp mình ngay ạ?"
        )

    if reason in ("cau_hoi_y_te", "safety_PB06"):
        q_part = f" và băn khoăn «{open_qs[0][:75]}»" if open_qs else ""
        followup = f"Để em tư vấn kỹ phần độ an toàn, phù hợp sử dụng{q_part} giúp {salute} ngay nhé ạ."
    elif open_qs:
        q_short = open_qs[0] if len(open_qs[0]) <= 90 else open_qs[0][:89].rstrip() + "…"
        followup = f"Về câu hỏi «{q_short}», để em giải đáp và hỗ trợ xử lý ngay cho {salute} nhé ạ?"
    elif blocker:
        followup = f"Không biết về điểm «{blocker}» {salute} đã cân nhắc thêm chưa ạ, để em hỗ trợ tiếp cho mình luôn nhé?"
    elif product:
        followup = f"{salute[:1].upper() + salute[1:]} còn băn khoăn điểm nào về mẫu này hay muốn em kiểm tra ưu đãi hiện hành để chốt đơn luôn ạ?"
    else:
        followup = f"Để em kiểm tra và hỗ trợ xử lý tiếp ngay cho {salute} nhé ạ?"

    return f"Dạ em chào {salute}, em là nhân viên tư vấn xin phép tiếp nối hỗ trợ mình — {context_clause}. {followup}"
