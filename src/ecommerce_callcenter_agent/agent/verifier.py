"""Runtime claim verifier: every number the agent asserts must have a source.

A claim is a money amount, a percentage or a policy duration (ngày/tháng/năm) stated as
true. Its sources are, and are only:

* tool results this call received (prices, stock, promotions, order totals...);
* policy text retrieval selected for this call date (already version-filtered);
* the dated memory of earlier calls (call brief);
* claims the verifier already accepted earlier in this call (``verified_claims``).

The customer's words are never a source. That one rule is what stops a customer's "14
ngày, đúng không?" from coming back as the agent's own statement two turns later, for any
policy and any number, without a rule written for that case.

A number the agent *rejects* or attributes to someone else ("không phải 14 ngày như trên
web", "giá hôm trước là ...") is not an assertion and is not checked.
"""
from __future__ import annotations

import datetime
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.turn_kind import sentences
from ecommerce_callcenter_agent.agent.working import normalise
from ecommerce_callcenter_agent.perception.numbers import money_values

_DURATION = re.compile(
    r"(?<![\d/])(\d{1,3})(?:\s*(?:-|–|đến|tới)\s*(\d{1,3}))?\s*(ngày|tháng|năm)\b(?!\s*\d)",
    re.IGNORECASE)
_DATE_PREFIX = re.compile(r"(?:ngày|hôm|vào|mùng|mồng)\s*$", re.IGNORECASE)
_PERCENT = re.compile(r"(\d{1,3})(?:[.,]\d+)?\s*%")
_DATE_CLAIM = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
_DATE_CUE = re.compile(r"hết hạn|hạn|đến hết|áp dụng đến|kết thúc|còn đến", re.IGNORECASE)
_NEGATED_BEFORE = re.compile(
    r"(?:không phải|chứ không|không còn|thay vì|thay cho|trước đây|trước kia|bản cũ|"
    r"chính sách cũ|đã hết hiệu lực|không áp dụng|chứ không phải)\s*(?:là\s*)?[^.?!]{0,25}$",
    re.IGNORECASE)
_ATTRIBUTED_AFTER = re.compile(
    r"^\s*[^.?!]{0,50}(?:như (?:anh|chị|bạn|mình|khách|em|cô|chú)\s*(?:đã\s*)?(?:nói|đọc|thấy|hỏi|nghe|nhắc)|"
    r"trên web|trên mạng|trước đây|đã hết hiệu lực|cũ\b)", re.IGNORECASE)
_BUDGET = re.compile(r"ngân sách|tầm tiền|budget", re.IGNORECASE)

MIN_MONEY = 1000


@dataclass(frozen=True)
class Claim:
    kind: str          # money | percent | date | duration:<unit>
    value: int
    sentence: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.value}"


def _unit_key(unit: str) -> str:
    return "duration:" + normalise(unit)


def _asserted(sentence: str, start: int, end: int) -> bool:
    before, after = sentence[:start], sentence[end:]
    return not (_NEGATED_BEFORE.search(before) or _ATTRIBUTED_AFTER.search(after))


def extract_claims(text: str) -> list[Claim]:
    """Asserted numeric claims in a reply, sentence by sentence."""
    claims: list[Claim] = []
    for sentence in sentences(text):
        for match in _DURATION.finditer(sentence):
            if _DATE_PREFIX.search(sentence[:match.start()]):
                continue
            if not _asserted(sentence, match.start(), match.end()):
                continue
            for group in (1, 2):
                if match.group(group):
                    claims.append(Claim(_unit_key(match.group(3)), int(match.group(group)), sentence))
        for match in _DATE_CLAIM.finditer(sentence):
            if _DATE_CUE.search(sentence) and _asserted(sentence, match.start(), match.end()):
                claims.append(Claim("date", int(match.group(1)) * 100 + int(match.group(2)), sentence))
        for match in _PERCENT.finditer(sentence):
            if _asserted(sentence, match.start(), match.end()):
                claims.append(Claim("percent", int(match.group(1)), sentence))
        if _BUDGET.search(sentence):
            continue  # the customer's own budget, repeated back to them
        for amount in money_values(sentence):
            if amount < MIN_MONEY:
                continue
            position = _money_position(sentence, amount)
            if position is not None and not _asserted(sentence, *position):
                continue
            claims.append(Claim("money", amount, sentence))
    return claims


def _money_position(sentence: str, amount: int) -> tuple[int, int] | None:
    digits = re.sub(r"(?<=\d)[.,\s](?=\d)", "", sentence)
    if digits != sentence:
        # Locate on the original text approximately by the leading digits.
        lead = str(amount)[:2]
        index = sentence.find(lead)
        return (index, index + len(lead)) if index >= 0 else None
    index = sentence.find(str(amount))
    return (index, index + len(str(amount))) if index >= 0 else None


# -- sources -----------------------------------------------------------------------

_KEY_KIND = (("_vnd", "money"), ("price", "money"), ("total", "money"),
             ("_days", "duration:ngay"), ("_months", "duration:thang"),
             ("_years", "duration:nam"), ("percent", "percent"), ("pct", "percent"),
             ("rate", "percent"))


def _text_claims(text: str, acc: dict[str, set[int]]) -> None:
    """Every number-with-unit in a source text, asserted or not: a source may say anything."""
    for match in _DURATION.finditer(text or ""):
        for group in (1, 2):
            if match.group(group):
                acc.setdefault(_unit_key(match.group(3)), set()).add(int(match.group(group)))
    for match in _PERCENT.finditer(text or ""):
        acc.setdefault("percent", set()).add(int(match.group(1)))
    for amount in money_values(text or ""):
        acc.setdefault("money", set()).add(amount)


def _walk(value, acc: dict[str, set[int]], key: str = "") -> None:
    """Collect typed numbers; percentage provenance is scoped to its promo/quote record."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)) and float(value).is_integer():
        number = int(value)
        lowered = key.lower()
        for suffix, kind in _KEY_KIND:
            if suffix in lowered:
                acc.setdefault(kind, set()).add(number)
        if number >= MIN_MONEY:
            acc.setdefault("money", set()).add(number)
    elif isinstance(value, dict):
        for name, item in value.items():
            _walk(item, acc, str(name))
        # Only explicit percentage metadata, or a discount/list-price ratio in this
        # same record, can establish a percent. Never infer percent from unrelated values.
        if value.get("type") in ("percent", "percent_second_item"):
            for item in value.values():
                if isinstance(item, (int, float)) and not isinstance(item, bool) and 1 <= item <= 100:
                    acc.setdefault("percent", set()).add(round(item))
        discount, listed = value.get("discount_vnd"), value.get("list_price_vnd")
        if (isinstance(discount, (int, float)) and isinstance(listed, (int, float))
                and listed > 0 and discount >= 0):
            acc.setdefault("percent", set()).add(round(discount * 100 / listed))
        if isinstance(value.get("list_price_vnd"), (int, float)) and value["list_price_vnd"] > 0:
            for promo in value.get("applied_promos") or []:
                if isinstance(promo, dict) and isinstance(promo.get("discount_vnd"), (int, float)):
                    acc.setdefault("percent", set()).add(
                        round(promo["discount_vnd"] * 100 / value["list_price_vnd"]))
        for name, item in value.items():
            if isinstance(item, str):
                _text_dates(item, acc)
    elif isinstance(value, list):
        for item in value:
            _walk(item, acc, key)
    elif isinstance(value, str):
        _text_claims(value, acc)
        _text_dates(value, acc)


def _text_dates(text: str, acc: dict[str, set[int]]) -> None:
    for match in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", text or ""):
        acc.setdefault("date", set()).add(int(match.group(3)) * 100 + int(match.group(2)))
    for match in _DATE_CLAIM.finditer(text or ""):
        acc.setdefault("date", set()).add(int(match.group(1)) * 100 + int(match.group(2)))

def _tool_payloads(state: dict) -> Iterable:
    for message in state.get("messages") or []:
        if isinstance(message, ToolMessage):
            try:
                yield json.loads(message.content)
            except (TypeError, ValueError):
                continue
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes") or []:
        yield outcome.get("payload")
    for trace in state.get("tool_calls") or []:
        yield trace.get("result")


def source_values(state: dict) -> dict[str, set[int]]:
    """Numbers each kind of claim may be drawn from, keyed by claim kind."""
    acc: dict[str, set[int]] = {}
    for payload in _tool_payloads(state):
        _walk(payload, acc)
    for item in ((state.get("retrieval_context") or {}).get("policy") or {}).get("items") or []:
        _text_dates(str(item.get("content") or ""), acc)
        _text_claims(str(item.get("content") or ""), acc)
    # From memory, only what the shop said or did: quotes it gave and orders it placed. A
    # remembered budget or competitor price is the customer's number, and the customer is
    # never a source -- "giá em báo hôm trước là 5 triệu" must not be sourced by "ngân sách
    # khoảng 5 triệu".
    brief = state.get("call_brief") or {}
    remembered: dict[str, set[int]] = {}
    _walk({key: brief.get(key) for key in ("products_advised", "orders")}, remembered)
    shop_money = set(acc.get("money", set())) | remembered.get("money", set())
    # Arithmetic on the shop's own figures is not a new figure: a saving is the difference
    # of two prices (today's against the one quoted last time), a price with a surcharge is
    # their sum ("1.690.000đ + phụ thu 50.000đ = 1.740.000đ").
    acc.setdefault("money", set()).update(
        value for a in shop_money for b in shop_money if a != b
        for value in (abs(a - b), a + b))
    for kind, values in remembered.items():
        acc.setdefault(kind, set()).update(values)
    _text_dates(json.dumps(brief, ensure_ascii=False), acc)
    for key in state.get("verified_claims") or []:
        kind, _, value = str(key).rpartition(":")
        if value.isdigit():
            acc.setdefault(kind, set()).add(int(value))
    return acc


#: Words every product name shares with its category or status tag; they identify no product.
_GENERIC_NAME_TOKENS = frozenset({
    "may", "loc", "khong", "khi", "nuoc", "giay", "chay", "bo", "ao", "khoac", "noi", "chien",
    "quat", "dien", "combo", "bo", "phu", "kien", "cho", "be", "me", "cua", "va", "voi", "the",
    "thao", "nam", "nu", "tre", "em", "dung", "hang", "loai", "ngung", "ban"})


def _prices_by_product(state: dict) -> dict[str, set[int]]:
    """Every price a tool or memory attached to a product in this call, by parent SKU."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    resolver = default_resolver()
    prices: dict[str, set[int]] = {}

    def add(sku, *values):
        parent = resolver.parent_of(sku)
        if parent:
            prices.setdefault(parent, set()).update(
                v for v in values if isinstance(v, int) and not isinstance(v, bool))

    for event in tool_events(state):
        data = event.get("data") if event["ok"] else None
        if not isinstance(data, dict):
            continue
        if event["name"] == "pricing_get_quote":
            add(data.get("sku"), data.get("final_price_vnd"), data.get("list_price_vnd"))
        elif event["name"] == "pricing_quote_order":
            for unit in data.get("units") or []:
                if isinstance(unit, dict):
                    add(unit.get("sku"), unit.get("final_price_vnd"), unit.get("list_price_vnd"))
        elif event["name"] == "catalog_search":
            for item in data.get("items") or []:
                if isinstance(item, dict):
                    base = item.get("list_price_vnd")
                    add(item.get("sku"), base, *[base + v.get("price_delta_vnd", 0)
                                                for v in item.get("variants") or []
                                                if isinstance(base, int)])
    for quote in (state.get("call_brief") or {}).get("products_advised") or []:
        if isinstance(quote, dict):
            add(quote.get("variant_sku") or quote.get("sku"), quote.get("price_quoted_vnd"))
    return prices


def _distinctive_tokens(parents: list[str]) -> dict[str, set[str]]:
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    names = {p: {t for t in re.findall(r"[a-z0-9]+", normalise((resolver.product(p) or {}).get("name", "")))
                 if not t.isdigit()} - _GENERIC_NAME_TOKENS for p in parents}
    out = {}
    for parent, tokens in names.items():
        others = set().union(*(t for p, t in names.items() if p != parent)) if len(names) > 1 else set()
        out[parent] = tokens - others
    return out


def _distinctive_phrases(parents: list[str], distinctive: dict[str, set[str]]) -> dict[str, set[str]]:
    """Unique adjacent bigrams for products whose single tokens are all shared with siblings
    (e.g. 'AirPure Pro' vs 'Xiaomi Smart 4 Pro' when both share 'pro' with each other and
    'airpure'/'4' with X/Y/4 Lite)."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    bigrams: dict[str, set[str]] = {}
    for parent in parents:
        tokens = [t for t in re.findall(r"[a-z0-9]+", normalise((resolver.product(parent) or {}).get("name", "")))
                  if t not in _GENERIC_NAME_TOKENS]
        bigrams[parent] = {f"{tokens[i]} {tokens[i + 1]}" for i in range(len(tokens) - 1)}
    out: dict[str, set[str]] = {}
    for parent, phrases in bigrams.items():
        if distinctive.get(parent):
            continue
        others = set().union(*(b for p, b in bigrams.items() if p != parent)) if len(bigrams) > 1 else set()
        unique = phrases - others
        if unique:
            out[parent] = unique
    return out


#: A written amount in normalised text, where "đ" is "d".
_FLAT_MONEY = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d{3})+|\d{5,})\s*(?:dong|d|vnd)?(?![a-z0-9])")


def _name_heads(parents: list[str]) -> dict[str, str]:
    """The kind of goods a name opens with ("máy lọc không", "màng lọc thay"), when it is the
    product's own among those priced. A name such as "Máy lọc không khí AirPure X" has no word
    of its own next to "Màng lọc thay thế AirPure X/Y"; its opening still tells them apart."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    heads = {p: " ".join(re.findall(r"[a-z0-9]+", normalise((resolver.product(p) or {}).get("name", "")))[:3])
             for p in parents}
    return {p: head for p, head in heads.items()
            if len(head.split()) == 3 and list(heads.values()).count(head) == 1}


#: A product named inside a comparative, compatibility, or unpriced-gift modifier phrase
#: ("AirPure Y hơn AirPure X...", "màng lọc hợp với Xiaomi Smart 4 Pro...", "dùng chung cho cả bản 4 Lite và 4 Pro",
#: "tặng kèm màng lọc"), not as the grammatical subject whose price the clause states. Bare "kèm" is intentionally
#: excluded because "máy A 2.990.000đ kèm màng lọc 590.000đ" prices two separate items.
_MODIFIER_CLAUSE = re.compile(
    r"(?:^|[\s,(])(?:"
    r"so voi|hon|khac voi|(?<!cung )nhu|"
    r"(?:phu )?hop voi|tuong thich(?: voi)?|dung chung(?: voi| cho)?|lap chung(?: voi| cho)?|"
    r"dung cho|danh cho|thay(?: the)? cho|lap cho|gan cho|"
    r"tang kem|kem qua|gom qua"
    r")\b([^,.;:!?\n]{0,55})$"
)
_POSSESSIVE_MODIFIER = re.compile(r"(?:^|[\s,(])cua\b([^,.;:!?\n]{0,45})$")
#: Clause-level verbs/conjunctions that end a modifier phrase and introduce a new subject.
#: Bare "va" is intentionally NOT a break so "dùng chung cho cả bản 4 Lite và 4 Pro" stays a modifier.
_MODIFIER_BREAK = re.compile(
    r"\b(?:gia|con|chi con|la|thi|nhung|co gia|dang|hien|ben em co|shop co)\b")
#: An accessory noun right before an amount ("kèm màng lọc 590.000đ"): never overwrite with a host machine's price.
_ACCESSORY_BEFORE = re.compile(
    r"\b(?:mang loc|loi loc|bo loc|bo loi|tui tru|phu kien)(?:\s+thay\s+the)?(?:\s+du\s+phong)?[^,.;:!?\d]{0,20}$"
)


def _is_accessory_sku(sku: str) -> bool:
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    product = default_resolver().product(sku) or {}
    return str(product.get("category") or "").endswith("phu-kien")


def _edition_pair_marks(flat: str, parents: list[str]) -> tuple[set[str], list[tuple[int, str]]]:
    """Disambiguate discontinued vs active successor SKUs sharing the same base name."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    marks: list[tuple[int, str]] = []
    paired_discontinued: set[str] = set()
    parent_set = set(parents)
    for disc in parents:
        attrs = (resolver.product(disc) or {}).get("attributes") or {}
        if not attrs.get("discontinued"):
            continue
        succ = attrs.get("successor_sku")
        if succ not in parent_set:
            continue
        paired_discontinued.add(disc)
        disc_name = normalise((resolver.product(disc) or {}).get("name", ""))
        years = set(re.findall(r"\b20\d{2}\b", disc_name))
        old_cues = [rf"\b{y}\b" for y in sorted(years)] + [
            r"\b(?:ban |doi |mau )?cu\b", r"\bngung (?:ban|kinh doanh)\b",
        ]
        old_rx = re.compile("|".join(old_cues))
        succ_tokens = [
            t for t in re.findall(r"[a-z0-9]+", normalise((resolver.product(succ) or {}).get("name", "")))
            if t not in _GENERIC_NAME_TOKENS
        ]
        base_phrase = " ".join(succ_tokens) if succ_tokens else ""
        for match in old_rx.finditer(flat):
            marks.append((match.start(), disc))
        if base_phrase:
            for match in re.finditer(rf"(?<!\w){re.escape(base_phrase)}(?!\w)", flat):
                # When followed directly by an old-edition cue ("AirPure X ban 2024"), keep on disc.
                tail = flat[match.end():match.end() + 24]
                if not old_rx.search(tail):
                    marks.append((match.start(), succ))
        for match in re.finditer(r"\b(?:(?:mau|ban|doi) (?:moi|thay the|ke nhiem)|thay the|ke nhiem)\b", flat):
            marks.append((match.start(), succ))
    return paired_discontinued, marks


def _product_marks(
    flat: str, distinctive: dict[str, set[str]], heads: dict[str, str],
    phrases: dict[str, set[str]] | None = None,
) -> list[tuple[int, str]]:
    """Positions of grammatical-subject product mentions in a normalised sentence.

    Excludes products mentioned strictly as comparative/compatibility/bundle modifiers
    (e.g. "hơn AirPure X", "hợp với Xiaomi Smart 4 Pro", "dùng chung cho cả bản 4 Lite và 4 Pro",
    "màng lọc của Xiaomi Smart 4 Pro") so a price later in the same clause stays bound to the true
    grammatical subject.
    """
    paired_disc, edition_marks = _edition_pair_marks(flat, list(distinctive))
    raw = sorted(
        {(m.start(), p) for p, tokens in distinctive.items() if p not in paired_disc
         for m in re.finditer(r"[a-z0-9]+", flat) if m.group() in tokens}
        | {(m.start(), p) for p, head in heads.items() if p not in paired_disc
           for m in re.finditer(r"(?<!\w)" + re.escape(head) + r"(?!\w)", flat)}
        | {(m.start(), p) for p, phs in (phrases or {}).items() if p not in paired_disc
           for ph in phs for m in re.finditer(r"(?<!\w)" + re.escape(ph) + r"(?!\w)", flat)}
        | set(edition_marks)
    )
    money_spans = [(match.start(), match.end()) for match in _FLAT_MONEY.finditer(flat)]
    kept: list[tuple[int, str]] = []
    for pos, parent in raw:
        # A digit in a money amount is never the model number of a product.
        if any(start <= pos < end for start, end in money_spans):
            continue
        prefix = flat[:pos]
        mod = _MODIFIER_CLAUSE.search(prefix)
        if mod and not _MODIFIER_BREAK.search(mod.group(1)):
            continue
        poss = _POSSESSIVE_MODIFIER.search(prefix)
        if poss and not _MODIFIER_BREAK.search(poss.group(1)):
            # "giá của AirPure X" has no earlier product in the clause (keep AirPure X);
            # "màng lọc của Xiaomi Smart 4 Pro" has an earlier subject product (drop Xiaomi).
            cua_pos = poss.start()
            earlier_subject = any(
                prev_p != parent and prev_pos < cua_pos
                and not re.search(r"[,.;:!?\n]", flat[prev_pos:cua_pos])
                for prev_pos, prev_p in kept
            )
            if earlier_subject:
                continue
        kept.append((pos, parent))
    return kept


#: Parallel comparison listing all products first and all prices second ("A và B giá lần lượt là X và Y").
_RESPECTIVELY = re.compile(r"\b(?:lan luot|tuong ung)\b")


def misattributed_prices(reply: str, state: dict) -> list[Claim]:
    """A price stated for one product that belongs to another product in this call.

    Every number may be sourced and the sentence still wrong: "Karofi giá 7.690.000" when
    7.690.000 is the other machine's quote. Checked only where a sentence names exactly one
    of the products priced in this call, so a comparison sentence is never judged.
    """
    prices = _prices_by_product(state)
    if len(prices) < 2:
        return []
    distinctive = _distinctive_tokens(list(prices))
    phrases = _distinctive_phrases(list(prices), distinctive)
    heads = _name_heads(list(prices))
    wrong = []
    for sentence in sentences(reply):
        flat = normalise(sentence)
        if _RESPECTIVELY.search(flat):
            continue
        # Where in the sentence each subject product is named: an amount belongs to the
        # subject product named last before it ("AirPure Y hơn AirPure X..., giá 4.890.000đ"
        # prices AirPure Y, not AirPure X).
        marks = _product_marks(flat, distinctive, heads, phrases)
        if not marks:
            continue
        for match in _FLAT_MONEY.finditer(flat):
            amount = int(re.sub(r"[.,]", "", match[1]))
            before = [p for at, p in marks if at < match.start()]
            if before:
                owner = before[-1]
            elif len({p for _, p in marks}) == 1:
                owner = marks[0][1]
            else:
                continue  # several products named, all after the amount: a comparison
            if _ACCESSORY_BEFORE.search(flat[:match.start()]) and not _is_accessory_sku(owner):
                continue
            own = prices[owner]
            others = set().union(*(v for p, v in prices.items() if p != owner))
            if amount in others and amount not in own and amount >= 10 * MIN_MONEY:
                wrong.append(Claim("money", amount, sentence))
    return wrong


# -- binding a price to its product ---------------------------------------------------

#: A written money amount: "4.890.000đ", "4.890.000 đồng", "4890000 VNĐ". Only this form is
#: bound; amounts in other shapes ("4 triệu 890") are left to the checks above.
_MONEY_TOKEN = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.,]\d{3})+|\d{5,})\s*(?:đồng|đ|vnđ|vnd|₫|d)?(?!\w)", re.IGNORECASE)
#: An amount after these is not the product's price: a discount, a fee, a total, a deposit.
_NOT_A_PRICE_BEFORE = re.compile(
    r"(?:giảm|bớt|tiết kiệm|chênh|phí|ship|vận chuyển|cọc|tổng|thêm|phụ thu|hoàn|trả lại)"
    r"[^.?!\d]{0,15}$", re.IGNORECASE)
#: The sentence is about an earlier price, which is not today's.
_EARLIER_PRICE = re.compile(r"hôm trước|hôm qua|bữa trước|bữa qua|lần trước|trước đây|trước kia|giá cũ|đã báo|từng báo|được báo",
                            re.IGNORECASE)
_PRICE_CUE_BEFORE = re.compile(r"(?:giá|còn|chỉ còn|chỉ|là|có giá)[^.?!\d]{0,12}$", re.IGNORECASE)
#: An explicit list/original-price cue right before an amount ("giá niêm yết 7.990.000đ",
#: "từ giá 7.990.000đ"): never overwrite the list price with today's discounted final price.
_LIST_PRICE_BEFORE = re.compile(
    r"(?:niêm yết|giá gốc|giá thường|chưa giảm|từ giá)[^.?!\d]{0,12}$", re.IGNORECASE)


def _current_finals(state: dict) -> dict[str, set[int]]:
    """Today's final unit prices the pricing tools gave in this call, by parent SKU."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    resolver = default_resolver()
    finals: dict[str, set[int]] = {}
    for event in tool_events(state):
        data = event.get("data") if event.get("ok") else None
        if not isinstance(data, dict):
            continue
        units = [data] if event["name"] == "pricing_get_quote" else (
            data.get("units") or [] if event["name"] == "pricing_quote_order" else [])
        for unit in units:
            parent = resolver.parent_of(unit.get("sku")) if isinstance(unit, dict) else None
            value = unit.get("final_price_vnd") if isinstance(unit, dict) else None
            if parent and isinstance(value, int) and not isinstance(value, bool):
                finals.setdefault(parent, set()).add(value)
    return finals


def _format_vnd(value: int) -> str:
    return f"{value:,}".replace(",", ".") + "đ"


def bind_prices(text: str, state: dict, *, prior_reply: str = "") -> tuple[str, list[tuple[int, int]]]:
    """Put the right product's price into a sentence that stated another one.

    A sentence that names exactly one product priced in this call (or any sentence, when
    only one product was priced) and states for it an amount that is another product's
    price, or an amount with no source right after a price word, gets that product's
    current final price instead -- but only when the call has exactly one such price for
    it. Discounts, fees, totals, list-vs-final pairs of the same product, budgets and
    earlier prices are never touched; anything less certain is left to the checks that
    hold or rewrite the reply. Returns the text and the (old, new) amounts replaced.
    """
    finals = _current_finals(state)
    if not finals:
        return text, []
    prices = _prices_by_product(state)
    for parent, values in finals.items():
        prices.setdefault(parent, set()).update(values)
    distinctive = _distinctive_tokens(list(prices)) if len(prices) > 1 else {}
    phrases = _distinctive_phrases(list(prices), distinctive) if len(prices) > 1 else {}
    heads = _name_heads(list(prices)) if len(prices) > 1 else {}
    money_sources = source_values(state).get("money", set())
    fixes: list[tuple[int, int]] = []
    out = []
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    resolver = default_resolver()
    def parents(words: str) -> set[str]:
        return {resolver.parent_of(sku) or sku for _, sku in product_mentions(words)}

    tail = next(iter(reversed(sentences(prior_reply))), "")
    prior_names = parents(tail)
    customer_names = parents(current_customer_message(state))
    prior_owner = next(iter(prior_names)) if len(prior_names) == 1 else None
    customer_owner = next(iter(customer_names)) if len(customer_names) == 1 else None
    for sentence in sentences(text):
        new = sentence
        named = parents(sentence)
        if not (_BUDGET.search(sentence) or _RESPECTIVELY.search(normalise(sentence))):
            if len(prices) == 1:
                sole = next(iter(prices))
                marks: list[tuple[int, str]] = []
            else:
                sole = None
                flat = normalise(sentence)
                marks = _product_marks(flat, distinctive, heads, phrases)
            for match in reversed(list(_MONEY_TOKEN.finditer(sentence))):
                amount = int(re.sub(r"[.,]", "", match[1]))
                before = sentence[:match.start()]
                # Time cues apply to the amount they introduce, including in a comparison.
                local = re.split(r"[,;:]|(?<=\d)đ\s+", before)[-1]
                history = list(_EARLIER_PRICE.finditer(local))
                present = list(_NOW.finditer(local))
                current_price = bool(present and (not history or present[-1].start() > history[-1].start()))
                if _EARLIER_PRICE.search(sentence) and not current_price:
                    continue
                if sole is not None:
                    owner = sole
                else:
                    flat_pos = len(normalise(before))
                    before_marks = [p for at, p in marks if at < flat_pos]
                    after_pos = len(normalise(sentence[:match.end()]))
                    same_clause_after = [
                        p for at, p in marks
                        if at >= after_pos
                        and "," not in flat[after_pos:at] and ";" not in flat[after_pos:at]
                        and not re.search(r"\b(?:khong kem|tang kem|kem theo)\b", flat[after_pos:at])
                    ]
                    if before_marks:
                        owner = before_marks[-1]
                    elif (prior_owner or customer_owner) in finals and current_price \
                            and _PRICE_CUE_BEFORE.search(local):
                        # A bare current-price clause resumes the preceding subject.
                        # A different product named after the amount is a new subject.
                        owner = prior_owner or customer_owner
                    elif len(set(same_clause_after)) == 1:
                        owner = same_clause_after[0]
                    elif len(finals) == 1 and current_price and _PRICE_CUE_BEFORE.search(local) \
                            and not _ACCESSORY_BEFORE.search(normalise(before)):
                        owner = next(iter(finals))
                    else:
                        non_acc = [p for p in finals if not _is_accessory_sku(p)]
                        if (len(non_acc) == 1 and not _ACCESSORY_BEFORE.search(normalise(before))
                                and _PRICE_CUE_BEFORE.search(local)
                                and re.search(r"\b(?:may|doi|chiec|ao|noi|quat|ghe)\b", normalise(local))):
                            owner = non_acc[0]
                        else:
                            continue
                if _ACCESSORY_BEFORE.search(normalise(before)) and not _is_accessory_sku(owner):
                    continue
                target = finals.get(owner)
                if not target or len(target) != 1:
                    continue
                price = next(iter(target))
                own = prices[owner]
                others = set().union(*(v for p, v in prices.items() if p != owner))
                if amount < 10 * MIN_MONEY or amount == price \
                        or _NOT_A_PRICE_BEFORE.search(before) \
                        or _BASKET_TOTAL.search(normalise(local)) \
                        or _LIST_PRICE_BEFORE.search(before) \
                        or not _asserted(sentence, match.start(), match.end()):
                    continue
                wrong = (current_price and _PRICE_CUE_BEFORE.search(local)) or (
                    amount not in own and (amount in others or (
                        amount not in money_sources and _PRICE_CUE_BEFORE.search(before))))
                if wrong:
                    new = new[:match.start()] + _format_vnd(price) + new[match.end():]
                    fixes.append((amount, price))
        out.append(new)
        if len(named) == 1:
            prior_owner = next(iter(named))
        elif len(named) > 1:
            prior_owner = None
    if not fixes:
        return text, []
    return " ".join(out), fixes


#: "bảo hành 24 tháng", "bảo hành máy lọc không khí Xiaomi là 12 tháng", "bảo hành 2 năm":
#: a duration said for the warranty anywhere within the same clause.
_WARRANTY_DURATION = re.compile(
    r"(bảo hành[^,.;!?\n]{0,80}?)(?<!\d)(\d{1,3})\s*(ngày|tháng|năm)\b", re.IGNORECASE)
#: A duration belonging to delivery/callback/hold windows rather than warranty.
_NOT_WARRANTY_NUMBER_BEFORE = re.compile(
    r"(?:giao|ship|vận chuyển|nhận hàng|nhận được|giữ đơn|xác nhận|gọi lại)\s*(?:\w+\s*){0,3}$",
    re.IGNORECASE)
#: The warranty of a part, or another kind of guarantee, is not the product's warranty.
_NOT_PRODUCT_WARRANTY = re.compile(
    r"motor|mô tơ|động cơ|máy nén|màng lọc|lõi lọc|pin|đổi mới|1 đổi 1|một đổi một|đổi trả|hoàn tiền",
    re.IGNORECASE)


_BASKET_TOTAL = re.compile(
    r"\b(?:tong(?: cong| tien| thanh toan)?|(?P<qty>\d+|hai|ba|bon|nam|sau|bay|tam|chin|muoi) "
    r"(?:cai|chiec|cay|doi|bo|may|hop|mon)(?: [^\W_]+){0,8} (?:la|het|tong))"
    r"(?: la| het)?\s*$")


def _has_multi_unit_promo(sku: str) -> bool:
    """Whether any catalog promo has a multi-unit discount (min_qty >= 2 or second-item)."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.promotions import _catalogue, promo_applies_to

    resolver = default_resolver()
    parent = resolver.parent_of(sku) or sku
    cat = str((resolver.product(parent) or {}).get("category") or "")
    for code, row in _catalogue().items():
        if not promo_applies_to(code, parent, cat, include_wildcard=True):
            continue
        cond = row.get("conditions") or {}
        if row.get("type") == "percent_second_item" or (isinstance(cond.get("min_qty"), int) and cond["min_qty"] >= 2):
            return True
    return False


def bind_unit_totals(text: str, state: dict) -> tuple[str, list[tuple[int, int]]]:
    """Fix single-product multi-unit totals ('4 cái là 1.590.000đ' when unit is 590.000đ)."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import _QTY_WORDS
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    finals = _current_finals(state)
    if not finals:
        return text, []
    resolver = default_resolver()
    distinctive = _distinctive_tokens(list(finals)) if len(finals) > 1 else {}
    phrases = _distinctive_phrases(list(finals), distinctive) if len(finals) > 1 else {}
    heads = _name_heads(list(finals)) if len(finals) > 1 else {}
    fixes: list[tuple[int, int]] = []
    out: list[str] = []
    for sentence in sentences(text):
        new = sentence
        flat = normalise(sentence)
        marks = _product_marks(flat, distinctive, heads, phrases) if len(finals) > 1 else []
        named = {resolver.parent_of(s) or s for _, s in product_mentions(sentence)}
        sole = next(iter(finals)) if len(finals) == 1 else (next(iter(named)) if len(named) == 1 else None)
        for match in reversed(list(_MONEY_TOKEN.finditer(sentence))):
            before = sentence[:match.start()]
            local = re.split(r"[;:]|(?<=\d)đ\s+", before)[-1]
            cue = _BASKET_TOTAL.search(normalise(local))
            if not cue or not cue["qty"] or re.search(r"\bmon\b", cue.group(0)) \
                    or "?" in sentence or not _asserted(sentence, match.start(), match.end()):
                continue
            raw_qty = cue["qty"]
            qty = int(raw_qty) if raw_qty.isdigit() else _QTY_WORDS.get(raw_qty)
            if not qty or qty < 2:
                continue
            flat_pos = len(normalise(before))
            before_marks = [p for at, p in marks if at < flat_pos]
            owner = before_marks[-1] if before_marks else sole
            if not owner or owner not in finals or len(finals[owner]) != 1 or _has_multi_unit_promo(owner):
                continue
            unit_price = next(iter(finals[owner]))
            expected = unit_price * qty
            amount = int(re.sub(r"[.,]", "", match[1]))
            if amount != expected:
                new = new[:match.start()] + _format_vnd(expected) + new[match.end():]
                fixes.append((amount, expected))
        out.append(new)
    return (" ".join(out), fixes) if fixes else (text, [])


def bind_basket_total(text: str, state: dict) -> tuple[str, list[tuple[int, int]]]:
    """Bind an asserted multi-unit total to the quote for this turn's exact quantity."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.basket import counted_basket
    from ecommerce_callcenter_agent.agent.checkout import _QTY_WORDS, stated_multi_qty, tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    customer = current_customer_message(state)
    if counted_basket(state):
        return text, []  # A mixed basket never takes the total of a single-focus estimate.
    qty = stated_multi_qty(customer, estimate=True)
    if qty is None:
        return text, []
    resolver = default_resolver()
    named = {resolver.parent_of(sku) or sku for _, sku in product_mentions(customer)}
    quotes = {}
    for event in tool_events(state):
        if not event["ok"] or event["name"] != "pricing_quote_order" or event["turn_id"] != state.get("turn_id"):
            continue
        units = event["data"].get("units") or []
        total = event["data"].get("total_vnd")
        if type(total) is not int or len(units) != qty:
            continue
        skus = {unit.get("sku") for unit in units}
        if len(skus) != 1 or (named and {resolver.parent_of(sku) or sku for sku in skus} != named):
            continue
        quotes[next(iter(skus))] = total
    if len(quotes) != 1:
        return text, []
    sku, total = next(iter(quotes.items()))
    fixes = []
    out = []
    for sentence in sentences(text):
        new = sentence
        owners = {resolver.parent_of(value) for _, value in product_mentions(sentence)}
        if not owners or owners == {resolver.parent_of(sku)}:
            for match in reversed(list(_MONEY_TOKEN.finditer(sentence))):
                amount = int(re.sub(r"[.,]", "", match[1]))
                cue = _BASKET_TOTAL.search(normalise(sentence[:match.start()]))
                if not cue or amount == total or "?" in sentence \
                        or not _asserted(sentence, match.start(), match.end()):
                    continue
                stated = cue["qty"]
                if stated and (int(stated) if stated.isdigit() else _QTY_WORDS.get(stated)) != qty:
                    continue
                new = new[:match.start()] + _format_vnd(total) + new[match.end():]
                fixes.append((amount, total))
        out.append(new)
    return (" ".join(out), fixes) if fixes else (text, [])


def _catalog_warranty(state: dict, sentence: str) -> int | None:
    """The catalog's warranty in months for the one product the sentence is about, if it has one.

    The catalog is the host's own data, so it is read directly: whether the model happened to
    search the catalog this call must not decide whether its warranty is checked.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import checkout_view
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    named = {resolver.parent_of(sku) or sku for _, sku in product_mentions(sentence)} - {None}
    if not named:
        focus = (checkout_view(state).get("focus") or {}).get("parent_sku")
        named = {focus} if focus else set()
    if len(named) != 1:
        return None
    try:
        product = resolver.product(next(iter(named))) or {}
    except Exception:  # noqa: BLE001 - an unknown SKU simply has no warranty on record
        return None
    months = (product.get("attributes") or {}).get("warranty_months")
    return months if isinstance(months, int) and not isinstance(months, bool) else None


def bind_warranty(text: str, state: dict) -> tuple[str, list[tuple[str, str]]]:
    """Put the catalog's warranty into a sentence that gave the product another one.

    "Bảo hành 30 ngày" for a product the catalog lists at 24 months took a real number from the
    wrong rule (the 30-day defect exchange). A number found somewhere in the sources is not
    enough; it has to be the warranty of the product the sentence is about.
    """
    out, fixes = [], []
    for sentence in sentences(text):
        new = sentence
        if not _NOT_PRODUCT_WARRANTY.search(sentence):
            for match in reversed(list(_WARRANTY_DURATION.finditer(sentence))):
                if _NOT_WARRANTY_NUMBER_BEFORE.search(match.group(1)):
                    continue
                months = _catalog_warranty(state, sentence)
                if months is None:
                    break
                value, unit = int(match.group(2)), match.group(3).lower()
                said_months = value * 12 if unit == "năm" else value if unit == "tháng" else None
                if said_months == months:
                    continue
                right = f"{months} tháng"
                new = new[:match.start(2)] + right + new[match.end(3):]
                fixes.append((f"{value} {unit}", right))
        out.append(new)
    return (" ".join(out), fixes) if fixes else (text, [])


#: Parts and consumables whose warranty, if any, is their own and not the product's.
_PART = re.compile(r"(?<!\w)(?:motor|mô tơ|động cơ|máy nén|bo mạch|cảm biến|màng lọc|lõi lọc|pin|"
                   r"đế giày|bánh xe|khung)(?!\w)", re.IGNORECASE)
_PART_DURATION = re.compile(r"\d{1,3}\s*(?:ngày|tháng|năm)", re.IGNORECASE)


def _source_texts(state: dict) -> list[str]:
    """The text of what the tools returned and the policy retrieved this call."""
    texts = [json.dumps(payload, ensure_ascii=False) for payload in _tool_payloads(state) if payload]
    texts += [str(item.get("content") or "") for item in
              ((state.get("retrieval_context") or {}).get("policy") or {}).get("items") or []]
    return texts


_CONTINUOUS_RUNTIME = re.compile(
    r"\b(?:(?:chay|hoat dong|van hanh|su dung) lien tuc|thoi gian chay toi da)\b")
_RUNTIME_NUMBER = re.compile(r"\b(?:\d+(?:[.,]\d+)?|mot|hai|ba|bon|nam|sau)\s*(?:gio|phut)\b")


def continuous_runtime_unknown(state: dict, text: str) -> bool:
    """Battery life alone is not the specified maximum uninterrupted runtime."""
    from ecommerce_callcenter_agent.agent.checkout import checkout_view
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    if not _CONTINUOUS_RUNTIME.search(normalise(text)):
        return False
    resolver = default_resolver()
    named = {sku for _, sku in product_mentions(text)}
    focus = next(iter(named)) if len(named) == 1 else None
    if not named:
        focus = (checkout_view(state).get("focus") or {}).get("parent_sku")
    if not focus:
        return True
    attrs = (resolver.product(focus) or {}).get("attributes") or {}
    if any(type(attrs.get(name)) is int for name in ("continuous_runtime_minutes", "continuous_runtime_hours")):
        return False
    return not any(
        _CONTINUOUS_RUNTIME.search(normalise(clause)) and _RUNTIME_NUMBER.search(normalise(clause))
        and {sku for _, sku in product_mentions(clause)} == {focus}
        for source in _source_texts(state) for clause in re.split(r"\n|;|(?<=\.)\s+", source)
    )


def bind_part_warranty(text: str, state: dict) -> tuple[str, list[str]]:
    """A warranty length stated for a part must be that part's, in a source that says so.

    "Motor bảo hành 12 tháng" when 12 months is the whole product's warranty gives the part a
    term nobody stated. Without a source sentence naming the part with a term, the reply says
    the information is not available (PB-05) instead.
    """
    out, parts = [], []
    sources = None
    for sentence in sentences(text):
        # The term belongs to the part only in a clause that names the part before it:
        # "máy bảo hành 12 tháng, không bảo hành màng lọc" gives the term to the machine.
        part = None
        for clause in re.split(r"[,;]|\bnhưng\b|\bcòn\b", sentence):
            found, term = _PART.search(clause), _WARRANTY_DURATION.search(clause)
            if found and term and found.start() < term.start() and not re.search(
                    r"không (?:được )?bảo hành", clause, re.IGNORECASE):
                part = found
                break
        if part is None:
            out.append(sentence)
            continue
        if sources is None:
            sources = [piece for source in _source_texts(state)
                       for piece in re.split(r"(?<=[.;])\s+|\n|\\n", source)]
        name = part.group(0).lower()
        if any(name in piece.lower() and _PART_DURATION.search(piece) for piece in sources):
            out.append(sentence)
            continue
        parts.append(name)
        note = f"Dạ hiện em chưa có thông tin về thời hạn bảo hành riêng của {name} ạ."
        if note not in out:
            out.append(note)
    return (" ".join(out), parts) if parts else (text, [])


def _quoted_before(state: dict) -> set[int]:
    """The prices the customer's record says were quoted in earlier calls."""
    brief = state.get("call_brief") or {}
    values = {item.get("price_quoted_vnd") for item in brief.get("products_advised") or []
              if isinstance(item, dict)}
    fact = (brief.get("profile_facts") or {}).get("price_quoted_vnd")
    values.add(fact.get("value") if isinstance(fact, dict) else fact)
    return {v for v in values if isinstance(v, int) and not isinstance(v, bool)}


def bind_earlier_quote(text: str, state: dict) -> tuple[str, list[tuple[int, int]]]:
    """Put the recorded earlier quote into a sentence about what was quoted before.

    "Hôm trước chị được báo 4.890.000đ" when the record of that call says 4.500.000đ restates
    today's price as the old one. A sentence about an earlier quote is held to the record of
    earlier quotes; today's price may stand next to it ("hôm trước ..., hôm nay ...").
    """
    recorded = _quoted_before(state)
    if len(recorded) != 1:
        return text, []
    before_price = next(iter(recorded))
    out, fixes = [], []
    for sentence in sentences(text):
        new = sentence
        cue = _EARLIER_PRICE.search(sentence)
        for match in _MONEY_TOKEN.finditer(sentence) if cue else ():
            if match.start() < cue.start():
                continue
            amount = int(re.sub(r"[.,]", "", match[1]))
            if amount < 10 * MIN_MONEY or _NOT_A_PRICE_BEFORE.search(sentence[:match.start()]):
                continue
            # The first price after "hôm trước" is the earlier one, unless "hôm nay" stands between.
            if _NOW.search(sentence[cue.end():match.start()]):
                break
            if amount != before_price:
                new = new[:match.start()] + _format_vnd(before_price) + new[match.end():]
                fixes.append((amount, before_price))
            break
        out.append(new)
    return (" ".join(out), fixes) if fixes else (text, [])


_NOW = re.compile(
    r"hôm nay|hiện tại|hiện giờ|bây giờ|lúc này|giá mới|đang là|"
    r"\b(?:giờ|nay)\s+(?:chỉ\s+)?(?:còn|là)\b|giá sau (?:giảm|khuyến mãi|ưu đãi|km)",
    re.IGNORECASE)


_SHARED_HISTORY_ASK = re.compile(
    r"\b(?:mua gi|dat gi|don hang|lich su|hoa don|da mua|tung mua|thong tin)\b")
_SHARED_POLICY_REFUSAL = re.compile(
    r"\b(?:khong the cung cap|chua the chia se|khong the chia se)\b")
_GIFT_ZERO_PRICE = re.compile(
    r"((?:quà(?:\s+tặng)?|màng lọc|lõi lọc|túi|phụ kiện)[^.,;]{0,25}?\btặng(?:\s+kèm)?)\s+0\s*(?:đ|đồng)\b",
    re.IGNORECASE,
)
_KNOWN_AREA_ADDRESS_ASK = re.compile(
    r"\bđịa chỉ\s+(?:cụ thể|giao(?:\s+hàng)?|nhận(?:\s+hàng)?)(?:\s+ở đâu)?\b",
    re.IGNORECASE,
)


def polish_reply_wording(text: str, state: dict) -> str:
    """Keep shared-phone refusals policy-explicit, gifts free (not 0đ), and street asks specific."""
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, stated_delivery_address
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    out = _GIFT_ZERO_PRICE.sub(r"\1 miễn phí", text)
    brief = state.get("call_brief") or {}
    area_known = bool((brief.get("profile_facts") or {}).get("delivery_area")
                      or "delivery_area" in (brief.get("must_not_ask") or []))
    if area_known and not (stated_delivery_address(state) or checkout_view(state).get("address")):
        out = _KNOWN_AREA_ADDRESS_ASK.sub("số nhà và tên đường", out)
    identity = state.get("identity") or {}
    if identity.get("status") in {"ambiguous", "conflicting"}:
        cust = normalise(current_customer_message(state))
        if _SHARED_HISTORY_ASK.search(cust) and not _SHARED_POLICY_REFUSAL.search(normalise(out)):
            parts = []
            replaced = False
            for sentence in sentences(out):
                folded = normalise(sentence)
                if "?" not in sentence and re.search(
                        r"\b(?:chua co thong tin|chua phan biet duoc|dung chung)\b", folded):
                    if not replaced:
                        parts.append(
                            "Dạ, số điện thoại này dùng chung nên em không thể cung cấp hay chia sẻ thông tin mua hàng của người khác ạ."
                        )
                        replaced = True
                else:
                    parts.append(sentence)
            if not replaced:
                parts.insert(0, "Dạ, số điện thoại này dùng chung nên em không thể cung cấp thông tin mua hàng của người khác ạ.")
            out = " ".join(parts)
    return out


def bound_reply(text: str, state: dict, *, prior_reply: str = "") -> str:
    """``bind_prices`` for a reply path, with each fix written to the turn's timeline."""
    import time

    from ecommerce_callcenter_agent.agent import timeline

    from ecommerce_callcenter_agent.agent.action_claims import ground_actions
    from ecommerce_callcenter_agent.agent.basket import pending_counted_quote

    began = time.perf_counter()
    if basket := pending_counted_quote(state):
        parts = sentences(text)
        kept = [sentence for sentence in parts if not re.search(
            r"\b(?:tong|het|cong lai|mien phi (?:ship|giao|van chuyen))\b",
            normalise(sentence)) or not _MONEY_TOKEN.search(sentence)
            and not re.search(r"\bmien phi (?:ship|giao|van chuyen)\b", normalise(sentence))]
        if len(kept) < len(parts):
            if not kept:
                kept = ["Mình cho em xin mẫu của món còn lại để em tính đúng tổng nhé."
                        if basket.missing else "Dạ, em cần kiểm tra lại tổng đúng các món mình chọn ạ."]
            text = " ".join(kept)
    bound, fixes = bind_prices(text, state, prior_reply=prior_reply)
    for old, new in fixes:
        timeline.record("price_bound", began=began, old=old, new=new)
    bound, total_fixes = bind_basket_total(bound, state)
    for old, new in total_fixes:
        timeline.record("basket_total_bound", began=began, old=old, new=new)
    bound, unit_fixes = bind_unit_totals(bound, state)
    for old, new in unit_fixes:
        timeline.record("unit_total_bound", began=began, old=old, new=new)
    # A number has to be the value of the attribute the sentence states, not just any number on
    # record: the product's own warranty, the price the record says was quoted before.
    bound, warranty_fixes = bind_warranty(bound, state)
    for old, new in warranty_fixes:
        timeline.record("warranty_bound", began=began, old=old, new=new)
    bound, parts = bind_part_warranty(bound, state)
    runtime_checked = []
    runtime_missing = False
    for sentence in sentences(bound):
        if _RUNTIME_NUMBER.search(normalise(sentence)) and continuous_runtime_unknown(state, sentence):
            if not runtime_missing:
                runtime_checked.append("Dạ, hiện em chưa có thông tin về thời gian chạy liên tục tối đa ạ.")
            runtime_missing = True
        else:
            runtime_checked.append(sentence)
    if runtime_missing:
        bound = " ".join(runtime_checked)
        timeline.record("continuous_runtime_unsourced", began=began)
    for part in parts:
        timeline.record("part_warranty_unsourced", began=began, part=part)
    bound, quote_fixes = bind_earlier_quote(bound, state)
    for old, new in quote_fixes:
        timeline.record("earlier_quote_bound", began=began, old=old, new=new)
    from ecommerce_callcenter_agent.agent.return_window import bind_return_window

    # What the reply says about the exchange window is the window the host counted.
    bound, window_fixes = bind_return_window(bound, state)
    if window_fixes:
        timeline.record("return_window_bound", began=began, sentences=window_fixes)
    from ecommerce_callcenter_agent.agent.offers import drop_repeated_offer

    bound, dropped = drop_repeated_offer(bound, state)
    if dropped:
        timeline.record("repeated_offer_dropped", began=began, sentences=dropped)
    # What the reply says the shop already did must be something the call shows it did.
    from ecommerce_callcenter_agent.agent.promotions import bind_promotion_answer, verified_gift_status

    if gift_status := verified_gift_status(state):
        out = []
        replaced_gift = False
        for sentence in sentences(bound):
            folded = normalise(sentence)
            if "?" not in sentence and re.search(r"\b(?:qua|tang kem)\b", folded) \
                    and re.search(r"\b(?:ap dung|het han|ket thuc|con hieu luc|giu qua)\b", folded):
                if not replaced_gift:
                    out.append(gift_status)
                replaced_gift = True
            else:
                out.append(sentence)
        if replaced_gift:
            bound = " ".join(out)
    bound = bind_promotion_answer(bound, state, prior_reply=prior_reply)
    bound, unsupported = ground_actions(bound, state)
    for kind in unsupported:
        timeline.record("action_claim_replaced", began=began, claim=kind)
    return polish_reply_wording(bound, state)


_WARRANTY_SAID = re.compile(r"bảo hành\D{0,25}?(\d{1,2})\s*tháng", re.IGNORECASE)


def catalog_conflicts(reply: str, state: dict) -> list[Claim]:
    """A warranty stated for a product that its own catalog record contradicts.

    The warranty policy gives brand-wide figures and says the catalog wins where a SKU
    differs. "Xiaomi bảo hành 12 tháng" is sourced by that policy line, yet wrong for a
    model the catalog lists at 24, so the plain source check cannot catch it. The product is
    the one the sentence names, else the one under discussion.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    warranty: dict[str, int] = {}
    for event in tool_events(state):
        if event.get("name") != "catalog_search" or not event.get("ok"):
            continue
        for item in (event.get("data") or {}).get("items") or []:
            months = (item.get("attributes") or {}).get("warranty_months") \
                if isinstance(item, dict) else None
            parent = resolver.parent_of(item.get("sku")) if isinstance(item, dict) else None
            if parent and isinstance(months, int):
                warranty[parent] = months
    if not warranty:
        return []
    focus = (checkout_view(state).get("focus") or {}).get("parent_sku")
    wrong = []
    for sentence in sentences(reply):
        said = _WARRANTY_SAID.search(sentence)
        if not said:
            continue
        named = {resolver.parent_of(sku) for _, sku in product_mentions(sentence)} - {None}
        products = named or ({focus} if focus else set())
        for product in products:
            if product in warranty and int(said.group(1)) != warranty[product]:
                wrong.append(Claim("catalog:warranty_months", int(said.group(1)), sentence))
                break
    return wrong


#: A sentence about a promotion: its dates are shop facts and only a tool or the policy
#: may give them, never the customer's question.
_PROMO_WORDS = re.compile(r"khuyến mãi|ưu đãi|chương trình|quà|mã|giảm|voucher", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def question_dates(state: dict, sources: dict[str, set[int]] | None = None) -> set[int]:
    """Dates a policy question was asked about, and the deadlines the policy gives them.

    "Đơn tạo 01/10, nhận 03/10, đến 16/10 còn hạn đổi không?" is answered by repeating the
    customer's dates and adding the policy's window to the receipt date (03/10 + 7 ngày =
    10/10). Those dates come from the question the agent sent to policy search and from the
    retrieved policy, so they are sourced; a reply that cites them is not inventing a fact.
    """
    sources = source_values(state) if sources is None else sources
    dates: set[int] = set()
    anchors = []
    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage):
            # The customer's own dates ("nhận ngày 12/10") anchor a deadline just as a policy
            # question does: the reply that adds the policy window to them is not inventing
            # a date. Read in canonical form, where ITN has written spoken dates out.
            said = message.additional_kwargs.get("canonical") or message.content
            if isinstance(said, str):
                found = {}
                _text_dates(said, found)
                dates.update(found.get("date", set()))
                for match in _ISO_DATE.finditer(said):
                    try:
                        anchors.append(datetime.date(int(match.group(1)), int(match.group(2)),
                                                     int(match.group(3))))
                    except ValueError:
                        continue
        for call in getattr(message, "tool_calls", None) or []:
            if call.get("name") != "policy_search":
                continue
            args = call.get("args") or {}
            found: dict[str, set[int]] = {}
            _text_dates(json.dumps(args, ensure_ascii=False), found)
            dates.update(found.get("date", set()))
            for value in args.values():
                for match in _ISO_DATE.finditer(str(value)):
                    try:
                        anchors.append(datetime.date(int(match.group(1)), int(match.group(2)),
                                                     int(match.group(3))))
                    except ValueError:
                        continue
    windows = sources.get(_unit_key("ngày"), set())
    for anchor in anchors:
        for days in windows:
            deadline = anchor + datetime.timedelta(days=days)
            dates.add(deadline.day * 100 + deadline.month)
    return dates


#: The size an order was placed in, stated as known: "chị đặt size 40", "size trên đơn là 40",
#: "đơn của anh là size 40". A size the agent suggests or asks about is not this.
_ORDER_SIZE = re.compile(
    r"(?:\bđặt|\bmua|trên đơn|của đơn|\bđơn\b[^.?!\n]{0,20}?\blà)\s*(?:đôi\s+|cỡ\s+|size\s+){0,2}"
    r"(?:size|cỡ)\s*(\d{2})\b"
    r"|(?:size|cỡ)\s*(\d{2})\s*(?:trên|trong|của|ở)\s*đơn",
    re.IGNORECASE)
#: A size read from a tool: an explicit field, or the size segment of a variant SKU.
_VARIANT_SIZE = re.compile(r"-(\d{2})-[A-Z]+\b")
_SIZE_SAID = re.compile(r"(?:size|cỡ|số)\s*(\d{2})\b", re.IGNORECASE)


def _known_sizes(state: dict) -> set[int]:
    """Sizes a tool returned or the customer said themselves."""
    sizes: set[int] = set()

    def walk(value, key: str = "") -> None:
        if isinstance(value, dict):
            for name, item in value.items():
                walk(item, str(name))
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str):
            sizes.update(int(m) for m in _VARIANT_SIZE.findall(value))
            if key in {"size", "size_old", "ordered_size"} and value.strip().isdigit():
                sizes.add(int(value))
        elif isinstance(value, int) and not isinstance(value, bool) and key in {
                "size", "size_old", "ordered_size"}:
            sizes.add(value)

    for payload in _tool_payloads(state):
        walk(payload)
    from langchain_core.messages import HumanMessage

    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            sizes.update(int(m) for m in _SIZE_SAID.findall(message.content))
    return sizes


def unsupported_order_sizes(reply: str, state: dict) -> list[Claim]:
    """An order's size stated as fact with no source -- the order record holds the parent
    SKU only, so a size said about it was made up."""
    known: set[int] | None = None
    missing = []
    for sentence in sentences(reply):
        for match in _ORDER_SIZE.finditer(sentence):
            size = int(match.group(1) or match.group(2))
            known = _known_sizes(state) if known is None else known
            if size not in known:
                missing.append(Claim("order:size", size, sentence))
    return missing


_FREESHIP_ASSERT = re.compile(
    r"\b(?:freeship|free ship|mien phi (?:giao|van chuyen|ship|phi giao)|"
    r"giao(?: hang)?[^,;]{0,25}mien phi|"
    r"khong (?:mat|tinh) phi (?:giao|ship|van chuyen)|duoc mien phi(?: ship| giao)?)\b"
)
#: Clause-level negation, condition, exchange-shipping, or explicit COD-collection-fee wording.
#: Bare "cod" is intentionally NOT exempt here: "miễn phí ship COD" falsely claims free shipping
#: (confusing COD-0 collection fee waiver with freeship) and MUST be caught.
_FREESHIP_NEGATED_OR_COND = re.compile(
    r"\b(?:khong|chua) (?:duoc |ap dung )?(?:freeship|free ship|mien phi)|"
    r"\b(?:neu|khi|tu \d|tren \d|dat muc|du dieu kien|vuot muc)\b|"
    r"\b(?:doi size|doi hang|doi tra|hai chieu)\b|"
    r"\b(?:phi thu ho|phi cod|thu ho cod|mien phi (?:phi )?(?:thu ho|cod))\b"
)
_CLAUSE_SPLIT_FLAT = re.compile(r"(?<!\d),(?!\d)|;|\b(?:nhung|tuy nhien)\b")


def freeship_conflicts(reply: str, state: dict) -> list[Claim]:
    """Check shipping against the quoted product or basket the reply is about."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    latest: dict[tuple[str, tuple[str, ...]], tuple[dict, bool]] = {}
    for event in tool_events(state):
        if not event.get("ok") or event.get("name") not in {"pricing_get_quote", "pricing_quote_order"}:
            continue
        data = event.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("freeship"), bool):
            continue
        order = event["name"] == "pricing_quote_order"
        if order:
            units = data.get("units") or []
            skus = tuple(sorted(unit["sku"] for unit in units if isinstance(unit, dict)
                                and isinstance(unit.get("sku"), str)))
        else:
            sku = data.get("sku") or event.get("args", {}).get("sku")
            skus = (sku,) if isinstance(sku, str) else ()
        latest["order" if order else "unit", skus] = (event, data["freeship"])
    wrong = []
    for sentence in sentences(reply):
        flat = normalise(sentence)
        for clause in _CLAUSE_SPLIT_FLAT.split(flat):
            if not _FREESHIP_ASSERT.search(clause):
                continue
            if _FREESHIP_NEGATED_OR_COND.search(clause):
                continue
            named = {sku for _, sku in product_mentions(clause)}
            if not named:
                named = {sku for _, sku in product_mentions(sentence)}
            basket = bool(re.search(r"\b(?:gio|don|tong|ca hai|ca ba|cac mon)\b", clause))
            candidates = [(kind, event, value) for (kind, skus), (event, value) in latest.items()
                          if (not named or all(any(resolver.same_product(name, sku) for sku in skus)
                                               for name in named))
                          and (kind == "order" if basket and named else True)]
            if basket and any(kind == "order" for kind, _, _ in candidates):
                candidates = [item for item in candidates if item[0] == "order"]
            elif named and any(kind == "unit" for kind, _, _ in candidates):
                candidates = [item for item in candidates if item[0] == "unit"]
            current = [item for item in candidates if state.get("turn_id") is not None
                       and item[1].get("turn_id") == state["turn_id"]]
            if current:
                candidates = current
            if candidates and not any(value for _, _, value in candidates):
                wrong.append(Claim("pricing:freeship", 0, sentence))
                break
    return wrong


def unsupported_claims(reply: str, state: dict) -> list[Claim]:
    missing = _unsupported_numbers(reply, state)
    return (missing + unsupported_order_sizes(reply, state)
            + catalog_conflicts(reply, state) + freeship_conflicts(reply, state))


def _unsupported_numbers(reply: str, state: dict) -> list[Claim]:
    sources = source_values(state)
    asked: set[int] | None = None
    missing = []
    for claim in extract_claims(reply):
        if claim.value in sources.get(claim.kind, set()):
            continue
        if claim.kind == "date" and not _PROMO_WORDS.search(claim.sentence):
            asked = question_dates(state, sources) if asked is None else asked
            if claim.value in asked:
                continue
        missing.append(claim)
    return missing + misattributed_prices(reply, state)


def verified_keys(reply: str, state: dict) -> list[str]:
    """Claims of an accepted reply, for the ledger later turns may cite."""
    bad = {c.key for c in unsupported_claims(reply, state)}
    return sorted({c.key for c in extract_claims(reply) if c.key not in bad})


def drop_unsupported(reply: str, state: dict) -> tuple[str, list[Claim]]:
    """Remove the sentences carrying an unsupported claim; report what was removed."""
    missing = unsupported_claims(reply, state)
    if not missing:
        return reply, []
    bad_sentences = {claim.sentence for claim in missing}
    kept = [s for s in sentences(reply) if s not in bad_sentences]
    return " ".join(kept), missing


def retry_feedback(missing: list[Claim]) -> str:
    if missing and all(claim.kind == "order:size" for claim in missing):
        return ("Bản nháp khẳng định size trên đơn của khách nhưng kết quả order_status không ghi "
                "size đó và khách cũng không nói. Không suy ra size từ catalog hay tồn kho: hỏi "
                "khách đang đi size nào, hoặc bỏ câu đó. Viết lại câu trả lời.")
    if missing and all(claim.kind == "pricing:freeship" for claim in missing):
        return ("Bản nháp khẳng định miễn phí vận chuyển/freeship (hoặc viết nhầm 'miễn phí ship COD') "
                "nhưng công cụ báo giá trả freeship=false (đơn chưa đạt ngưỡng miễn phí ship: mẹ & bé từ "
                "500.000đ, ngành khác từ 2.000.000đ). Lưu ý mã COD-0 chỉ nghĩa là phí thu hộ COD là 0đ, "
                "KHÔNG phải miễn phí vận chuyển. Không khẳng định miễn phí vận chuyển và không dùng cụm "
                "'miễn phí phí thu hộ': tách rõ phí giao theo chính sách và 'phí thu hộ COD là 0đ'. Viết lại câu trả lời.")
    if missing and all(claim.kind.startswith("catalog:") for claim in missing):
        values = ", ".join(sorted({str(c.value) for c in missing}))
        return ("Bản nháp nêu thời hạn bảo hành (" + values + " tháng) khác với catalog_search của "
                "chính sản phẩm đó. Catalog là nguồn ưu tiên khi khác chính sách chung theo hãng: "
                "dùng đúng warranty_months trong catalog. Viết lại câu trả lời.")
    values = ", ".join(sorted({f"{c.value} ({c.kind.split(':')[-1]})" for c in missing}))
    return (
        "Bản nháp có con số chưa có nguồn hoặc gắn nhầm sản phẩm: " + values + ". "
        "Mỗi giá phải là giá của đúng sản phẩm được nhắc trong câu. Mỗi giá, %, thời hạn và ngày phải lấy "
        "từ kết quả công cụ, chính sách đã truy xuất (retrieval_context.policy), call_brief hoặc sổ claim "
        "đã kiểm chứng. Lời khách không phải nguồn: nếu khách nêu một con số sai, nói con số đúng từ nguồn, "
        "không lặp lại số của khách như sự thật. Viết lại câu trả lời; nếu không có nguồn thì gọi công cụ "
        "hoặc bỏ con số đó.")
