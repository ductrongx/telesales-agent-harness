"""The key registry: which facts may be stored, how they are typed, and what BTC calls them."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, PrivacyClass, RetentionPolicy, SourceKind,
)

REGISTRY_VERSION = 1


class TtlClass(StrEnum):
    """Validity groups from docs/archive/business_process_spec.md §6.2."""

    TRAIT_12M = "trait_12m"
    LOGISTICS_6M = "logistics_6m"
    NEED_3M = "need_3m"
    BLOCKER_RESOLVED_OR_30D = "blocker_resolved_or_30d"
    QUOTE_KEEP = "quote_keep"
    LIFECYCLE = "lifecycle"


TTL_DAYS: dict[TtlClass, int | None] = {
    TtlClass.TRAIT_12M: 365,
    TtlClass.LOGISTICS_6M: 182,
    TtlClass.NEED_3M: 91,
    TtlClass.BLOCKER_RESOLVED_OR_30D: 30,
    TtlClass.QUOTE_KEEP: None,
    TtlClass.LIFECYCLE: None,
}

Consumer = Literal["facts_used", "must_not_ask", "both", "brief_only"]


@dataclass(frozen=True)
class KeySpec:
    canonical_key: str
    btc_export_key: str
    value_type: Literal["integer", "boolean", "string", "object", "date"]
    consumer: Consumer
    btc_group: int
    ttl_class: TtlClass
    privacy_class: PrivacyClass
    retention_policy: RetentionPolicy
    allowed_sources: frozenset[SourceKind]
    confirm_required: bool
    entity_map: frozenset[str] = frozenset()
    note: str = ""
    allowed_fields: frozenset[str] = frozenset()

    def valid_until(self, effective_at: date) -> date | None:
        days = TTL_DAYS[self.ttl_class]
        return None if days is None else effective_at + _days(days)


def _days(count: int):
    from datetime import timedelta

    return timedelta(days=count)


_SPEECH = frozenset({SourceKind.CUSTOMER_UTTERANCE})
_SPEECH_OR_CRM = frozenset({SourceKind.CUSTOMER_UTTERANCE, SourceKind.CRM_HISTORICAL})
_SPEECH_OR_TOOL = frozenset({SourceKind.CUSTOMER_UTTERANCE, SourceKind.TOOL_RESULT})
_TOOL_OR_CRM = frozenset({SourceKind.TOOL_RESULT, SourceKind.CRM_HISTORICAL})

_SPECS: tuple[KeySpec, ...] = (
    KeySpec("trait.honorific", "honorific", "string", "brief_only", 1,
            TtlClass.TRAIT_12M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_CRM, False, frozenset({"honorific"}),
            "Schema-optional in CallBrief but graded by J06."),
    KeySpec("trait.room_area_m2", "room_area_m2", "integer", "both", 1,
            TtlClass.TRAIT_12M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"room_area_m2"})),
    KeySpec("trait.has_small_children", "has_children", "boolean", "must_not_ask", 1,
            TtlClass.TRAIT_12M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"has_children", "has_small_children"}),
            "Export name differs from the canonical name on purpose."),
    KeySpec("trait.size", "size", "string", "facts_used", 1,
            TtlClass.TRAIT_12M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_TOOL, False, frozenset({"size"})),
    KeySpec("logistics.payment_preference", "payment", "string", "must_not_ask", 2,
            TtlClass.LOGISTICS_6M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, True, frozenset({"payment", "payment_preference"})),
    KeySpec("logistics.delivery_area", "delivery_area", "object", "must_not_ask", 2,
            TtlClass.LOGISTICS_6M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_CRM, True, frozenset({"delivery_area"}),
            "Province and district only; the exact address stays in CRM.",
            allowed_fields=frozenset({"province", "district"})),
    # The organisers let the profile keep the delivery address the customer gave (the order
    # needs it) and read it back as `address`. Stored as said; the admission gate still
    # refuses a raw ID or account number inside it.
    KeySpec("logistics.address", "address", "string", "must_not_ask", 2,
            TtlClass.LOGISTICS_6M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_CRM, True, frozenset(),
            "The delivery address as the customer gave it, for the next call."),
    KeySpec("need.budget_vnd", "budget_vnd", "integer", "must_not_ask", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, True, frozenset({"budget_vnd"})),
    # What the shop advised, or what the customer chose: what "cái hôm trước" refers to and
    # what an order is for. Written only from the reading of a reply (agent.advice), never
    # from a product the customer merely asked about.
    KeySpec("need.product_advised", "product_advised", "string", "both", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_TOOL, False, frozenset(),
            "Advised (a looked-up product the reply recommended) or chosen by the customer."),
    # Products the customer asked about or was quoted, comparisons included. Context for the
    # next call; it never answers "which one did you advise".
    KeySpec("need.product_interest", "product_interest", "string", "brief_only", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_TOOL, False, frozenset({"sku", "product_advised"})),
    KeySpec("need.color", "color", "string", "both", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_TOOL, False, frozenset({"color"})),
    KeySpec("quote.price_quoted_vnd", "price_quoted_vnd", "integer", "both", 4,
            TtlClass.QUOTE_KEEP, PrivacyClass.STORABLE, RetentionPolicy.KEEP_AS_HISTORY,
            _SPEECH_OR_TOOL, False, frozenset({"price_quoted_vnd"}),
            "The price the customer was told. Not list_price_vnd, not today's price."),
    KeySpec("quote.promo_code", "promo_code", "string", "facts_used", 4,
            TtlClass.QUOTE_KEEP, PrivacyClass.STORABLE, RetentionPolicy.KEEP_AS_HISTORY,
            _SPEECH_OR_TOOL, False, frozenset({"promo_code"})),
    KeySpec("journey.blocker", "blocker", "object", "facts_used", 5,
            TtlClass.BLOCKER_RESOLVED_OR_30D, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"blocker"})),
    KeySpec("objection.statement", "objection", "string", "facts_used", 5,
            TtlClass.BLOCKER_RESOLVED_OR_30D, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"objection"}),
            "A stated objection is not automatically a blocker on the decision."),
    KeySpec("objection.competitor_price_vnd", "competitor_price_vnd", "integer", "both", 5,
            TtlClass.BLOCKER_RESOLVED_OR_30D, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"competitor_price_vnd"})),
    KeySpec("commerce.order_id", "order_id", "string", "both", 6,
            TtlClass.LIFECYCLE, PrivacyClass.STORABLE, RetentionPolicy.LIFECYCLE_BOUND,
            _TOOL_OR_CRM, False, frozenset({"order_id"}),
            "A reference only; current order state comes from commerce."),
    KeySpec("commerce.variant_sku", "variant_sku", "string", "facts_used", 6,
            TtlClass.LIFECYCLE, PrivacyClass.STORABLE, RetentionPolicy.LIFECYCLE_BOUND,
            _SPEECH_OR_TOOL, False, frozenset({"variant_sku"})),
)

FORBIDDEN_SUBJECTS: frozenset[str] = frozenset({
    "national_id", "cccd", "bank_account", "stk", "medical", "health",
    "insult", "agent_speculation",
})

BY_CANONICAL: dict[str, KeySpec] = {spec.canonical_key: spec for spec in _SPECS}
BY_EXPORT: dict[str, KeySpec] = {spec.btc_export_key: spec for spec in _SPECS}

BTC_CARRY_OVER_KEYS: frozenset[str] = frozenset({
    "blocker", "color", "competitor_price_vnd", "objection", "order_id",
    "price_quoted_vnd", "product_advised", "room_area_m2", "size", "variant_sku",
    "promo_code",
})


def declared_type(value: object) -> str:
    """This registry's type name for a Python value."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, str):
        return "string"
    if isinstance(value, date):
        return "date"
    return type(value).__name__


def spec_for_canonical(canonical_key: str) -> KeySpec | None:
    return BY_CANONICAL.get(canonical_key)


def spec_for_export(btc_export_key: str) -> KeySpec | None:
    return BY_EXPORT.get(btc_export_key)


def spec_for_entity(entity_name: str) -> KeySpec | None:
    """Map a perception entity name to a key, or None when nothing claims it."""
    for spec in _SPECS:
        if entity_name in spec.entity_map:
            return spec
    return None


def is_exportable_as_carry_over(btc_export_key: str) -> bool:
    return btc_export_key in BTC_CARRY_OVER_KEYS


def known_export_keys() -> frozenset[str]:
    return frozenset(BY_EXPORT)


def accepts_source(spec: KeySpec, source_kind: SourceKind) -> bool:
    return source_kind in spec.allowed_sources


def minimum_confirmation(spec: KeySpec) -> ConfirmationStatus:
    """The weakest confirmation at which this key's value may drive an action."""
    return ConfirmationStatus.CONFIRMED if spec.confirm_required else ConfirmationStatus.STATED
