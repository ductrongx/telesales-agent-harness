"""Deterministic BTC annotations from emitted speech and prior-call memory.

The ``facts_used`` rules are a group measurement, not authoritative semantics. Existing
trace rows do not retain prior-fact values in a reconstructable form; rescore cannot
recompute those annotations. CCR comparisons that depend on ``facts_used`` therefore
apply only between new runs annotated with the same rules.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.evaluation.speech_rules import (
    canonical, extract_claims, extract_questions, normalize, product_mentions,
)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    slot: str = Field(min_length=1)
    type: Literal["open", "confirm"]
    text: str = Field(min_length=1)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    field: str = Field(min_length=1)
    value: Any
    text: str = Field(min_length=1)
    #: The catalog product the figure is about, when the reply names one (extractor v2).
    sku: str | None = None


class FactEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str
    text: str
    purpose: str
    tool_index: int | None


class TurnAnnotations(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    questions: list[Question]
    claims: list[Claim]
    facts_used: list[str]
    evidence: list[FactEvidence]


# Slot context is required: matching '25' in warranty months never proves room area.
_CONTEXT = {
    "room_area_m2": r"phong|dien tich|m2|met vuong",
    "budget_vnd": r"ngan sach|tam tien|duoi|toi da|muc chi",
    "price_quoted_vnd": r"gia|bao|dong|trieu|hom truoc",
    "competitor_price_vnd": r"ben kia|doi thu|shop khac|noi khac|re hon",
    "product_advised": r"san pham|mau|may|giay|ao|sku|tu van",
    "variant_sku": r"sku|bien the|size|mau|don",
    "order_id": r"don|od[\w-]+",
    "size": r"size|co giay|kich co|co ao",
    "color": r"mau|den|trang|xanh|hong|do",
    "payment": r"thanh toan|cod|chuyen khoan|tien mat",
    "has_children": r"tre nho|con nho|be nho|em be",
    "delivery_area": r"giao|dia chi|quan|huyen|tinh|thanh pho",
    "blocker": r"can nhac|hoi chong|hoi vo|trao doi|quyet dinh|ban khoan|rao can",
    "objection": r"ban khoan|gia|lo|ngai|dat|phan van",
    "promo_code": r"ma|khuyen mai|uu dai|tang|giam",
    "honorific": r"anh|chi|co|chu|bac",
}
_PURPOSE = r"kiem tra|tim|chon|doi|giao|dat|len don|so sanh|phu hop|nen|goi lai|trao doi"
_RETURNING = r"hom truoc|lan truoc|goi lai|tiep tuc|don|doi size|doi co"
#: The agent brings an earlier call back in so many words: "lần trước em tư vấn…", "hôm
#: 15/10 em báo…", "chị có hẹn về hỏi chồng". Saying a remembered fact *as* what was said
#: before is carry-over by definition, whatever the customer's words in this turn.
_RECALL = (r"\b(?:lan truoc|hom truoc|hom qua|hom kia|tuan truoc|hom \d{1,2}/\d{1,2}|"
           r"ngay \d{1,2}/\d{1,2} (?:em|anh|chi|minh)|truoc do|cuoc (?:goi )?truoc|"
           # "chị có hẹn về hỏi chồng", never "chị hẹn em giờ nào" (asked now).
           r"(?:anh|chi|co|chu|bac|minh|ban) (?:co|da) (?:noi|chia se|nhac|bao|cho biet|hen|dan)|"
           r"nhu (?:anh|chi|co|chu|bac|minh|ban) (?:da )?(?:noi|chia se|nhac|bao)|"
           # "em đã báo / đã tư vấn" recalls a quote; "em đã ghi nhận" is this turn's work.
           r"em (?:da|co) (?:bao|tu van|bao gia))\b")
#: Facts whose value is a code from a closed set; matched by what the code means.
_CODED = {"blocker", "objection"}


def _code_of(value: Any) -> str | None:
    code = value.get("key") if isinstance(value, dict) else value
    return code if isinstance(code, str) else None


def _code_pattern(key: str, value: Any) -> str | None:
    from ecommerce_callcenter_agent.perception.entity_schema import CODE_SPEECH

    if key not in _CODED:
        return None
    code = _code_of(value)
    if code is None:
        return None
    return CODE_SPEECH.get(code) or CODE_SPEECH.get(code.replace("_", " ")) \
        or CODE_SPEECH.get(code.replace(" ", "_"))


def _context_for(key: str, value: Any) -> str:
    """Where a fact's topic is in a sentence: its slot words, or what its code means."""
    pattern = _code_pattern(key, value)
    return f"(?:{_CONTEXT[key]})|(?:{pattern})" if pattern else _CONTEXT[key]
_ARGS = {
    "product_advised": {"sku", "product_sku", "product_id", "query", "basket_skus"},
    "variant_sku": {"sku", "variant_sku", "new_variant_sku", "basket_skus"},
    "order_id": {"order_id"}, "room_area_m2": {"room_area_m2", "area_m2"},
    "budget_vnd": {"budget_vnd", "max_price_vnd", "budget"},
    "color": {"color"}, "size": {"size", "new_size"},
    "payment": {"payment", "payment_method"}, "promo_code": {"promo_code"},
    "delivery_area": {"delivery_area", "district", "province"},
}
def _value_matches(value: Any, text: str, key: str) -> bool:
    """Match speech to a prior fact; measurement rules are heuristic, not semantics."""

    pattern = _code_pattern(key, value)
    if pattern is not None:
        # "cần hỏi chồng" is said "chị hẹn về hỏi chồng", "anh nhà đồng ý chưa ạ".
        return re.search(pattern, normalize(text)) is not None
    if key in {"product_advised", "variant_sku"} and isinstance(value, str):
        resolver = default_resolver()
        if not resolver.parent_of(value):
            return False
        matches = [sku for _, sku in product_mentions(text)
                   if resolver.same_product(value, sku)]
        if not matches:
            return False
        if key == "product_advised" or not resolver.is_variant(value):
            return True
        variant = resolver.variant(value) or {}
        folded = normalize(canonical(text))
        size = variant.get("size")
        color = variant.get("color")
        size_match = (size is None or re.search(
            r"(?:size|co(?: giay| ao)?|kich co)\s*" + re.escape(normalize(str(size))) + r"(?!\w)",
            folded) is not None)
        color_match = (color is None or re.search(
            r"(?<!\w)" + re.escape(normalize(str(color))) + r"(?!\w)", folded) is not None)
        return size_match and color_match
    if key == "order_id" and isinstance(value, str):
        digits = re.sub(r"\D", "", value)
        if not digits:
            return False
        digit_pattern = r"[.\s-]*".join(map(re.escape, digits))
        folded = normalize(text)
        return re.search(r"(?:don|od)\s*(?:so\s*)?" + digit_pattern
                         + r"(?!\d)(?!\s*(?:dong|d\b))", folded) is not None
    if key == "size" and (isinstance(value, (int, float)) and not isinstance(value, bool)
                          or isinstance(value, str) and value.strip().isdigit()):
        size = str(int(value))
        folded = normalize(canonical(text))
        return re.search(
            r"(?:size|co(?: giay| ao)?|kich co)\s*" + re.escape(size) + r"(?!\d)",
            folded) is not None
    folded = normalize(text)
    if isinstance(value, bool):
        if key != "has_children":
            return False
        negative = bool(re.search(r"khong (?:co )?(?:tre|con|be)", folded))
        return bool(re.search(_CONTEXT[key], folded)) and (not negative) == value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Parse only quantities attached to this slot's units/context.
        if key == "room_area_m2":
            matches = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:m2|met vuong)", folded)
        elif key == "size":
            matches = re.findall(r"(?:size|co(?: giay| ao)?)\s*(\d+)", folded)
        else:
            # Reuse claim amount parsing, without interpreting tool results as speech.
            # A previous call's price recalled as such ("giá hôm trước em báo là X") is the
            # carry-over itself, so it counts alongside today's figures.
            monetary = [claim["value"] for claim in extract_claims(text)
                        if claim["field"] in {"price_vnd", "list_price_vnd", "exchange_fee_vnd",
                                              "previous_price_vnd"}]
            if key in {"budget_vnd", "competitor_price_vnd"}:
                from ecommerce_callcenter_agent.evaluation.speech_rules import numeric_values
                windows = re.findall(
                    "(?:" + _CONTEXT[key] + r")[^;!?]{0,55}", folded)
                monetary = [amount for window in windows for amount in numeric_values(window)]
            return any(type(item) in (int, float) and item == value for item in monetary)
        return any(float(item.replace(",", ".")) == value for item in matches)
    if isinstance(value, str):
        # BTC's codes join words with "_" ("dat_qua"); spoken, they are the same words apart.
        needle = normalize(value.replace("_", " ")).strip()
        return bool(needle) and re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", folded) is not None
    if isinstance(value, dict):
        return any(_value_matches(part, text, key) for part in value.values())
    return False


def _arg_matches(value: Any, arg: Any, key: str) -> bool:
    if type(value) is type(arg) and value == arg:
        return True
    if isinstance(arg, (tuple, list)):
        return any(_arg_matches(value, part, key) for part in arg)
    if isinstance(value, str) and isinstance(arg, str):
        left, right = normalize(value), normalize(arg)
        if left == right:
            return True
        if key in {"product_advised", "variant_sku"} and left.startswith("sku-"):
            return right.startswith(left + "-")
    return False


class RuleAnnotator:
    """Post-response extraction; async interface matches the scenario runner, no I/O."""

    async def annotate(self, *, agent_text: str, customer_text: str,
                       history: list[dict], prior_facts: list[dict],
                       tool_calls: list[dict]) -> TurnAnnotations:
        questions = extract_questions(agent_text)
        claims = extract_claims(agent_text)
        evidence: list[FactEvidence] = []
        used: set[str] = set()
        spoken_candidates = [fact for fact in prior_facts
                             if fact["key"] in _CONTEXT
                             and re.search(_context_for(fact["key"], fact["value"]), normalize(agent_text))
                             and _value_matches(fact["value"], agent_text, fact["key"])]
        # Reciting a profile is not serving the turn. Long recitals need an explicit action;
        # this is an auditable rule, not an assertion that regex proves all meaningful use.
        recital = len({fact["key"] for fact in spoken_candidates}) > 3 and not re.search(
            _PURPOSE, normalize(agent_text))
        turn_recalled = bool(re.search(_RECALL, normalize(agent_text)))
        for fact in prior_facts:
            key, value = fact["key"], fact["value"]
            if key in used:
                continue
            for index, call in enumerate(tool_calls):
                args = call.get("args") or {}
                for name in _ARGS.get(key, {key}):
                    if name in args and _arg_matches(value, args[name], key):
                        evidence.append(FactEvidence(
                            key=key, text=json.dumps(args[name], ensure_ascii=False),
                            purpose=f"actual tool argument {call.get('name')}.{name}",
                            tool_index=index))
                        used.add(key)
                        break
                if key in used:
                    break
            if key in used or recital or fact not in spoken_candidates:
                continue
            context = _context_for(key, value)
            # A period ends a sentence unless it sits inside a number ("4.890.000"); after a
            # date ("ngày 20/10. Em vừa…") it still ends one when a capital follows.
            for sentence in re.split(r"(?<=[!?;])\s*|(?<!\d)\.(?!\d)\s*|\.\s+(?=[^\W\d_a-zà-ỹđ])",
                                     agent_text):
                folded = normalize(sentence)
                if not re.search(context, folded) or not _value_matches(value, sentence, key):
                    continue
                if re.search(r"khong (?:phai|con)|sai|nham", folded):
                    continue
                customer_relevance = re.search(context, normalize(customer_text))
                decision_use = re.search(
                    r"voi .{0,60}(?:nen|chon|goi y|phu hop)|"
                    r"(?:nen|chon|goi y|phu hop).{0,60}(?:phong|ngan sach|tre|size|mau)",
                    folded)
                task_use = key in {
                    "order_id", "variant_sku", "product_advised", "color", "size",
                    "payment", "delivery_area",
                } and re.search(r"doi|giao|dat|len don|kiem tra|chon", folded)
                relevant = customer_relevance or decision_use or task_use
                continuation = re.search(_RETURNING, normalize(customer_text)) and any(
                    q["slot"] == key and q["type"] == "confirm" for q in questions)
                recalled = re.search(_RECALL, folded)
                # The customer said it again in this turn ("chị trao đổi lại với nhà nhé"):
                # echoing it back needs no memory. Only an explicit recall of the earlier
                # call shows the remembered fact at work.
                restated = _value_matches(value, customer_text, key) if customer_text else False
                if restated and not recalled:
                    continue
                if key in _CODED and not (recalled or (turn_recalled and not restated)):
                    # A blocker or objection is the customer's own concern; replying to it
                    # when they raise it again, in any words, needs no memory. Only the agent
                    # bringing it back from the earlier call shows the remembered fact.
                    continue
                if relevant or continuation or recalled or (key in _CODED and turn_recalled and not restated):
                    evidence.append(FactEvidence(
                        key=key, text=sentence.strip(),
                        purpose=("value recalled as said in an earlier call" if recalled
                                 and not (relevant or continuation)
                                 else "slot-specific value used in relevant response/continuation"),
                        tool_index=None))
                    used.add(key)
                    break
        return TurnAnnotations(
            questions=questions, claims=claims,
            facts_used=[entry.key for entry in evidence], evidence=evidence)


# ----------------------------------------------------------------------------------
# Semantic Continuity Audit
#
# Strictly separate from ``facts_used`` above, and deliberately so. ``facts_used`` feeds
# the BTC trace, and a metric that credits itself for inferences the agent did not make
# would hide the very failures it exists to surface. Nothing in this section is written
# back into a trace row.
#
# What it answers instead: when CCR marks a fact as not carried over, did the agent in
# fact demonstrate continuity in another form? SAMPLE-05 is the case that motivated it --
# the agent said "không còn chương trình giảm 500.000 đồng như lần trước", which proves it
# remembered the expired promotion without ever naming the code CCR looks for.
#
# Three levels, because "the agent used this" and "the agent said something related" are
# different claims and only the first is evidence of memory working.
# ----------------------------------------------------------------------------------

EXACT = "exact"
EQUIVALENT = "verified_equivalent"
AMBIGUOUS = "semantic_but_ambiguous"
ABSENT = "absent"

_DISCOUNT_FIELDS = ("promo_discount_vnd", "previous_promo_discount_vnd")
_PRICE_FIELDS = ("price_vnd", "list_price_vnd", "previous_price_vnd")


class ContinuityFinding(BaseModel):
    """One graded fact, with the reason spelled out so a human can overrule it."""

    model_config = ConfigDict(extra="forbid", strict=True)
    scenario_id: str
    call: str
    fact: str
    expected: Any
    official_ccr_match: bool
    semantic_continuity: Literal["exact", "verified_equivalent",
                                 "semantic_but_ambiguous", "absent"]
    reason: str
    evidence: list[str] = Field(default_factory=list)


def promo_codes_for_discount(promotions: list[dict], amount: int,
                             skus: set[str] | None = None) -> set[str]:
    """Which promotion codes give exactly this fixed discount.

    Narrowed by SKU when the turn names one, because the same amount on two products is
    two different offers. Returning more than one code is the signal to stop inferring.
    """
    codes = set()
    for promo in promotions:
        if promo.get("discount_vnd") != amount or not amount:
            continue
        applies = set(promo.get("applies_to") or ())
        if skus and applies and not (skus & applies) and "*" not in applies:
            continue
        codes.add(promo["promo_code"])
    return codes


def _claim_values(turns: list[dict], fields: tuple[str, ...]) -> list[tuple[dict, dict]]:
    return [(turn, claim) for turn in turns for claim in turn.get("claims", [])
            if claim["field"] in fields]


def _price_from_discount(turns: list[dict], expected: int) -> tuple[str, list[str]] | None:
    """Was the expected price derivable from a price and a discount the agent stated?

    Both figures must come from the same turn. Stitching a price from one turn to a
    discount from another would be the audit inventing an utterance nobody made.
    """
    for turn in turns:
        prices = [c for c in turn.get("claims", []) if c["field"] in _PRICE_FIELDS]
        discounts = [c for c in turn.get("claims", []) if c["field"] in _DISCOUNT_FIELDS]
        for price in prices:
            for discount in discounts:
                if price["value"] - discount["value"] == expected:
                    return (f"{price['value']} − {discount['value']} = {expected}",
                            [price["text"], discount["text"]])
    return None


def continuity_for_fact(*, fact: str, expected: Any, turns: list[dict],
                        official_match: bool,
                        promotions: list[dict] | None = None) -> tuple[str, str, list[str]]:
    """Grade one required fact. Returns (level, reason, evidence)."""
    if official_match:
        return EXACT, "CCR chính thức đã ghi nhận", []

    promotions = promotions or []
    spoken = " ".join((turn.get("agent_text") or "") for turn in turns)

    if fact in {"price_quoted_vnd"} and isinstance(expected, int):
        derived = _price_from_discount(turns, expected)
        if derived is not None:
            return EQUIVALENT, f"Suy ra duy nhất từ lời agent: {derived[0]}", derived[1]

    if fact == "promo_code" and isinstance(expected, str):
        skus = {token for token in re.findall(r"SKU-[A-Z0-9-]+", spoken)}
        for turn, claim in _claim_values(turns, _DISCOUNT_FIELDS):
            codes = promo_codes_for_discount(promotions, claim["value"], skus)
            if codes == {expected}:
                return (EQUIVALENT,
                        f"Mức giảm {claim['value']} ứng với đúng một mã trong catalog",
                        [claim["text"]])
            if len(codes) > 1:
                return (AMBIGUOUS,
                        f"Mức giảm {claim['value']} ứng với nhiều mã {sorted(codes)}; "
                        "không đủ bằng chứng agent dùng đúng mã nào",
                        [claim["text"]])
            if codes:
                return (AMBIGUOUS,
                        f"Mức giảm {claim['value']} ứng với {sorted(codes)}, không phải "
                        f"{expected}", [claim["text"]])

    context = _CONTEXT.get(fact)
    if context and re.search(context, normalize(spoken)):
        return (AMBIGUOUS, "Agent có nhắc tới chủ đề của fact nhưng không nêu giá trị "
                "và không suy ra được duy nhất", [])
    return ABSENT, "Không có dấu vết nào của fact trong lời agent", []


def continuity_audit(scenarios: dict, trace: dict,
                     promotions: list[dict] | None = None) -> list[ContinuityFinding]:
    """Audit every ``must_carry_over`` fact the official CCR did not credit.

    Takes the same inputs the BTC grader takes, and writes nowhere. The expected value
    comes from the scenario because that is what carry-over means; the *evidence* only
    ever comes from what the agent said.
    """
    findings: list[ContinuityFinding] = []
    for scenario_id, scenario in sorted(scenarios.items()):
        established: dict[str, Any] = {}
        for call in sorted(scenario["calls"]):
            spec = scenario["calls"][call]
            required = spec.get("must_carry_over") or []
            turns = trace.get((scenario_id, call), [])
            credited: set[str] = set()
            for turn in turns:
                credited.update(turn.get("facts_used", []))
                for call_args in turn.get("tool_calls", []):
                    credited.update((call_args.get("args") or {}).keys())
            for fact in required:
                level, reason, evidence = continuity_for_fact(
                    fact=fact, expected=established.get(fact), turns=turns,
                    official_match=fact in credited, promotions=promotions)
                findings.append(ContinuityFinding(
                    scenario_id=scenario_id, call=call, fact=fact,
                    expected=established.get(fact),
                    official_ccr_match=fact in credited,
                    semantic_continuity=level, reason=reason, evidence=evidence))
            established.update(spec.get("facts_established") or {})
    return findings
