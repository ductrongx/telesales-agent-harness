"""Extractor riêng của luồng audio offline: 1 lần gọi LLM cho mỗi lô lượt.

Cố ý tách khỏi ``perception/extract.py`` (thiết kế 18.6): luồng chat và luồng audio có mục tiêu và nhịp chạy
khác nhau, nên sửa luồng này chỉ phải test luồng này. Các helper bên dưới được sao chép nguyên văn từ
``perception/extract.py``; việc trùng lặp là đánh đổi có chủ ý (thiết kế 18.6.5). Nếu hai bản lệch nhau gây lỗi,
tách thư viện ITN thuần ra làm điểm dùng chung thay vì gộp lại luồng extract.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date

from jsonschema import Draft202012Validator
from pydantic import ValidationError

from ecommerce_callcenter_agent.agent.contracts import Entity, PerceptionResult
from ecommerce_callcenter_agent.audio.prompts import RECORDING_PERCEPTION_PROMPT
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id, safe_text
from ecommerce_callcenter_agent.perception.entity_schema import (
    BLOCKERS, COLORS, PAYMENTS, catalog_candidates, coerce_entity_value,
    resolve_product_name_to_sku, return_days_reject,
)
from ecommerce_callcenter_agent.perception.evidence import EvidenceIndex
from ecommerce_callcenter_agent.perception.fallback import fallback_entities
from ecommerce_callcenter_agent.perception.numbers import (
    money_values, normalize_spoken_codes, spoken_budget_shorthand, spoken_competitor_price_shorthand,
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
            if recording_context and entity.name == "budget_vnd":
                supported.update(value for _, value in spoken_budget_shorthand(entity.source_text))
            if recording_context and entity.name == "competitor_price_vnd":
                supported.update(value for _, value in spoken_competitor_price_shorthand(entity.source_text))
            free = any(term in entity.source_text.lower()
                       for term in ("miễn phí", "không mất phí", "tặng không"))
            if entity.value not in supported and not (entity.value == 0 and free):
                return "giá trị tiền chưa được bằng chứng và đơn vị rõ ràng hỗ trợ"
        elif entity.value not in _quantity_values(entity.source_text):
            return "số lượng không được bằng chứng hỗ trợ"
    if entity.name in {"return_days", "warranty_months", "delivery_days"} and (
            type(entity.value) is not int or entity.value < 0):
        return "số ngày/tháng phải là integer không âm"
    no_warranty = (recording_context and entity.name == "warranty_months" and entity.value == 0
                   and re.fullmatch(r"không (?:(?:có|được) )?bảo hành", entity.source_text, re.I))
    if entity.name in {"return_days", "warranty_months", "delivery_days"} and (
            not no_warranty and entity.value not in _duration_values(entity.name, entity.source_text)):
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
    if entity.name in {"order_id", "promo_code", "product_code", "code"}:
        evidence = entity.source_text
        if recording_context and entity.name == "order_id":
            evidence = normalize_spoken_codes(evidence)
        if not isinstance(entity.value, str) or not _literal_value(entity.value, evidence):
            return "mã/tên không xuất hiện nguyên văn trong bằng chứng"
    # product_name is a semantic name the model may canonicalize from catalog
    # candidates ("Pison" -> "Pigeon"). Verbatim evidence grounds the source_text
    # above; the name value must be either a literal quote or a candidate name.
    if entity.name == "product_name":
        if not isinstance(entity.value, str):
            return "product_name phải là chuỗi"
        if not _literal_value(entity.value, entity.source_text) and \
                not _grounds_candidate_name(entity.value, catalog_candidates):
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
    bundle_name = _bundle_label(target, catalog)
    if bundle_name and f" {_fold_alias(bundle_name)} " in f" {source} ":
        return target["sku"]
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


def _bundle_label(product, catalog) -> str | None:
    """Recognize a bundle by an explicit, unique ‘combo + main model’ label."""
    if not product.get("attributes", {}).get("bundle_of"):
        return None
    label, separator, _ = product["name"].partition(" + ")
    if not separator or not label.casefold().startswith("combo "):
        return None
    folded = _fold_alias(label)
    competing = [entry for entry in catalog if entry.get("attributes", {}).get("bundle_of")
                 and _fold_alias(entry["name"].partition(" + ")[0]) == folded]
    return label if len(competing) == 1 else None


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


def _response_format(sources: list[str]) -> dict:
    """One typed, flat schema shared by model requests and entity validation."""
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
        branch["properties"]["source_turn_id"] = {"type": "string", "enum": sources}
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


def _draft_entities(text, turn_id, call_date, recording_context, candidates, *, canonical=None,
                    sku_reading_mode="both"):
    """Compute the evidence-backed local draft before asking the model."""
    draft = fallback_entities(text, turn_id, call_date, recording_context=recording_context,
                              sku_reading_mode=sku_reading_mode)
    if canonical is not None and canonical != text:
        index = EvidenceIndex(text, canonical)
        for entity in fallback_entities(canonical, turn_id, call_date,
                                        recording_context=recording_context,
                                        sku_reading_mode=sku_reading_mode):
            evidence = index.restore(entity.source_text)
            if evidence is not None:
                draft.append(entity.model_copy(update={"source_text": evidence}))
    if recording_context:
        from ecommerce_callcenter_agent.catalog.search import default_search, tokens
        catalog_text = canonical or text
        evidence_index = EvidenceIndex(text, catalog_text) if catalog_text != text else None
        words = [(match, token) for match in re.finditer(r"[^\W_]+", catalog_text)
                 for token in tokens(match.group())]
        spoken = [token for _, token in words]
        mentions = set()
        bundles = set()
        catalog = default_search().products
        brand_counts = Counter(_fold_alias(product["brand"]) for product in catalog
                               if not product["name"].casefold().startswith("combo"))
        for product in catalog:
            bundle_label = _bundle_label(product, catalog)
            if bundle_label:
                bundles.add(product["sku"])
            if product["name"].casefold().startswith("combo") and not bundle_label:
                continue
            aliases = {bundle_label} if bundle_label else {product["name"]}
            brand = re.search(re.escape(product["brand"]), product["name"], re.I)
            if not bundle_label and brand and product["name"][brand.end():].strip():
                aliases.add(product["name"][brand.start():])
            elif not bundle_label and brand and len(brand.group()) >= 5 and brand_counts[_fold_alias(brand.group())] == 1:
                aliases.add(brand.group())
            for alias in aliases:
                expected = tokens(alias)
                if not expected or (not bundle_label and resolve_product_name_to_sku(alias) != product["sku"]):
                    continue
                for i in range(len(spoken) - len(expected) + 1):
                    if spoken[i:i + len(expected)] != expected:
                        continue
                    mentions.add((i, i + len(expected), product["sku"]))
        for start, end, sku in sorted(mentions):
            if any(a <= start and end <= b and (a, b) != (start, end) and other not in bundles
                   for a, b, other in mentions):
                continue
            evidence = catalog_text[words[start][0].start():words[end - 1][0].end()]
            if evidence_index is not None:
                evidence = evidence_index.restore(evidence)
                if evidence is None:
                    continue
            draft.append(Entity(name="sku", value=sku, source_turn_id=turn_id,
                                source_text=evidence))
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
        if (draft.name == "sku" and review["reason"] == "not_asserted"
                and (_literal_value(str(draft.value), draft.source_text)
                     or _resolve_catalog_sku(str(draft.value), draft.source_text))):
            # SKU records an explicit mention, including questions and negations.
            continue
        rejected.add(draft_id)
        notes[draft.source_turn_id].append(f"hybrid: draft {draft_id} rejected ({review['reason']})")
    return raw, [draft for i, draft in enumerate(drafts) if i not in rejected], notes


def _checked_result(raw, sources, turn_id: str, text: str, call_date: str, *,
                    recording_context: bool, failure: str | None = None,
                    catalog_candidates: list[dict] | None = None,
                    drafts: list[Entity] | None = None,
                    sku_reading_mode: str = "both") -> PerceptionResult:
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
            coerced, coerce_reason = coerce_entity_value(
                entity.name, entity.value, sku_reading_mode=sku_reading_mode)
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
        drafts = _draft_entities(text, turn_id, call_date, recording_context,
                                 catalog_candidates, sku_reading_mode=sku_reading_mode)
    kept = _merge_drafts(kept, drafts, sources, text, recording_context, catalog_candidates, notes)
    if recording_context and any(entity.name == "sku" for entity in kept):
        from ecommerce_callcenter_agent.catalog.search import default_search

        names_by_sku = {product["sku"]: product["name"] for product in default_search().products}
        present = {(entity.value, entity.polarity) for entity in kept if entity.name == "product_name"}
        for entity in tuple(kept):
            if entity.name != "sku":
                continue
            name = names_by_sku.get(entity.value)
            if name and (name, entity.polarity) not in present:
                kept.append(entity.model_copy(update={"name": "product_name", "value": name}))
                present.add((name, entity.polarity))
    if degraded:
        if not any(note.startswith("regex fallback:") for note in notes):
            notes.append("regex fallback: rejected entities")
    return PerceptionResult(intent=intent, entities=kept, uncertainties=list(dict.fromkeys(notes)))


async def extract_recording_batch(turns, call_date: str, *, client, model: str,
                                  vault, context=(), sku_reading_mode="both"):
    """Extract a chunk, isolating invalid rows and recovering facts without another model call."""
    from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
    # Imported here: audio.recording imports this module at the top, so a top-level import would be circular.
    from ecommerce_callcenter_agent.audio.recording import PreparedTurn

    if date.fromisoformat(call_date).isoformat() != call_date:
        raise ValueError("Invalid call date")
    if len({turn.turn_id for turn in turns}) != len(turns):
        raise ValueError("Recording turn IDs must be unique")
    for turn in turns:
        if not turn.turn_id.strip():
            raise ValueError("Recording turn IDs must be non-empty")
        safe_source_id(turn.turn_id)
    prepared_text = {
        turn.turn_id: prepare_audio_text(turn.text, vault, call_date)
        for turn in turns
    }
    for source, canonical in prepared_text.values():
        safe_text(source)
        safe_text(canonical)
    sources = {turn.turn_id: [(prepared_text[turn.turn_id][0], turn.role)]
               for turn in turns}
    # Deterministic catalog candidates per turn feed the model a grounded SKU
    # shortlist so mis-heard mentions resolve without inventing identifiers.
    candidates = {
        turn.turn_id: catalog_candidates(prepared_text[turn.turn_id][1], top_k=10)
        for turn in turns
    }
    drafts = {
        turn.turn_id: _draft_entities(prepared_text[turn.turn_id][0], turn.turn_id,
                                     call_date, True, candidates[turn.turn_id],
                                     canonical=prepared_text[turn.turn_id][1],
                                     sku_reading_mode=sku_reading_mode)
        for turn in turns
    }
    if client is None:
        return {
            turn_id: PreparedTurn(source, canonical, _checked_result(
                {"intent": "recording", "entities": [], "uncertainties": []},
                {turn_id: sources[turn_id]}, turn_id, source, call_date,
                recording_context=True, catalog_candidates=candidates[turn_id],
                drafts=drafts[turn_id], sku_reading_mode=sku_reading_mode,
            ), vault)
            for turn_id, (source, canonical) in prepared_text.items()
        }
    indexes = {turn_id: EvidenceIndex(*prepared) for turn_id, prepared in prepared_text.items()}
    ctx = []
    for turn in context:
        source, canonical = prepare_audio_text(turn.text, vault, call_date)
        safe_text(source)
        safe_text(canonical)
        ctx.append({"turn_id": turn.turn_id, "speaker_id": turn.speaker_id,
                    "role": turn.role, "text": source, "cleaned_text": canonical})
    # One flat extraction over the whole transcript: the model understands the
    # full conversation (context for disambiguation) but only returns a flat
    # entity list; turn attribution is deterministic, not a model concern.
    ordered = [turn.turn_id for turn in turns]
    full_source = "\n".join(prepared_text[turn_id][0] for turn_id in ordered)
    full_canonical = "\n".join(prepared_text[turn_id][1] for turn_id in ordered)
    turn_roles = []
    offset = 0
    for turn in turns:
        turn_roles.append({"start": offset, "role": turn.role})
        offset += len(prepared_text[turn.turn_id][0]) + 1
    full_candidates = _dedup_candidates([candidates[turn_id] for turn_id in ordered])
    candidates_by_turn = [
        {"turn_id": turn_id, "candidates": candidates[turn_id]}
        for turn_id in ordered if candidates[turn_id]
    ]
    flat_drafts = [entity for turn_id in ordered for entity in drafts[turn_id]]
    failure = None
    try:
        response = await client.acompletion(
            model=model,
            max_tokens=min(16384, max(2048, 768 * (len(turns) + 1))),
            messages=[
                {"role": "system", "content": RECORDING_PERCEPTION_PROMPT
                 + "\nReturn one flat result for the whole recording, not per turn. "
                   "Context is interpretation only; each entity must quote its own "
                   "verbatim source_text, never the context turns. SKU shortlist entries "
                   "are grouped in catalog_candidates_by_turn; use only candidates "
                   "listed for the turn containing the quoted source_text.\nJSON schema:\n"
                 + json.dumps(_response_format(["recording"])["json_schema"]["schema"],
                              ensure_ascii=False)},
                {"role": "user", "content": json.dumps({
                    "call_date": call_date, "context": ctx,
                    "text": full_source, "cleaned_text": full_canonical,
                    "turn_roles": turn_roles,
                    "catalog_candidates_by_turn": candidates_by_turn,
                    "deterministic_entities": [
                        {"draft_id": i, **entity.model_dump(exclude={"source_turn_id"})}
                        for i, entity in enumerate(flat_drafts)
                    ],
                }, ensure_ascii=False)},
            ],
            # The prompt carries the schema and _checked_result validates it locally.
            # JSON object mode also works with providers that reject strict schemas.
            response_format={"type": "json_object"},
        )
        payload = json.loads(response.choices[0].message.content)
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            failure = "model authentication failure"
        elif status == 429:
            failure = "model rate limit"
        else:
            failure = f"model/JSON failure ({type(exc).__name__})"
        payload = None
    payload, reviewed_drafts, review_notes = _review_drafts(payload, flat_drafts, indexes)
    drafts = {turn_id: [] for turn_id in ordered}
    for entity in reviewed_drafts:
        drafts[entity.source_turn_id].append(entity)
    if not isinstance(payload, dict) or set(payload) != {"intent", "entities", "uncertainties"}:
        payload, failure = {}, failure or "invalid flat envelope"
    # Recover only exact words or a trusted ITN-equivalent source span. Rejected
    # quotes get per-entity diagnostics, never a failure copied to every turn.
    grouped: dict[str, list[dict]] = {}
    attribution_notes: dict[str, list[str]] = defaultdict(list)
    items = payload.get("entities", [])
    if not isinstance(items, list):
        items = []
        failure = failure or "invalid entity list"
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            attribution_notes[ordered[0]].append(f"regex fallback: entity {index} invalid schema")
            continue
        attributed = _attribute_evidence(item.get("source_text"), indexes, ordered)
        if attributed is None:
            attribution_notes[ordered[0]].append(
                f"regex fallback: unattributable source_text (entity {index})")
            continue
        turn_id, evidence = attributed
        if evidence != item.get("source_text"):
            attribution_notes[turn_id].append(f"evidence restored from local mapping (entity {index})")
        grouped.setdefault(turn_id, []).append({
            **item, "source_turn_id": turn_id, "source_text": evidence,
        })
    intent = payload.get("intent")
    uncertainties = payload.get("uncertainties", [])
    result = {}
    for turn in turns:
        source, canonical = prepared_text[turn.turn_id]
        raw = {
            "intent": intent if isinstance(intent, str) and intent.strip() else "recording",
            "entities": grouped.get(turn.turn_id, []),
            "uncertainties": ((uncertainties if isinstance(uncertainties, list)
                               and turn.turn_id == ordered[0] else [])
                              + attribution_notes[turn.turn_id] + review_notes[turn.turn_id]),
        }
        perception = _checked_result(
            raw, {turn.turn_id: sources[turn.turn_id]}, turn.turn_id, source, call_date,
            recording_context=True, failure=failure,
            catalog_candidates=candidates[turn.turn_id], drafts=drafts[turn.turn_id],
            sku_reading_mode=sku_reading_mode,
        )
        result[turn.turn_id] = PreparedTurn(source, canonical, perception, vault)
    return result
