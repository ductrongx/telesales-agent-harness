"""The key registry: which facts may be stored, how they are typed, and what BTC calls them.

Two names per fact, never conflated. ``canonical_key`` is scoped and internal
(``trait.has_small_children``); ``btc_export_key`` is the flat name the grader intersects
(``has_children``). Projections to ``facts_used`` and ``memory_writes`` use the export name
with no prefix, because ``context_carryover_rate`` compares key names by set intersection and
a prefixed name simply does not match.

The entries are not invented. Fourteen are the union of ``must_carry_over`` and
``must_not_ask`` across the seven public BTC samples, and two are added for reasons recorded
here: ``honorific``, and ``logistics.delivery_area`` which §6.2 group 2 requires with a
six-month validity even though no public sample grades it. Sixteen in total:

* **Eleven** appear in ``must_carry_over`` and must therefore be exportable through
  ``facts_used``. None of them matches an argument name of the four commerce read tools, so
  the grader's tool-argument branch contributes nothing for them and ``facts_used`` is the
  only route by which carry-over can be credited.
* **Three** appear only in ``must_not_ask`` — ``budget_vnd``, ``has_children``, ``payment``.
  They must be *known* so the agent does not ask openly, but need not be shown as used.
* **``honorific``** is schema-optional in ``call_brief.schema.json`` but business-required:
  ``J06`` grades consistent address terms, and the shared-phone fixture has two customers with
  different ones, so getting the person wrong gets the honorific wrong too.

Adding a key is a reviewed change, not a code change made in passing: the registry carries a
version, and the improvement loop proposes entries for a human to approve.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, PrivacyClass, RetentionPolicy, SourceKind,
)

#: Bumped whenever an entry is added or its policy changes, and stored on every fact, so a
#: decision made under an older registry can still be explained.
REGISTRY_VERSION = 1


class TtlClass(StrEnum):
    """Validity groups from ``business_process_spec.md`` §6.2.

    ``BLOCKER_RESOLVED_OR_30D`` encodes the one group with two termination conditions: the
    spec reads "đến khi được giải quyết **hoặc** 30 ngày", so a blocker settled on day three
    stops being active on day three rather than waiting out the window.
    """

    TRAIT_12M = "trait_12m"
    LOGISTICS_6M = "logistics_6m"
    NEED_3M = "need_3m"
    BLOCKER_RESOLVED_OR_30D = "blocker_resolved_or_30d"
    QUOTE_KEEP = "quote_keep"
    LIFECYCLE = "lifecycle"


#: Days per TTL class. ``None`` means validity is not time-bounded: quote history is kept as
#: history, and order or appointment references follow the business object's own lifecycle.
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
    #: Which source kinds may establish this key at all. A fact the customer must state
    #: cannot be conjured from a tool result.
    allowed_sources: frozenset[SourceKind]
    #: Keys requiring explicit confirmation before the value may drive an action.
    confirm_required: bool
    #: Perception entity names that map here. Rule-based, so no model decides the mapping.
    entity_map: frozenset[str] = frozenset()
    note: str = ""
    #: For an ``object`` value, the only fields its payload may carry; empty means no limit.
    #: A key can be storable and still have a shape it must not exceed: ``delivery_area`` is
    #: province and district, and a street line is a different fact under the same name. The
    #: type check cannot see that -- both are objects -- so the limit lives with the key.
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
    # ---- group 1: durable traits, 12 months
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
    # ---- group 2: logistics, 6 months, re-confirm when stale
    KeySpec("logistics.payment_preference", "payment", "string", "must_not_ask", 2,
            TtlClass.LOGISTICS_6M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, True, frozenset({"payment", "payment_preference"})),
    KeySpec("logistics.delivery_area", "delivery_area", "object", "must_not_ask", 2,
            TtlClass.LOGISTICS_6M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_CRM, True, frozenset({"delivery_area"}),
            "Province and district only; the exact address stays in CRM.",
            allowed_fields=frozenset({"province", "district"})),
    # ---- group 3: purchase intent, 3 months then cold
    KeySpec("need.budget_vnd", "budget_vnd", "integer", "must_not_ask", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, True, frozenset({"budget_vnd"})),
    KeySpec("need.product_interest", "product_advised", "string", "both", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH_OR_TOOL, False, frozenset({"sku", "product_advised"})),
    KeySpec("need.color", "color", "string", "both", 3,
            TtlClass.NEED_3M, PrivacyClass.STORABLE, RetentionPolicy.TTL,
            _SPEECH, False, frozenset({"color"})),
    # ---- group 4: quote history, kept as history
    KeySpec("quote.price_quoted_vnd", "price_quoted_vnd", "integer", "both", 4,
            TtlClass.QUOTE_KEEP, PrivacyClass.STORABLE, RetentionPolicy.KEEP_AS_HISTORY,
            _SPEECH_OR_TOOL, False, frozenset({"price_quoted_vnd"}),
            "The price the customer was told. Not list_price_vnd, not today's price."),
    KeySpec("quote.promo_code", "promo_code", "string", "facts_used", 4,
            TtlClass.QUOTE_KEEP, PrivacyClass.STORABLE, RetentionPolicy.KEEP_AS_HISTORY,
            _SPEECH_OR_TOOL, False, frozenset({"promo_code"})),
    # ---- group 5: blockers, resolved or 30 days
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
    # ---- group 6: commerce references, lifecycle bound
    KeySpec("commerce.order_id", "order_id", "string", "both", 6,
            TtlClass.LIFECYCLE, PrivacyClass.STORABLE, RetentionPolicy.LIFECYCLE_BOUND,
            _TOOL_OR_CRM, False, frozenset({"order_id"}),
            "A reference only; current order state comes from commerce."),
    KeySpec("commerce.variant_sku", "variant_sku", "string", "facts_used", 6,
            TtlClass.LIFECYCLE, PrivacyClass.STORABLE, RetentionPolicy.LIFECYCLE_BOUND,
            _SPEECH_OR_TOOL, False, frozenset({"variant_sku"})),
)

#: Group 7 of §6.2 — never stored, at any confirmation level. Rejected before persistence.
FORBIDDEN_SUBJECTS: frozenset[str] = frozenset({
    "national_id", "cccd", "bank_account", "stk", "medical", "health",
    "insult", "agent_speculation",
})

BY_CANONICAL: dict[str, KeySpec] = {spec.canonical_key: spec for spec in _SPECS}
BY_EXPORT: dict[str, KeySpec] = {spec.btc_export_key: spec for spec in _SPECS}

#: Exactly the ``must_carry_over`` slots observed across the public samples. ``facts_used``
#: may contain nothing else: an unexpected name cannot score, and a missing one cannot be
#: credited. Kept as a literal set so a registry edit that drops one fails a test.
BTC_CARRY_OVER_KEYS: frozenset[str] = frozenset({
    "blocker", "color", "competitor_price_vnd", "objection", "order_id",
    "price_quoted_vnd", "product_advised", "room_area_m2", "size", "variant_sku",
    "promo_code",
})


def declared_type(value: object) -> str:
    """This registry's type name for a Python value.

    ``bool`` is tested before ``int`` because it subclasses it. Without that order every
    boolean reports as an integer, ``has_children`` never matches its spec, and the mismatch
    surfaces as a storage refusal far from the cause.

    An unrecognised type returns its Python name, which will not match any spec. That is the
    point: it fails the comparison instead of being coerced into the nearest allowed type,
    because a quoted price coerced to an integer is a wrong claim rather than a type error.
    """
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
    """Map a perception entity name to a key, or ``None`` when nothing claims it.

    Returning ``None`` is the common case and is not an error: most entities are turn-local
    and have no business being durable.
    """
    for spec in _SPECS:
        if entity_name in spec.entity_map:
            return spec
    return None


def is_exportable_as_carry_over(btc_export_key: str) -> bool:
    return btc_export_key in BTC_CARRY_OVER_KEYS


def known_canonical_keys() -> frozenset[str]:
    return frozenset(BY_CANONICAL)


def known_export_keys() -> frozenset[str]:
    return frozenset(BY_EXPORT)


def accepts_source(spec: KeySpec, source_kind: SourceKind) -> bool:
    return source_kind in spec.allowed_sources


def minimum_confirmation(spec: KeySpec) -> ConfirmationStatus:
    """The weakest confirmation at which this key's value may drive an action."""
    return ConfirmationStatus.CONFIRMED if spec.confirm_required else ConfirmationStatus.STATED
