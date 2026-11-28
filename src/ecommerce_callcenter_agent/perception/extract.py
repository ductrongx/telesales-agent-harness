"""Structured extraction through the project's single model adapter."""
from __future__ import annotations

import json
import re
from datetime import date
from copy import deepcopy
from collections import defaultdict

from pydantic import ValidationError
from jsonschema import Draft202012Validator

from langchain_core.messages import BaseMessage

from ecommerce_callcenter_agent.agent.contracts import Entity, PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id, safe_text
from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT
from ecommerce_callcenter_agent.perception.numbers import money_values, order_quantity_supported
from ecommerce_callcenter_agent.perception.fallback import fallback_entities
from ecommerce_callcenter_agent.perception.evidence import EvidenceIndex
from ecommerce_callcenter_agent.perception.entity_schema import (
    BLOCKERS, COLORS, OBJECTIONS, PAYMENTS, catalog_candidates, coerce_entity_value,
    resolve_product_name_to_sku, return_days_reject,
)


#: Slots the agent produces, not the customer. A price the agent quoted, the promo the
#: pricing tool applied and the variant the catalog returned are tool results; extracting
#: them from the agent's own sentence would file them under ``customer_utterance`` and claim
#: the customer said what we said. They reach memory from the tool path instead.
AGENT_SOURCED = frozenset({"price_quoted_vnd", "price_vnd", "promo_code", "variant_sku"})


#: Evidence that someone else has taken over the conversation: a person passing the phone,
#: a new speaker naming themselves, or a speaker saying they are not the earlier one.
_SPEAKER_HANDOVER = re.compile(
    r"(?:cầm máy|nghe máy|đưa máy|chuyển máy cho|nói chuyện (?:với|thay)|"
    r"(?:mình|tôi|em|anh|chị|cháu|con) là (?:vợ|chồng|con|mẹ|bố|ba|má|em|anh|chị|bạn|người nhà|"
    r"người khác|hàng xóm|đồng nghiệp)|"
    r"không phải (?:là )?(?:người|anh|chị|chú|cô|bác) (?:lúc nãy|vừa nãy|ban nãy|hôm trước|trước)|"
    r"người khác (?:đang )?(?:nói|nhắn|gọi)|(?:vợ|chồng|con|mẹ|bố|ba|má|bạn) (?:mình|tôi|em|anh|chị) "
    r"(?:đây|nói|hỏi|nhắn|gọi)|nhắn hộ|gọi hộ|hỏi hộ|nói hộ)")


def _unusable(entity, sources: dict[str, list[tuple[str, str]]],
              recording_context: bool = False,
              catalog_candidates: list[dict] | None = None) -> str | None:
    """Reject unsupported values using role-aware, exact source evidence."""
    matches = [(text, role) for text, role in sources.get(entity.source_turn_id, [])
               if entity.source_text in text]
    if not entity.source_text.strip() or not matches:
        return "bằng chứng không khớp lượt nguồn"
    roles = {role.casefold().strip() for _, role in matches}
    assistant_only = bool(roles) and roles <= {"assistant", "agent", "staff", "sales", "nhân viên"}
    if entity.name in AGENT_SOURCED and not recording_context:
        return "do agent/công cụ sinh ra, không phải lời khách"
    if entity.name == "budget_vnd" and assistant_only:
        return "ngân sách chỉ có trong lời agent, không phải lời khách"
    if entity.name.endswith("_vnd") or entity.name == "qty":
        if type(entity.value) is not int or entity.value < 0:
            return "tiền và số lượng phải là số nguyên không âm"
        if entity.name.endswith("_vnd"):
            supported = money_values(entity.source_text)
            free = any(term in entity.source_text.lower()
                       for term in ("miễn phí", "không mất phí", "tặng không"))
            if entity.value not in supported and not (entity.value == 0 and free):
                return "giá trị tiền chưa được bằng chứng và đơn vị rõ ràng hỗ trợ"
        elif not order_quantity_supported(entity.value, entity.source_text, [t for t, _ in matches]):
            return "số lượng không được bằng chứng hỗ trợ"
    if entity.name in {"return_days", "warranty_months", "delivery_days"} and (
            type(entity.value) is not int or entity.value < 0):
        return "số ngày/tháng phải là integer không âm"
    if entity.name in {"return_days", "warranty_months", "delivery_days"} and (
            entity.value not in _duration_values(entity.name, entity.source_text)):
        return "số ngày/tháng không được bằng chứng và đơn vị thời gian hỗ trợ"
    if entity.name == "return_days":
        reason = return_days_reject(entity.source_text)
        if reason is not None:
            return reason
    if entity.name == "room_area_m2" and (
            type(entity.value) not in (int, float) or entity.value <= 0):
        return "diện tích phải là số dương"
    if entity.name in {"in_stock", "speaker_changed"} and type(entity.value) is not bool:
        return "cờ trạng thái phải là boolean"
    if entity.name == "speaker_changed" and entity.value is True \
            and not _SPEAKER_HANDOVER.search(entity.source_text.lower()):
        # This flag wipes identity and history. Its evidence must say that another person
        # is now speaking; "đổi giúp anh" (an exchange) or a plain request never does.
        return "speaker_changed cần bằng chứng người khác đang nói"
    if entity.name == "has_children" and type(entity.value) is not bool:
        return "has_children phải là true/false"
    pii_types = {
        "phone_ref": "PHONE", "phone": "PHONE", "phone_number": "PHONE", "sdt": "PHONE",
        "zalo_id_ref": "ZALO", "zalo_id": "ZALO", "zalo": "ZALO",
        "fb_id_ref": "FB", "fb_id": "FB", "facebook_id": "FB",
        "address_ref": "ADDR", "address": "ADDR", "shipping_address": "ADDR",
        "delivery_address": "ADDR",
        "shipping_address_ref": "ADDR", "delivery_address_ref": "ADDR",
        "name_ref": "NAME", "name": "NAME", "customer_name": "NAME",
        "customer_name_ref": "NAME", "email_ref": "EMAIL", "email": "EMAIL",
        "national_id_ref": "ID", "bank_account_ref": "BANK",
    }
    if entity.name in pii_types:
        from ecommerce_callcenter_agent.guardrails.pii import TOKEN
        expected = pii_types[entity.name]
        if (not isinstance(entity.value, str) or not TOKEN.fullmatch(entity.value)
                or not entity.value.startswith(f"[[{expected}_")):
            return "PII phải là token che đúng loại"
        if entity.value not in entity.source_text:
            return "token PII không có trong bằng chứng"
    if entity.name in {"sku", "variant_sku"}:
        if not isinstance(entity.value, str):
            return "SKU phải là chuỗi"
        candidate_skus = {candidate["sku"] for candidate in (catalog_candidates or [])}
        if not _literal_value(entity.value, entity.source_text) and \
                entity.value not in candidate_skus and \
                _resolve_catalog_sku(entity.value, entity.source_text) is None:
            return "SKU không nằm trong catalog/candidate của turn"
        if _ambiguous_brand_only(entity.value, entity.source_text):
            return "thiếu model để phân biệt các variant cùng brand"
    if entity.name in {"size", "size_old", "size_new"}:
        # "size bốn mươi ba" is 43, never XL: a size is what the customer said, in letters
        # or in words, not a value the extractor picked.
        from ecommerce_callcenter_agent.perception.numbers import normalize_sizes

        value = str(entity.value).strip()
        if not value or not (_literal_value(value, entity.source_text)
                             or _literal_value(value, normalize_sizes(entity.source_text))):
            return "size không có trong lời khách"
    if entity.name in {"order_id", "promo_code", "product_code", "code"}:
        if not isinstance(entity.value, str) or not _literal_value(entity.value, entity.source_text):
            return "mã/tên không xuất hiện nguyên văn trong bằng chứng"
    # product_name is a semantic name the model may canonicalize from catalog
    # candidates ("Pison" -> "Pigeon"). Verbatim evidence grounds the source_text
    # above; the name value must be either a literal quote or a candidate name.
    if entity.name == "product_name":
        if not isinstance(entity.value, str):
            return "product_name phải là chuỗi"
        if not _literal_value(entity.value, entity.source_text) and not (
                _grounds_candidate_name(entity.value, catalog_candidates)
                and _sounds_like_evidence(entity.value, entity.source_text)):
            return "product_name không xuất hiện nguyên văn và không khớp candidate catalog"
        resolved = resolve_product_name_to_sku(entity.value)
        if resolved is not None and _ambiguous_brand_only(resolved, entity.source_text):
            return "tên canonical thêm variant không có trong bằng chứng"


def _literal_value(value: str, text: str) -> bool:
    return bool(re.search(r"(?<![\w-])" + re.escape(value) + r"(?![\w-])", text, re.I))


def _grounds_candidate_name(value: str, candidates: list[dict] | None) -> bool:
    """True when a product_name matches a retrieved catalog candidate's name.

    Lets the model emit a canonical name (``Pigeon``) for a mis-heard mention
    (``Pison``) while rejecting names invented outside the catalog (``AirPure Z``).
    """
    if not candidates or not isinstance(value, str):
        return False
    folded = _fold_alias(value)
    if not folded:
        return False
    return any(folded in _fold_alias(candidate.get("name", ""))
               for candidate in candidates)


def _sounds_like_evidence(value: str, text: str) -> bool:
    """A canonical name stands for something the customer said that sounds like it.

    A mis-heard mention ("Pison" for Pigeon) is close to the name; a product the customer
    never mentioned ("mẫu nào giá mềm hơn" read as HikePro) is close to nothing said.
    """
    from difflib import SequenceMatcher

    name = _fold_alias(value).split()
    said = _fold_alias(text).split()
    if not name or not said:
        return False
    for size in {len(name), max(1, len(name) - 1), len(name) + 1}:
        for start in range(0, max(1, len(said) - size + 1)):
            window = " ".join(said[start:start + size])
            if SequenceMatcher(None, " ".join(name), window).ratio() >= 0.6:
                return True
    return False


def _fold_alias(value: str) -> str:
    import re
    from ecommerce_callcenter_agent.catalog.search import fold
    return " ".join(re.findall(r"[a-z0-9]+", fold(value)))


def _quantity_values(text: str) -> set[int]:
    import re
    from ecommerce_callcenter_agent.perception.numbers import parse_spoken_number
    words = r"(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|linh|lẻ)"
    spans = re.finditer(
        r"(?<!\w)(?:\d{1,4}|(?:" + words + r")(?:\s+" + words + r"){0,3})(?!\w)",
        text.lower())
    return {parsed for match in spans
            if (parsed := parse_spoken_number(match.group())) is not None}

def _duration_values(name: str, evidence: str) -> set[int]:
    from ecommerce_callcenter_agent.perception.numbers import parse_spoken_number
    word = r"(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|linh|lẻ)"
    number = r"(?:\d+|" + word + r"(?:\s+" + word + r")*)"
    pattern = (r"(?<!\w)(" + number + r")(?:\s*(?:[-–]|đến|tới)\s*("
               + number + r"))?\s*(ngày|ngay|tháng|thang|năm|nam|tuần|tuan|giờ|gio)(?!\w)")
    values = set()
    for match in re.finditer(pattern, evidence, re.I):
        unit = {"ngay": "ngày", "thang": "tháng", "nam": "năm", "tuan": "tuần", "gio": "giờ"}.get(
            match[3].casefold(), match[3].casefold())
        for raw in (match[1], match[2]):
            value = parse_spoken_number(raw) if raw is not None else None
            if value is None:
                continue
            if name == "warranty_months" and unit in {"tháng", "năm"}:
                values.add(value * (12 if unit == "năm" else 1))
            elif name != "warranty_months" and unit in {"ngày", "tuần"}:
                values.add(value * (7 if unit == "tuần" else 1))
            elif name == "delivery_days" and unit == "giờ" and value % 24 == 0:
                values.add(value // 24)
    return values


def _resolve_catalog_sku(sku: str, evidence: str) -> str | None:
    """Accept only a catalog SKU whose exact canonical name/brand alias is spoken."""
    from ecommerce_callcenter_agent.catalog.search import default_search
    source = _fold_alias(evidence)
    catalog = default_search().products
    by_sku = [product for product in catalog if product["sku"].casefold() == sku.casefold()]
    if not by_sku:
        return None
    target = by_sku[0]
    aliases = {target["name"]}
    import re
    brand_match = re.search(re.escape(target["brand"]), target["name"], re.I)
    if brand_match:
        suffix = target["name"][brand_match.end():].strip()
        if suffix:
            aliases.add(f"{target['brand']} {suffix}")
    matches = set()
    for product in catalog:
        product_aliases = {product["name"]}
        brand_match = re.search(re.escape(product["brand"]), product["name"], re.I)
        if brand_match:
            suffix = product["name"][brand_match.end():].strip()
            if suffix:
                product_aliases.add(f"{product['brand']} {suffix}")
        if any(f" {_fold_alias(alias)} " in f" {source} " for alias in product_aliases):
            matches.add(product["sku"])
    return target["sku"] if matches == {target["sku"]} and any(
        f" {_fold_alias(alias)} " in f" {source} " for alias in aliases) else None
def _ambiguous_brand_only(sku: str, evidence: str) -> bool:
    """Do not infer a variant from a literal bare brand with competing models."""
    from ecommerce_callcenter_agent.catalog.search import default_search
    products = default_search().products
    target = next((p for p in products if p["sku"] == sku), None)
    if target is None:
        return False
    brand = _fold_alias(target["brand"])
    source = _fold_alias(evidence)
    match = re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", source)
    if match is None:
        return False  # A genuinely misheard alias remains an LLM/context decision.
    peers = [p for p in products if p["brand"] == target["brand"]
             and not p["name"].casefold().startswith("combo")]
    if len(peers) < 2:
        return False
    common = set.intersection(*(set(_fold_alias(p["name"]).split()) for p in peers))
    name = _fold_alias(target["name"])
    target_brand = re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", name)
    if target_brand is None:
        return False
    distinct = set(name[target_brand.end():].split()) - common
    following = " ".join(source[match.end():].split()[:3])
    observed = set(following.split()) | {str(n) for n in _quantity_values(following)}
    return bool(distinct) and distinct.isdisjoint(observed)




def _attribute_evidence(quote, indexes: dict[str, EvidenceIndex],
                        ordered: list[str]) -> tuple[str, str] | None:
    if not isinstance(quote, str) or not quote.strip():
        return None
    # Prefer a literal source match over an ITN-equivalent match in another turn.
    for turn_id in ordered:
        literal = indexes[turn_id].literal(quote)
        if literal is not None:
            return turn_id, literal
    for turn_id in ordered:
        restored = indexes[turn_id].restore(quote)
        if restored is not None:
            return turn_id, restored
    return None


def _dedup_candidates(candidate_lists: list[list[dict]]) -> list[dict]:
    """Union per-turn candidate lists, keeping the first occurrence of each SKU."""
    seen: set[str] = set()
    merged: list[dict] = []
    for candidates in candidate_lists:
        for candidate in candidates:
            sku = candidate.get("sku")
            if isinstance(sku, str) and sku not in seen:
                seen.add(sku)
                merged.append(candidate)
    return merged


def _response_format(sources: list[str] | None = None) -> dict:
    """One typed, flat, static schema shared by model requests and entity validation.

    ``source_turn_id`` stays a plain string rather than a per-turn ``enum`` so the JSON
    schema inside the system prompt is byte-identical across turns and production UUIDs
    (preserving provider KV prefix cache); ``_unusable`` still enforces exact turn membership.
    """
    _ = sources
    schema = deepcopy(PerceptionResult.model_json_schema())
    entity = schema["$defs"]["Entity"]
    typed_slots = [
        ({"type": "integer", "minimum": 1},
         "budget_vnd price_vnd price_quoted_vnd competitor_price_vnd price_difference_vnd "
         "min_free_ship_vnd discount_vnd total_vnd qty return_days warranty_months delivery_days"),
        ({"type": "integer", "minimum": 0},
         "exchange_fee_vnd delivery_fee_vnd payment_fee_vnd bulky_fee_vnd"),
        ({"type": "number", "exclusiveMinimum": 0}, "room_area_m2"),
        ({"type": "boolean"}, "has_children in_stock speaker_changed"),
        ({"anyOf": [{"type": "integer", "minimum": 1},
                    {"type": "string", "enum": ["S", "M", "L", "XL", "XXL"]}]},
         "size size_old size_new"),
        ({"type": "string", "enum": sorted(BLOCKERS)}, "blocker"),
        ({"type": "string", "enum": sorted(OBJECTIONS)}, "objection"),
        ({"type": "string", "enum": sorted(COLORS)}, "color"),
        ({"type": "string", "enum": sorted(PAYMENTS)}, "payment"),
        ({"type": "string"},
         "sku variant_sku category product_name product_code code callback_at callback_date "
         "callback_period decision_maker outcome promo_code promo_gift promo_condition "
         "promo_expiry order_id order_date delivery_date"),
    ]
    for kind, names in (
        ("PHONE", "phone_ref phone phone_number sdt"),
        ("ADDR", "address_ref address shipping_address delivery_address shipping_address_ref delivery_address_ref"),
        ("NAME", "name_ref name customer_name customer_name_ref"),
        ("EMAIL", "email_ref email"),
        ("ZALO", "zalo_id_ref zalo_id zalo"),
        ("FB", "fb_id_ref fb_id facebook_id"),
        ("ID", "national_id_ref"),
        ("BANK", "bank_account_ref"),
    ):
        typed_slots.append(({"type": "string", "pattern": rf"^\[\[{kind}_[0-9]+\]\]$"}, names))
    branches = []
    for value_schema, names in typed_slots:
        branch = deepcopy(entity)
        branch["properties"]["name"] = {"type": "string", "enum": names.split()}
        branch["properties"]["value"] = value_schema
        branch["properties"]["source_turn_id"] = {"type": "string"}
        # Pydantic keeps defaults optional for old stored payloads, while the
        # strict provider wire contract requires every property (e.g. polarity).
        branch["required"] = list(branch["properties"])
        branches.append(branch)
    schema["$defs"]["Entity"] = {"anyOf": branches}
    schema["$defs"].pop("JsonValue", None)
    schema["properties"]["draft_rejections"] = {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "draft_id": {"type": "integer", "minimum": 0},
                "source_text": {"type": "string"},
                "reason": {"type": "string", "enum": ["not_asserted", "wrong_context"]},
            }, "required": ["draft_id", "source_text", "reason"],
        },
    }
    schema["required"].append("draft_rejections")
    return {"type": "json_schema", "json_schema": {
        "name": "grounded_extraction", "strict": True, "schema": schema,
    }}

def _catalog_alias_skus(text: str, turn_id: str) -> list[Entity]:
    """A sku for each product whose name or alias appears verbatim and points to exactly one sku."""
    from ecommerce_callcenter_agent.catalog.search import default_search

    found: list[Entity] = []
    for product in default_search().products:
        if product["name"].casefold().startswith("combo"):
            continue
        aliases = {product["name"]}
        brand = re.search(re.escape(product["brand"]), product["name"], re.I)
        if brand and product["name"][brand.end():].strip():
            aliases.add(product["name"][brand.start():])
        for alias in aliases:
            match = re.search(r"(?<![\w-])" + re.escape(alias) + r"(?![\w-])", text, re.I)
            if match and resolve_product_name_to_sku(alias) == product["sku"]:
                found.append(Entity(name="sku", value=product["sku"], source_turn_id=turn_id,
                                    source_text=match.group()))
                break
    # ASR frequently collapses or substitutes short Vietnamese model names.
    # Keep these aliases explicit and model-specific so a bare brand stays ambiguous.
    spoken_aliases = {
        "SKU-AP-X": (r"\b(?:e\s*pi\s*a|epia|eps?)\s+(?:x|ích)\b", r"\bmẫu\s+ích\b"),
        "SKU-AP-Y": (r"\b(?:e\s*pi\s*a|epia|epa|ep)\s+(?:y|ý|thế\s*pi)\b",),
        "SKU-AP-MINI": (r"\b(?:e\s*pi\s*a|epia|ep)\s+mini\b",),
        "SKU-AP-PRO": (r"\b(?:e\s*pi\s*a|epia|ep)\s+pr[oô]\b",),
        "SKU-XM-4L": (r"\b(?:xi\s*ao\s*mi|xiaomi|cmart|ciam)\s+(?:smart|s\s*m[aá]t)\s+(?:4|bốn|b[ơo]n)\s+(?:lite|lai|like)\b",),
        "SKU-XM-4P": (r"\b(?:xi\s*ao\s*mi|xiaomi)\s+(?:smart|s\s*m[aá]t)\s+(?:4|bốn|b[ơo]n)\s+(?:pro|pr[oô]|pr[oô]?)\b",),
        "SKU-SS-AX40": (r"\b(?:sam\s*sung|samsung)\s+a\s*(?:x|ích)\s*(?:40|bốn\s*mươi)\b",),
        "SKU-WF-RO9": (r"\b(?:a\s*r[oô]|ro)\s+(?:chín|9)\s+lõi\b|\bkar[oô]fi\s+(?:chín|9)\s+lõi\b",),
        "SKU-WF-RO10": (r"\b(?:ken\s*gu\s*ru|kangaroo)\s+(?:r[oô]\s*)?(?:mười|10)\s+lõi\b",),
        "SKU-WF-UF": (r"\b(?:u\s*ép|uf)\s+(?:sân|xân|sun|hao|thao)\b", r"\bdu\s+ép\s+xuống\s+hao\b"),
        "SKU-JK-DWN": (r"\b(?:áo\s+)?w[aà]l{1,2}[eê]y\b",),
        "SKU-WF-CORE": (r"\b(?:bộ\s*)?lõi\s+(?:lọc\s+)?(?:ro\s*)?(?:một|1)\s*(?:đến|-)?\s*(?:ba|3)\b",),
        "SKU-FAN-DC1": (r"\bpanasonic\s+f\s*(?:bốn|4)\s*(?:không|0)\s*(?:chín|9)\b",),
        "SKU-FAN-SEN": (r"\b(?:sen\s*c[oô]|senko|cent?s?)\s+(?:ts\s*)?(?:một\s*sáu|1\s*6|mười\s*sáu)\b|\b(?:sen\s*c[oô]|senko|central)\b",),
        "SKU-SN-RUN1": (r"\b(?:run\s*lite|run\s*lai|rung\s*lite|rung\s*lai)\s+(?:1|một|lên\s+một)\b",),
    }
    for sku, patterns in spoken_aliases.items():
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                found.append(Entity(name="sku", value=sku, source_turn_id=turn_id,
                                    source_text=match.group()))
                break
    return found


def _draft_entities(text, turn_id, call_date, recording_context, candidates, *, canonical=None):
    """Compute the evidence-backed local draft before asking the model."""
    draft = fallback_entities(text, turn_id, call_date, recording_context=recording_context)
    if canonical is not None and canonical != text:
        index = EvidenceIndex(text, canonical)
        for entity in fallback_entities(canonical, turn_id, call_date,
                                        recording_context=recording_context):
            evidence = index.restore(entity.source_text)
            if evidence is not None:
                draft.append(entity.model_copy(update={"source_text": evidence}))
    if recording_context:
        draft.extend(_catalog_alias_skus(text, turn_id))
    sources = {turn_id: [(text, "unknown" if recording_context else "customer")]}
    unique = {}
    for entity in draft:
        if _unusable(entity, sources, recording_context, candidates) is None:
            unique.setdefault((entity.name, type(entity.value), entity.value, entity.source_text), entity)
    return list(unique.values())


def _overlaps(first, second, text):
    if first.source_turn_id != second.source_turn_id:
        return False
    a, b = text.find(first.source_text), text.find(second.source_text)
    return a >= 0 and b >= 0 and max(a, b) < min(
        a + len(first.source_text), b + len(second.source_text))


def _merge_drafts(model, drafts, sources, text, recording_context, candidates, notes):
    """Resolve same-mention conflicts, not all values of a recording-wide slot."""
    kept = list(model)
    for draft in drafts:
        if _unusable(draft, sources, recording_context, candidates) is not None:
            continue
        suppressed = False
        for old in list(kept):
            if old.name == draft.name and type(old.value) is type(draft.value) and old.value == draft.value:
                suppressed = True
                break
            if not _overlaps(old, draft, text):
                continue
            if {old.name, draft.name} == {"price_vnd", "budget_vnd"} and old.value == draft.value:
                if (money_values(old.source_text) != {old.value}
                        or money_values(draft.source_text) != {draft.value}):
                    continue
                explicit_budget = (draft.name == "budget_vnd" and re.search(
                    r"ngân\s+sách|ngan\s+sach|không quá|khong qua|tối đa|toi da|dưới|duoi|tổng.*(?:gần|khoảng|tầm)",
                    draft.source_text, re.I))
                if explicit_budget:
                    kept.remove(old)
                    notes.append("hybrid: explicit budget draft replaces price classification")
                else:
                    suppressed = True
                    notes.append("hybrid: contextual model classification replaces price draft")
                    break
            elif old.name in {"size_old", "size_new"} and draft.name == "size":
                suppressed = True
                break
            elif old.name == draft.name and old.value != draft.value and old.source_text == draft.source_text:
                if draft.name in {"in_stock", "sku"}:
                    kept.remove(old)
                    notes.append(f"hybrid: explicit {draft.name} draft resolves same-span conflict")
                else:
                    suppressed = True
                    notes.append(f"hybrid: model resolves same-span {draft.name} draft")
                    break
        if not suppressed:
            kept.append(draft)
    return kept


def _review_drafts(raw, drafts, indexes):
    """A draft may be removed only by an indexed, source-supported model review."""
    notes = defaultdict(list)
    if not isinstance(raw, dict):
        return raw, drafts, notes
    raw = dict(raw)
    reviews = raw.pop("draft_rejections", None)
    origin = next(iter(indexes))
    if (set(raw) != {"intent", "entities", "uncertainties"}
            or not isinstance(raw.get("intent"), str) or not raw["intent"].strip()
            or not isinstance(raw.get("entities"), list)
            or not isinstance(raw.get("uncertainties"), list)):
        return raw, drafts, notes  # A malformed envelope cannot erase local facts.
    if not isinstance(reviews, list):
        notes[origin].append("regex fallback: missing or invalid draft review")
        return raw, drafts, notes
    rejected = set()
    for index, review in enumerate(reviews):
        if not isinstance(review, dict) or set(review) != {"draft_id", "source_text", "reason"}:
            notes[origin].append(f"hybrid: invalid draft review {index}")
            continue
        draft_id = review.get("draft_id")
        if (type(draft_id) is not int or not 0 <= draft_id < len(drafts)
                or review.get("reason") not in {"not_asserted", "wrong_context"}):
            notes[origin].append(f"hybrid: invalid draft review {index}")
            continue
        draft = drafts[draft_id]
        quote = indexes[draft.source_turn_id].restore(review.get("source_text"))
        if quote is None or draft.source_text not in quote:
            notes[draft.source_turn_id].append(f"hybrid: unsupported draft review {index}")
            continue
        rejected.add(draft_id)
        notes[draft.source_turn_id].append(f"hybrid: draft {draft_id} rejected ({review['reason']})")
    return raw, [draft for i, draft in enumerate(drafts) if i not in rejected], notes



def _checked_result(raw, sources, turn_id: str, text: str, call_date: str, *,
                    recording_context: bool, failure: str | None = None,
                    catalog_candidates: list[dict] | None = None,
                    drafts: list[Entity] | None = None) -> PerceptionResult:
    """Keep valid siblings and recover only source-supported facts on degraded output."""
    notes, kept = [], []
    if failure:
        notes.append(f"regex fallback: {failure}")
    if not isinstance(raw, dict) or set(raw) != {"intent", "entities", "uncertainties"}:
        raw = {}
        notes.append("regex fallback: invalid result envelope")
    intent = raw.get("intent")
    if not isinstance(intent, str) or not intent.strip():
        intent = "unknown"
        notes.append("regex fallback: invalid intent")
    uncertainties = raw.get("uncertainties", [])
    if not isinstance(uncertainties, list) or any(
            not isinstance(note, str) or not note.strip() for note in uncertainties):
        uncertainties = []
        notes.append("regex fallback: invalid uncertainties")
    # Never retain provider diagnostics or raw identifiers in public uncertainties.
    for note in uncertainties:
        try:
            safe_text(note)
        except ValueError:
            notes.append("regex fallback: unsafe uncertainty")
        else:
            notes.append(note)
    items = raw.get("entities")
    if not isinstance(items, list):
        items = []
        notes.append("regex fallback: invalid entity list")
    degraded = bool(failure) or any(note.startswith("regex fallback:") for note in notes)
    wire_schema = _response_format(list(sources))["json_schema"]["schema"]
    entity_validator = Draft202012Validator({
        "$ref": "#/$defs/Entity", "$defs": wire_schema["$defs"]})
    for index, item in enumerate(items):
        try:
            entity = Entity.model_validate(item)
            if type(entity.value) not in (str, int, float, bool):
                raise ValueError("Entity values must be scalar")
            coerced, coerce_reason = coerce_entity_value(entity.name, entity.value)
            if coerced is None:
                reason = coerce_reason
            else:
                entity = entity.model_copy(update={"value": coerced})
                visible = entity.model_dump(exclude={"source_turn_id"})
                safe_text(json.dumps(visible, ensure_ascii=False))
                reason = _unusable(entity, sources, recording_context,
                                   catalog_candidates)
                if reason is None and not entity_validator.is_valid(
                        {**item, "value": coerced}):
                    reason = "entity không đúng schema kiểu dữ liệu/slot"
        except (ValidationError, ValueError):
            notes.append(f"regex fallback: entity {index} invalid schema or unsafe value")
            degraded = True
            continue
        if reason:
            notes.append(f"bỏ entity không dùng được — {entity.name}: {reason} (entity {index})")
            degraded = True
        else:
            kept.append(entity)
    # Canonical names chosen from candidates can recover misheard mentions;
    # the same bare-brand ambiguity guard still prevents invented variants.
    for entity in list(kept):
        if entity.name != "product_name":
            continue
        sku = resolve_product_name_to_sku(str(entity.value))
        if sku is not None and not _ambiguous_brand_only(sku, entity.source_text) and not any(
                old.name == "sku" and old.value == sku for old in kept):
            kept.append(Entity(
                name="sku", value=sku, source_turn_id=entity.source_turn_id,
                source_text=entity.source_text))
    if drafts is None:
        drafts = _draft_entities(text, turn_id, call_date, recording_context, catalog_candidates)
    kept = _merge_drafts(kept, drafts, sources, text, recording_context, catalog_candidates, notes)
    if degraded:
        if not any(note.startswith("regex fallback:") for note in notes):
            notes.append("regex fallback: rejected entities")
    return PerceptionResult(intent=intent, entities=kept, uncertainties=list(dict.fromkeys(notes)))

def perceive_rules(text: str, cleaned: str, turn_id: str, call_date: str) -> PerceptionResult:
    """Perception from rules alone: no model, a few milliseconds (design 6.4).

    What the rules can place from the customer's own words (phone, money, size, colour,
    payment, dates, a product named verbatim) is available before the graph starts. Anything
    that needs a model's reading is left to the extractor that runs alongside the turn.
    """
    if date.fromisoformat(call_date).isoformat() != call_date or not turn_id.strip():
        raise ValueError("Invalid turn metadata")
    safe_source_id(turn_id)
    safe_text(text)
    safe_text(cleaned)
    candidates = catalog_candidates(cleaned)
    drafts = _draft_entities(text, turn_id, call_date, False, candidates, canonical=cleaned)
    drafts += [entity for entity in _catalog_alias_skus(text, turn_id)
               if not any(d.name == "sku" and d.value == entity.value for d in drafts)]
    sources = {turn_id: [(text, "customer")]}
    return _checked_result({"intent": "rules", "entities": [], "uncertainties": []}, sources,
                           turn_id, text, call_date, recording_context=False,
                           catalog_candidates=candidates, drafts=drafts)


async def extract(text: str, cleaned: str, recent_context: list[BaseMessage],
                  turn_id: str, call_date: str, *, client, model: str,
                  recording_context: bool = False) -> PerceptionResult:
    if date.fromisoformat(call_date).isoformat() != call_date or not turn_id.strip():
        raise ValueError("Invalid turn metadata")
    safe_source_id(turn_id)
    safe_text(text)
    safe_text(cleaned)
    sources: dict[str, list[tuple[str, str]]] = {turn_id: [(text, "customer")]}
    context = []
    for message in recent_context:
        if message.type not in ("human", "ai") or not isinstance(message.content, str):
            continue
        origin = message.additional_kwargs.get("turn_id")
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError("Context messages must retain their source turn_id")
        safe_source_id(origin)
        safe_text(message.content)
        role = "assistant" if message.type == "ai" else "customer"
        sources.setdefault(origin, []).append((message.content, role))
        context.append({"role": message.type, "turn_id": origin, "text": message.content})
    prompt = PERCEPTION_PROMPT
    # Every turn, not only a recording. The sku rule rejects a value that is neither quoted
    # verbatim nor "in the catalog/candidates of the turn", and with no candidates the second
    # half of that test could never pass -- so in chat a customer saying "lấy máy X" had their
    # product dropped, working memory got no product slot, and everything scoped to a product
    # (colour, size, cart) had nothing to hang off. The candidates are derived from the
    # customer's own words, so this grounds the value rather than loosening the check.
    candidates = catalog_candidates(cleaned)
    drafts = _draft_entities(text, turn_id, call_date, recording_context, candidates, canonical=cleaned)
    evidence_index = EvidenceIndex(text, cleaned)
    payload = {
        "call_date": call_date, "turn_id": turn_id, "text": text,
        "cleaned_text": cleaned, "recent_context": context,
        "deterministic_entities": [
            {"draft_id": i, **e.model_dump(exclude={"source_turn_id"})} for i, e in enumerate(drafts)
        ],
    }
    if candidates is not None:
        payload["catalog_candidates"] = candidates
    try:
        response = await client.acompletion(
            model=model,
            messages=[{"role": "system", "content": prompt + "\nJSON schema:\n"
                       + json.dumps(_response_format(list(sources))["json_schema"]["schema"],
                                    ensure_ascii=False)},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            response_format=_response_format(list(sources)),
        )
        raw = json.loads(response.choices[0].message.content)
        failure = None
    except Exception as exc:
        raw, failure = None, f"model/JSON failure ({type(exc).__name__})"
    raw, drafts, review_notes = _review_drafts(raw, drafts, {turn_id: evidence_index})
    if isinstance(raw, dict) and isinstance(raw.get("entities"), list):
        restored_items = []
        for index, item in enumerate(raw["entities"]):
            if isinstance(item, dict) and item.get("source_turn_id") == turn_id:
                evidence = evidence_index.restore(item.get("source_text"))
                if evidence is not None:
                    if evidence != item.get("source_text"):
                        review_notes[turn_id].append(f"evidence restored from local mapping (entity {index})")
                    item = {**item, "source_text": evidence}
            restored_items.append(item)
        raw["entities"] = restored_items
    if isinstance(raw, dict) and isinstance(raw.get("uncertainties"), list):
        raw["uncertainties"] = raw["uncertainties"] + review_notes[turn_id]
    return _checked_result(raw, sources, turn_id, text, call_date,
                           recording_context=recording_context, failure=failure,
                           catalog_candidates=candidates, drafts=drafts)
