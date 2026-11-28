"""The agent's side of the memory boundary: graph state in, memory calls out."""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Iterable, Protocol

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import TurnWriteResult, WriteEngine
from ecommerce_callcenter_agent.memory.extraction import (
    candidate_from_tool_outcome, candidates_from_entities, retraction_candidates,
    speech_event_candidates,
)
from ecommerce_callcenter_agent.memory.identity import normalized_value
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, EventKind, JourneyStatus, MemoryCandidate,
    ToolOutcome,
)
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore

_log = logging.getLogger(__name__)

_UNDECIDED_KINDS = frozenset({"timeout", "transport"})
_PRIVATE_TOOL_ARGUMENTS = frozenset({"customer_phone", "customer_name", "address"})


def _memory_tool_args(value):
    """Keep public execution evidence, not session-bound identity/address references."""
    if isinstance(value, dict):
        return {key: _memory_tool_args(item) for key, item in value.items()
                if key not in _PRIVATE_TOOL_ARGUMENTS and not key.startswith("_")}
    if isinstance(value, list):
        return [_memory_tool_args(item) for item in value]
    return value


@dataclass
class MemoryServices:
    """A store and the engines over it, held per process rather than per turn."""

    source_name: ClassVar[str] = "memory_store"
    store: MemoryStore
    enabled: bool = True
    last_error: str | None = field(default=None, repr=False)
    def clock(self, call_date: date | str) -> BusinessClock:
        """A clock for one turn's business day."""
        if isinstance(call_date, str):
            return BusinessClock.from_iso(call_date)
        return BusinessClock(call_date)

    def write_engine(self, call_date: date | str) -> WriteEngine:
        return WriteEngine(self.store, self.clock(call_date))

    def recall_engine(self, call_date: date | str) -> RecallEngine:
        return RecallEngine(self.store, self.clock(call_date))

    def load_episodic_snapshot(self, session_id: str, customer_ref: str,
                               call_date: date | str) -> dict | None:
        return recall_episodic_patch({
            "session_id": session_id, "call_date": call_date,
            "identity": {"status": "resolved", "customer_ref": customer_ref},
        }, self)

    def refresh_profile(self, customer_ref: str, call_date: date | str) -> dict | None:
        return recall_profile_patch({
            "call_date": call_date,
            "identity": {"status": "resolved", "customer_ref": customer_ref},
        }, self)


class EpisodicProvider(Protocol):
    """Read-only, session/customer-scoped episode snapshot interface."""

    source_name: str

    def load_episodic_snapshot(self, session_id: str, customer_ref: str,
                               call_date: date | str) -> dict | None: ...


class ProfileProvider(Protocol):
    """Refreshable resolved-customer profile interface; never a permanent session cache."""

    source_name: str

    def refresh_profile(self, customer_ref: str, call_date: date | str) -> dict | None: ...


def subject_from_state(state: dict) -> SessionSubject:
    """Build the verified subject from resolved identity."""
    identity = state.get("identity") or {}
    status = identity.get("status") or "unresolved"
    if status != "resolved" or not identity.get("customer_ref"):
        return SessionSubject(status=_known_status(status))
    return SessionSubject(
        status="resolved", customer_ref=identity["customer_ref"],
        confirmed_slots=_confirmed_canonical_keys(state))


def _known_status(status: str) -> str:
    """Collapse any non-failure status to unresolved."""
    return status if status in ("unresolved", "not_found", "ambiguous", "error") \
        else "unresolved"


def _confirmed_canonical_keys(state: dict) -> frozenset[str]:
    from ecommerce_callcenter_agent.memory import keys

    canonical = set()
    for slot in (state.get("confirmed_slots") or {}):
        name = slot.rpartition("/")[2] if "/" in slot else slot.split(":", 1)[-1]
        spec = keys.spec_for_export(name) or keys.spec_for_entity(name)
        if spec is not None:
            canonical.add(spec.canonical_key)
    return frozenset(canonical)


def turn_source(state: dict, services: MemoryServices) -> TurnSource:
    """Where this turn's observations came from."""
    return TurnSource(
        business_session_ref=state["session_id"],
        source_turn_ref=state["turn_id"],
        call_date=services.clock(state["call_date"]).call_date)


def ambiguous_keys(candidates: Iterable[MemoryCandidate]) -> tuple[str, ...]:
    """Keys this turn asserted more than one value for.

    Two different colours both put forward as the choice is not something to resolve by
    position. The write layer now keeps them apart rather than letting one overwrite the
    other, but keeping two current values is not an answer either -- so neither is
    written and the agent asks.
    """
    values: dict[str, set[str]] = {}
    for candidate in candidates:
        if candidate.target != "profile_fact" or candidate.canonical_key is None:
            continue
        values.setdefault(candidate.canonical_key, set()).add(
            normalized_value(candidate.value))
    return tuple(sorted(key for key, seen in values.items() if len(seen) > 1))


def _single_choice_per_key(
        candidates: Iterable[MemoryCandidate]) -> tuple[MemoryCandidate, ...]:
    """Drop the profile candidates for any key that got two conflicting answers."""
    candidates = tuple(candidates)
    contested = set(ambiguous_keys(candidates))
    if not contested:
        return candidates
    return tuple(candidate for candidate in candidates
                 if candidate.target != "profile_fact"
                 or candidate.canonical_key not in contested)


def candidates_for_turn(state: dict, source: TurnSource) -> tuple[MemoryCandidate, ...]:
    """Everything this turn proposes: perception entities and tools that ran."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    perception = state.get("perception") or {}
    entities = [_EntityView(item) for item in perception.get("entities", [])]
    entities.extend(_views_for_newly_confirmed(state, entities))
    facts = candidates_from_entities(entities, source, turn_id=state["turn_id"])
    proposals = list(_single_choice_per_key(facts))
    # Kept as history even where the choice itself is ambiguous: what the customer
    # ruled out is not in doubt just because what they settled on is.
    proposals.extend(retraction_candidates(entities, source, turn_id=state["turn_id"]))
    # Speech events are added after the catalog filter below, not here.
    resolver = default_resolver()
    seen: set[tuple] = set()
    filtered = []
    for candidate in proposals:
        if candidate.canonical_key in {"need.product_interest", "need.product_advised",
                                       "commerce.variant_sku"}:
            value = candidate.value
            parent = resolver.parent_of(value)
            if not parent:
                _log.warning("memory candidate rejected: %s is not in catalog (%r)",
                             candidate.canonical_key, value)
                continue
            if candidate.canonical_key in {"need.product_interest", "need.product_advised"}:
                candidate = candidate.model_copy(update={"value": parent})
            elif not resolver.is_variant(value):
                _log.warning("memory candidate rejected: variant_sku is not a catalog variant (%r)", value)
                continue
        filtered.append(candidate)
    proposals = filtered
    proposals.extend(speech_event_candidates(entities, source, turn_id=state["turn_id"]))
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        candidate = _candidate_for_outcome(outcome, source, state["turn_id"])
        if candidate is not None:
            proposals.append(candidate)
            seen.add(_call_key(candidate.payload["tool"], candidate.payload["args"]))
    proposals.extend(quote_candidates(state, source))
    basket = _basket_candidate(state, source)
    if basket is not None:
        proposals.append(basket)
    proposals.extend(commerce_ref_candidates(state, source))
    proposals.extend(catalog_advice_candidates(state, source))
    proposals.extend(advised_candidates(state, source))
    proposals.extend(_sync_variant_candidates(state, proposals, source, resolver))
    if not any(candidate.canonical_key == "logistics.delivery_area" for candidate in proposals):
        proposals.extend(delivery_area_candidates(state, source))
    if not any(candidate.canonical_key == "logistics.address" for candidate in proposals):
        proposals.extend(address_candidates(state, source))
    for index, trace in enumerate(state.get("tool_calls") or []):
        candidate = _candidate_for_trace(trace, index, source, state["turn_id"])
        if candidate is None:
            continue
        key = _call_key(candidate.payload["tool"], candidate.payload["args"])
        if key not in seen:
            proposals.append(candidate)
            seen.add(key)
    return tuple(proposals)


_OUTCOME_STATUS = {
    "hen_goi_lai": JourneyStatus.WAITING_DECISION,
    "tu_choi": JourneyStatus.DECLINED,
    "chot_don": JourneyStatus.ORDERING,
}


def need_scope_for(state: dict) -> str | None:
    """Which need this session is about, or None when there is no evidence yet.

    The product the customer was told about: a quote whose price this turn's reply read
    out. A SKU the agent merely looked up (and then advised against, or never mentioned)
    is not the customer's interest; scoping a journey on every looked-up SKU made the
    next call resume on a product the customer never heard of.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.working import says_amount
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    reply = _reply_text(state)
    if not reply:
        return None
    resolver = default_resolver()
    told = {resolver.parent_of(data["sku"]) or data["sku"]
            for price, data, _ in _said_lookups(state, reply)
            if isinstance(data.get("sku"), str) and says_amount(reply, price) is not None}
    if told:
        return f"product:{told.pop()}" if len(told) == 1 else None
    # No price read out: the one product looked up, provided the reply is about it.
    skus = {sku for sku in (
        (trace.get("args") or {}).get("sku") for trace in state.get("tool_calls") or [])
        if isinstance(sku, str) and sku}
    if len(skus) != 1:
        return None
    sku = skus.pop()
    parent = resolver.parent_of(sku)
    named = {resolver.parent_of(mention) for _, mention in product_mentions(reply)}
    if sku in reply or (parent is not None and parent in named):
        return f"product:{parent or sku}"
    return None


def link_journey(state: dict, engine: WriteEngine, episode) -> None:
    """Attach this episode to the journey continuing the same need, opening one if needed."""
    scope = need_scope_for(state)
    if scope is None:
        return
    existing = next((journey for journey in engine.episodes.open_journeys(
        episode.customer_ref, limit=_JOURNEY_WINDOW) if journey.need_scope == scope), None)
    if existing is None:
        engine.episodes.open_journey(
            journey_id=f"jr-{episode.customer_ref}-{_slug(scope)}",
            customer_ref=episode.customer_ref, need_scope=scope,
            operation_id=f"journey-open|{episode.customer_ref}|{_slug(scope)}",
            episode_ids=(episode.episode_id,))
        return
    engine.episodes.attach_episode(
        journey=existing, episode=episode,
        operation_id=f"journey-link|{existing.journey_id}|{episode.episode_id}")


_JOURNEY_WINDOW = 8


def _slug(scope: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in scope).strip("-")


#: Promotion types the backend applies to every eligible order (pricing ``applied_promos``).
_BLANKET_PERKS = frozenset({"freecod", "freeship"})


def commerce_ref_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """A pointer for each order placed and callback booked this turn, so later calls know of them."""
    found: dict[tuple[str, str], MemoryCandidate] = {}
    rows = []
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes") or []:
        payload = outcome.get("payload") or {}
        trace = outcome.get("trace") or {}
        rows.append((trace.get("name") or outcome.get("name"), trace.get("args") or {},
                     payload.get("data") if payload.get("ok") else None, outcome.get("id")))
    for index, trace in enumerate(state.get("tool_calls") or []):
        rows.append((trace.get("name"), trace.get("args") or {}, trace.get("result"),
                     f"{state['turn_id']}#{index}"))
    # Orders loaded during identity lookup live on the resolved match record rather than in
    # tool_calls; record them as commerce refs so later calls recall the order_id.
    identity = state.get("identity") or {}
    if identity.get("status") == "resolved":
        ref_id = identity.get("customer_ref")
        for match in identity.get("matches") or []:
            if not isinstance(match, dict):
                continue
            if ref_id and match.get("customer_ref") and match.get("customer_ref") != ref_id:
                continue
            cdata = match.get("customer_data") or {}
            if isinstance(cdata.get("orders"), list) and cdata["orders"]:
                rows.append(("crm_get_customer", {}, {"orders": cdata["orders"]},
                             f"{state['turn_id']}#identity"))
    for name, args, data, call_ref in rows:
        if not isinstance(data, dict) or data.get("error"):
            continue
        name = str(name or "").replace(".", "_")
        if name == "order_create" and data.get("order_id"):
            lines = args.get("lines") if isinstance(args.get("lines"), list) else [args]
            first = lines[0] if lines and isinstance(lines[0], dict) else {}
            entries = [(("order", str(data["order_id"])),
                        {"ref_kind": "order", "external_id": str(data["order_id"]),
                         "status": str(data.get("status") or "created"),
                         "variant_sku": first.get("sku") or None})]
        elif name in ("order_status", "order_update") and data.get("order_id"):
            oid = str(data["order_id"])
            entries = [(("order", oid),
                        {"ref_kind": "order", "external_id": oid,
                         "status": str(data.get("status") or "known"),
                         "variant_sku": data.get("variant_sku") or data.get("sku") or None})]
        elif name == "crm_get_customer" and isinstance(data.get("orders"), list):
            entries = []
            for row in data["orders"][:5]:
                if isinstance(row, dict) and row.get("order_id"):
                    oid = str(row["order_id"])
                    entries.append((("order", oid),
                                    {"ref_kind": "order", "external_id": oid,
                                     "status": str(row.get("status") or "known"),
                                     "variant_sku": row.get("variant_sku") or row.get("sku") or None}))
        elif name == "schedule_callback" and data.get("callback_at"):
            entries = [(("callback", f"callback-{data['callback_at']}"),
                        {"ref_kind": "callback", "external_id": f"callback-{data['callback_at']}",
                         "status": "scheduled"})]
        else:
            continue
        for key, payload in entries:
            if key in found:
                continue
            found[key] = MemoryCandidate(
                candidate_id=f"ref-{state['turn_id']}-{key[0]}-{key[1]}",
                target="commerce_ref",
                proposed_confirmation=ConfirmationStatus.STATED,
                provenance=source.tool_result(tool_call_ref=str(call_ref or state["turn_id"]),
                                              outcome=ToolOutcome.COMMITTED),
                times=source.times(),
                actor_kind="tool",
                payload=payload)
    return list(found.values())


def _basket_candidate(state: dict, source: TurnSource) -> MemoryCandidate | None:
    from ecommerce_callcenter_agent.agent.basket import disclosed_basket
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.working import says_amount

    basket = disclosed_basket(state)
    if not basket or basket["turn_ref"] != state["turn_id"] or sum(line["qty"] for line in basket["lines"]) < 2:
        return None
    if any(event["name"] == "order_create" and event["ok"]
           and event["turn_id"] == state["turn_id"] for event in tool_events(state)):
        return None
    sentence = says_amount(_reply_text(state), basket["total_vnd"])
    if not sentence:
        return None
    return MemoryCandidate(
        candidate_id=f"basket-{state['turn_id']}", target="episode_event",
        event_kind=EventKind.QUOTE_ISSUED, actor_kind="agent",
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=source.agent_claim(sentence), times=source.times(), payload={"basket": basket},
    )


def quote_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """A quote for every price this turn's reply actually told the customer."""
    from ecommerce_callcenter_agent.agent.working import says_amount, is_rejection
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    reply = _reply_text(state)
    if not reply or is_rejection(current_customer_message(state)):
        return []
    candidates = []
    seen_quotes = set()
    for index, (price, data, trace) in enumerate(_said_lookups(state, reply)):
        sku = data.get("sku")
        key = (sku, price)
        if key in seen_quotes:
            continue
        sentence = says_amount(reply, price)
        if sentence is None:
            continue
        seen_quotes.add(key)
        if not isinstance(sku, str) or not sku:
            continue
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
        from ecommerce_callcenter_agent.agent.checkout import _price_promo
        resolver = default_resolver()
        parent = resolver.parent_of(sku)
        if not parent:
            _log.warning("memory quote rejected: SKU is not in catalog (%r)", sku)
            continue
        variant = resolver.variant(sku) if resolver.is_variant(sku) else None
        applied_promos = data.get("applied_promos") or []
        promo = _price_promo(applied_promos)
        call_ref = trace.get("id") or trace.get("tool_call_id") or f"{state['turn_id']}#tool-{index}"
        provenance = source.tool_result(tool_call_ref=call_ref, outcome=ToolOutcome.COMMITTED)
        times = source.times()
        # A discontinued product is the customer's old machine (a trade-in, a past order),
        # never the one being advised; remembering it as the interest overwrote the real one.
        product = resolver.product(parent) or {}
        retired = bool((product.get("attributes") or {}).get("discontinued"))
        # An accessory's price (a replacement filter) is asked about *for* the product the
        # customer is considering; remembering it as the interest replaced the real one.
        # An accessory the customer orders is still recorded, by the order.
        accessory = str(product.get("category") or "").endswith("phu-kien")
        # A quoted product is one the customer was interested in, compared or chosen;
        # which one was advised is ``advised_candidates``' to say.
        interested = not (retired or accessory)
        for canonical, value in (
                ("need.product_interest", parent if interested else None),
                ("commerce.variant_sku", sku if variant else None),
                ("trait.size", str(variant["size"])
                 if variant and variant.get("size") is not None else None),
                ("need.color", variant.get("color") if variant else None),
                ("quote.promo_code", promo)):
            if value is None:
                continue
            candidates.append(MemoryCandidate(
                candidate_id=f"profile-{state['turn_id']}-{index}-{canonical}",
                target="profile_fact", canonical_key=canonical, value=value,
                proposed_confirmation=ConfirmationStatus.STATED, provenance=provenance,
                times=times, actor_kind="agent"))
        applied = [item.get("promo_code") for item in applied_promos
                   if isinstance(item, dict) and item.get("promo_code")]
        # Free COD collection and free shipping are applied to every eligible order by the
        # backend; they are not an offer this customer was quoted. A gift is.
        offered = [item.get("promo_code") for item in applied_promos
                   if isinstance(item, dict) and item.get("promo_code")
                   and item.get("type") not in _BLANKET_PERKS]
        candidates.append(MemoryCandidate(
            candidate_id=f"quote-{state['turn_id']}-{index}",
            target="quote",
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.agent_claim(sentence),
            times=times,
            actor_kind="agent",
            payload={
                "sku": sku,
                "variant_sku": data.get("variant_sku"),
                "price_quoted_vnd": price,
                # The code the quoted price depends on, else the offer that came with it
                # (a gift). A blanket perk stays in promo_conditions only.
                "promo_code": promo or (offered[0] if offered else None),
                "promo_conditions": {"applied_promos": applied},
                "source_tool_trace": trace,
                "delivery_evidence": {"turn_ref": state["turn_id"],
                                      "source_text": sentence},
            }))
    return candidates


_PROVINCE_PREFIX = re.compile(r"^(?:thành phố|tp\.?|tỉnh)\s*", re.IGNORECASE)
_DISTRICT_PREFIX = re.compile(r"^(?:quận|q\.|huyện|thị xã|tx\.?)\s*", re.IGNORECASE)
_PROVINCE_ALIASES = {"hcm": "Hồ Chí Minh", "tphcm": "Hồ Chí Minh", "hồ chí minh": "Hồ Chí Minh",
                     "sài gòn": "Hồ Chí Minh", "sg": "Hồ Chí Minh", "hn": "Hà Nội"}


def delivery_area_of(address: str) -> dict | None:
    """Province and district from a stated address; never the street (that stays in CRM)."""
    parts = [part.strip() for part in address.split(",") if part.strip()]
    if len(parts) < 2:
        return None
    area: dict[str, str] = {}
    last = _PROVINCE_PREFIX.sub("", parts[-1]).strip()
    alias = _PROVINCE_ALIASES.get(last.lower().replace(".", "").strip())
    if len(parts) >= 3 or alias:
        area["province"] = alias or last
        district = parts[-2] if len(parts) >= 3 else None
    else:
        district = parts[-1]
    if district and not re.search(r"\d{2,}", district) or district and _DISTRICT_PREFIX.match(district):
        bare = _DISTRICT_PREFIX.sub("", district).strip()
        # "Quận 1" stays "Quận 1": a bare number names no district.
        area["district"] = district if bare.isdigit() else bare
    return area or None


_DELIVERY_AREA_CUE = re.compile(
    r"\b(?:giao|gửi|gui|ship|vận chuyển|van chuyen)"
    r"(?:\s+(?:hàng|hang|máy|may|đơn|don|giúp\s+\w+|giup\s+\w+|cho\s+\w+))?"
    r"\s+(?:về|ve|tới|toi|đến|den|qua|ra|vào|vao|ở|o|tại|tai)\s+",
    re.IGNORECASE,
)


def _area_from_cue(text: str) -> dict[str, str] | None:
    """Extract province or district named directly after a delivery verb without a street/comma.

    Uses the repo's Vietnamese place list (``perception/accents.py``) and province aliases
    so spoken phrases like "giao tới Bình Thạnh" or "ship về Đà Nẵng" become a clean
    ``logistics.delivery_area`` fact without ever storing street addresses.
    """
    from ecommerce_callcenter_agent.perception.accents import _places, fold

    places = _places()
    for cue in reversed(list(_DELIVERY_AREA_CUE.finditer(text))):
        tail = re.split(r"[.?!](?=\s|$)|[,;\n]", text[cue.end():cue.end() + 80])[0].strip()
        if not tail:
            continue
        # Explicit numbered district: "Quận 1", "Quận 7", "Q.3"
        m_num = re.match(r"^(?:quận|q\.?)\s*(\d{1,2})\b", tail, re.IGNORECASE)
        if m_num:
            return {"district": f"Quận {m_num[1]}"}
        # Strip optional admin prefix to match canonical place names.
        prefix_kind = None
        rest = tail
        if _PROVINCE_PREFIX.match(rest):
            prefix_kind = "province"
            rest = _PROVINCE_PREFIX.sub("", rest).strip()
        elif _DISTRICT_PREFIX.match(rest):
            prefix_kind = "district"
            rest = _DISTRICT_PREFIX.sub("", rest).strip()
        words = re.findall(r"[^\W\d_]+", rest)
        if not words:
            continue
        # Try longest leading place match (4..1 syllables).
        for length in (4, 3, 2, 1):
            if len(words) < length:
                continue
            chunk = words[:length]
            joined = " ".join(chunk).lower().replace(".", "").strip()
            if joined in _PROVINCE_ALIASES:
                return {"province": _PROVINCE_ALIASES[joined]}
            key = tuple(fold(w) for w in chunk)
            matched = places.get(key)
            if matched and (length >= 2 or prefix_kind is not None):
                canonical_place = " ".join(w[:1].upper() + w[1:] for w in matched)
                alias = _PROVINCE_ALIASES.get(canonical_place.lower())
                if alias:
                    return {"province": alias}
                if prefix_kind == "province" or canonical_place in {
                    "Hà Nội", "Đà Nẵng", "Hải Phòng", "Cần Thơ", "Huế", "Hồ Chí Minh",
                    "Bình Dương", "Đồng Nai", "Khánh Hòa", "Lâm Đồng", "Quảng Ninh",
                }:
                    return {"province": canonical_place}
                return {"district": canonical_place}
    return None


def delivery_area_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """The delivery area the customer stated this turn, so the next call need not ask."""
    from ecommerce_callcenter_agent.agent.checkout import stated_delivery_address
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    text = current_customer_message(state)
    if not text:
        return []
    from langchain_core.messages import HumanMessage

    address = stated_delivery_address({"messages": [HumanMessage(content=text)]})
    area = delivery_area_of(address) if address else None
    if not area:
        area = _area_from_cue(text)
    if not area:
        return []
    return [MemoryCandidate(
        candidate_id=f"profile-{state['turn_id']}-logistics.delivery_area",
        target="profile_fact", canonical_key="logistics.delivery_area", value=area,
        proposed_confirmation=ConfirmationStatus.STATED, provenance=source.speech(text[:200]),
        times=source.times(), actor_kind="customer")]


def address_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """The delivery address the customer gave this turn, kept as said.

    The words reach the graph with a labelled address already a vault token, so the host
    restores it here (``_restore_private``, supplied for this call only and never stored)
    before reading the address out of the sentence. Nothing is written when there is no
    such restorer or the address cannot be read: a token is never a value to remember.
    """
    from langchain_core.messages import HumanMessage

    from ecommerce_callcenter_agent.agent.checkout import stated_delivery_address
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.guardrails.pii import TOKEN

    restore = state.get("_restore_private")
    text = current_customer_message(state)
    if not text or not callable(restore):
        return []
    address = stated_delivery_address({"messages": [HumanMessage(content=restore(text))]})
    if not address or TOKEN.search(address):
        return []
    # Only store a detailed street address in logistics.address; a bare district/city
    # ("Bình Thạnh", "Sơn Trà, Đà Nẵng") belongs in logistics.delivery_area and must not
    # overwrite an earlier full street address.
    has_street_detail = bool(re.search(
        r"\d|\b(?:số|so|đường|duong|phố|pho|ngõ|ngo|hẻm|hem|ngách|ngach|"
        r"chung cư|chung cu|tòa|toa|khu đô thị|khu do thi|thôn|thon|ấp|ap|tổ|to)\b",
        address, re.IGNORECASE,
    ))
    if not has_street_detail:
        return []
    return [MemoryCandidate(
        candidate_id=f"profile-{state['turn_id']}-logistics.address",
        target="profile_fact", canonical_key="logistics.address", value=address,
        proposed_confirmation=ConfirmationStatus.STATED, provenance=source.speech(text[:200]),
        times=source.times(), actor_kind="customer")]


def catalog_advice_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """The product advised from a catalog lookup, when no pricing quote was read out.

    An agent often advises a machine with the catalog's list price and never calls the
    pricing tool in that turn. Remembering products only from read-out quotes then left the
    next call with no idea what had been advised. The evidence here is still a tool result:
    a product the catalog returned this turn, and the only such product the reply names.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.working import says_amount, is_rejection
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    reply = _reply_text(state)
    if not reply or is_rejection(current_customer_message(state)):
        return []
    if any(says_amount(reply, price) is not None for price, _, _ in _said_lookups(state, reply)):
        return []   # quote_candidates records the product whose price was read out
    resolver = default_resolver()
    returned: dict[str, dict] = {}
    for index, trace in enumerate(state.get("tool_calls") or []):
        result = trace.get("result")
        if trace.get("name") != "catalog.search" or not isinstance(result, dict):
            continue
        for item in result.get("items") or []:
            parent = resolver.parent_of(item.get("sku")) if isinstance(item, dict) else None
            attributes = item.get("attributes") or {}
            if parent and not attributes.get("bundle_of") and not attributes.get("discontinued"):
                returned.setdefault(parent, {"trace": trace, "index": index})
    from ecommerce_callcenter_agent.agent.working import normalise

    flat_reply = normalise(reply)
    named = {resolver.parent_of(sku) for _, sku in product_mentions(reply)}
    # The catalogue's own name, said in full, also names the product.
    for parent in returned:
        full_name = normalise((resolver.product(parent) or {}).get("name") or "")
        if full_name and full_name in flat_reply:
            named.add(parent)
    named &= set(returned)
    if len(named) != 1:
        return []
    parent = named.pop()
    trace = returned[parent]["trace"]
    call_ref = trace.get("id") or f"{state['turn_id']}#catalog-{returned[parent]['index']}"
    return [MemoryCandidate(
        candidate_id=f"profile-{state['turn_id']}-catalog-need.product_interest",
        target="profile_fact", canonical_key="need.product_interest", value=parent,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=source.tool_result(tool_call_ref=call_ref, outcome=ToolOutcome.COMMITTED),
        times=source.times(), actor_kind="agent")]


def _reply_text(state: dict) -> str:
    """What the agent said this turn, as the customer received it."""
    reply = state.get("final_response")
    return reply if isinstance(reply, str) else ""


def _looked_up(state: dict, parent: str) -> str | None:
    """The ref of a tool result of this call that returned ``parent``, or None.

    The grounding of an advice: the product was looked up (catalog, quote, stock) in this
    turn or an earlier one of the call. The agent may advise a machine it found two turns ago.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    resolver = default_resolver()
    found = [(trace.get("id") or f"{state['turn_id']}#tool-{index}", trace.get("result"))
             for index, trace in enumerate(state.get("tool_calls") or [])]
    found += [(f"{event.get('turn_id')}#{event.get('name')}-{event.get('index')}", event.get("data"))
              for event in tool_events(state) if event.get("ok")]
    for ref, result in found:
        if not isinstance(result, dict) or result.get("error"):
            continue
        skus = [item.get("sku") for item in result.get("items") or [] if isinstance(item, dict)]
        skus += [result.get("sku"), *[unit.get("sku") for unit in result.get("units") or []
                                      if isinstance(unit, dict)]]
        if any(resolver.parent_of(sku) == parent for sku in skus if isinstance(sku, str)):
            return ref
    return None


def advised_candidates(state: dict, source: TurnSource) -> list[MemoryCandidate]:
    """``product_advised``: the product this reply recommended, or the one the customer chose.

    Read from ``product_focus`` of this turn (agent.advice), and only from there: a product
    the customer asked about, compared or was quoted is ``product_interest``. When the reading
    is missing or failed, nothing is written, and what was advised before stays.

    The customer's choice is their words; a recommendation is grounded in the tool result
    that returned the product, since the agent's own words cannot state a fact.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.promotions import asks_about_promotion
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import normalise

    focus = state.get("product_focus")
    if not isinstance(focus, dict) or focus.get("turn_id") != state.get("turn_id"):
        return []
    resolver = default_resolver()
    customer_text = current_customer_message(state)
    brief = state.get("call_brief") or {}
    prior = (brief.get("profile_facts") or {}).get("product_advised")
    if isinstance(prior, dict):
        prior = prior.get("value")
    for field in ("customer_chose", "recommended"):
        parent = resolver.parent_of(focus.get(field)) if isinstance(focus.get(field), str) else None
        if not parent:
            continue
        product = resolver.product(parent) or {}
        if (product.get("attributes") or {}).get("discontinued") \
                or str(product.get("category") or "").endswith("phu-kien"):
            continue
        if field == "customer_chose":
            provenance = source.speech(customer_text)
        else:
            if isinstance(prior, str) and not resolver.same_product(prior, parent) \
                    and asks_about_promotion(customer_text) \
                    and not re.search(
                        r"\b(?:tu van|goi y|tim|tu van giup|co) (?:em |anh |chi |minh )?"
                        r"(?:mau|san pham|may|loai) (?:nao |khac|re hon|phu hop)", normalise(customer_text)):
                continue
            ref = _looked_up(state, parent)
            if ref is None:
                continue
            provenance = source.tool_result(tool_call_ref=ref, outcome=ToolOutcome.COMMITTED)
        return [MemoryCandidate(
            candidate_id=f"profile-{state['turn_id']}-advice-need.product_advised",
            target="profile_fact", canonical_key="need.product_advised", value=parent,
            proposed_confirmation=ConfirmationStatus.STATED, provenance=provenance,
            times=source.times(),
            actor_kind="customer" if field == "customer_chose" else "agent")]
    discussed = focus.get("discussed")
    has_prior_advised = bool((brief.get("profile_facts") or {}).get("product_advised") or brief.get("products_advised"))
    if isinstance(discussed, str) and not has_prior_advised:
        from ecommerce_callcenter_agent.agent.working import is_rejection

        parent = resolver.parent_of(discussed)
        product = resolver.product(parent) if parent else None
        if parent and product and not (product.get("attributes") or {}).get("discontinued") \
                and not str(product.get("category") or "").endswith("phu-kien") \
                and not is_rejection(current_customer_message(state)):
            ref = _looked_up(state, parent)
            provenance = (source.tool_result(tool_call_ref=ref, outcome=ToolOutcome.COMMITTED)
                          if ref is not None else source.speech(current_customer_message(state)))
            return [MemoryCandidate(
                candidate_id=f"profile-{state['turn_id']}-advice-need.product_advised",
                target="profile_fact", canonical_key="need.product_advised", value=parent,
                proposed_confirmation=ConfirmationStatus.STATED, provenance=provenance,
                times=source.times(), actor_kind="agent" if ref is not None else "customer")]
    return []


def _sync_variant_candidates(state: dict, proposals: list[MemoryCandidate],
                             source: TurnSource, resolver) -> list[MemoryCandidate]:
    """Keep commerce.variant_sku synced when customer picks a variant via size + color."""
    if any(c.canonical_key == "commerce.variant_sku" for c in proposals):
        return []
    turn_id = state.get("turn_id")
    proposed = {c.canonical_key: c.value for c in proposals if c.target == "profile_fact"}
    if "trait.size" not in proposed and "need.color" not in proposed:
        return []
    slots = state.get("working_slots") or {}

    def slot_val(name: str):
        for scope in ("session:self",):
            entry = slots.get(f"{scope}/{name}")
            if isinstance(entry, dict) and entry.get("value") not in (None, ""):
                return entry["value"]
        for entry in slots.values():
            if isinstance(entry, dict) and entry.get("name") == name and entry.get("value") not in (None, ""):
                return entry["value"]
        return None

    size = proposed.get("trait.size") or slot_val("size")
    color = proposed.get("need.color") or slot_val("color")
    if not (size and color):
        return []
    parent = (proposed.get("need.product_advised") or proposed.get("need.product_interest")
              or (state.get("product_focus") or {}).get("sku")
              or slot_val("product") or slot_val("sku"))
    if not isinstance(parent, str):
        return []
    parent = resolver.parent_of(parent)
    if not parent or not resolver.has_variants(parent):
        return []
    variant = resolver.resolve_variant(parent, size=str(size), color=str(color))
    if not variant:
        return []
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    return [MemoryCandidate(
        candidate_id=f"profile-{turn_id}-sync-commerce.variant_sku",
        target="profile_fact", canonical_key="commerce.variant_sku", value=variant,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=source.speech(current_customer_message(state)),
        times=source.times(), actor_kind="customer")]


def _said_lookups(state: dict, reply: str):
    """Every looked-up price the reply could have read out.

    This turn's pricing results, then the list price of a product an earlier turn of this
    call found in the catalog and the reply now quotes: the agent may advise a machine
    whose price it already has without pricing it again, and that is still the price the
    customer was told.
    """
    from ecommerce_callcenter_agent.agent.advisor import _catalog_items
    from ecommerce_callcenter_agent.agent.working import says_amount

    priced = set()
    for price, data, trace in _priced_lookups(state):
        priced.add(data.get("sku"))
        yield price, data, trace
    for item in _catalog_items(state):
        price = item.get("list_price_vnd")
        if (item["sku"] in priced or not isinstance(price, int) or isinstance(price, bool)
                or price <= 0 or says_amount(reply, price) is None):
            continue
        yield price, {"sku": item["sku"], "list_price_vnd": price}, {
            "name": "catalog.search", "args": {}}


def _priced_lookups(state: dict):
    for trace in state.get("tool_calls") or []:
        name = trace.get("name")
        if name not in {"pricing.get_quote", "pricing.quote_order"} or "result" not in trace:
            continue
        result = trace.get("result")
        if not isinstance(result, dict) or result.get("error"):
            continue
        source_trace = {"name": name, "args": _memory_tool_args(trace.get("args") or {})}
        if name == "pricing.quote_order":
            units = result.get("units")
            if not isinstance(units, list):
                continue
            for unit in units:
                if not isinstance(unit, dict):
                    continue
                price = unit.get("final_price_vnd")
                if isinstance(price, int) and not isinstance(price, bool) and price >= 0:
                    yield price, unit, source_trace
        else:
            price = result.get("final_price_vnd")
            if isinstance(price, int) and not isinstance(price, bool) and price >= 0:
                yield price, result, source_trace


def _views_for_newly_confirmed(state: dict, entities: list) -> list[_EntityView]:
    """Re-propose a value the customer confirmed in *this* turn."""
    turn_id = state.get("turn_id")
    seen = {(view.name, repr(view.value)) for view in entities}
    views = []
    for slot in (state.get("working_slots") or {}).values():
        if slot.get("status") != "confirmed" or slot.get("source_turn_id") != turn_id:
            continue
        key = (slot["name"], repr(slot["value"]))
        if key in seen:
            continue
        evidence = [item for item in slot.get("evidence") or [] if item]
        if not evidence:
            continue
        seen.add(key)
        views.append(_EntityView({
            "name": slot["name"], "value": slot["value"],
            "source_turn_id": turn_id, "source_text": evidence[-1]}))
    return views


def _call_key(tool: str, args: dict) -> tuple:
    """Identify one lookup, so the same call is not proposed twice from both sources."""
    return (tool, tuple(sorted((str(key), repr(value)) for key, value in (args or {}).items())))


def _candidate_for_trace(trace: dict, index: int, source: TurnSource,
                         turn_id: str) -> MemoryCandidate | None:
    """An event for a tool recorded in tool_calls, where only the shape says what happened."""
    name = trace.get("name")
    if not isinstance(name, str) or not name:
        return None
    data = trace.get("result")
    if "result" not in trace:
        outcome = ToolOutcome.UNKNOWN
    elif isinstance(data, dict) and data.get("error"):
        outcome = ToolOutcome.FAILED
    else:
        outcome = ToolOutcome.COMMITTED
    return candidate_from_tool_outcome(
        tool_name=name, args=_memory_tool_args(trace.get("args") or {}), outcome=outcome,
        tool_call_ref=f"{turn_id}#{index}", source=source, turn_id=turn_id)


def _candidate_for_outcome(outcome: dict, source: TurnSource,
                           turn_id: str) -> MemoryCandidate | None:
    payload = outcome.get("payload") or {}
    error = payload.get("error") or {}
    kind = error.get("kind")
    if kind == "validation":
        return None
    if payload.get("ok"):
        result = ToolOutcome.COMMITTED
    elif kind in _UNDECIDED_KINDS:
        result = ToolOutcome.UNKNOWN
    else:
        result = ToolOutcome.FAILED
    trace = outcome.get("trace") or {}
    return candidate_from_tool_outcome(
        tool_name=trace.get("name") or outcome.get("name") or "unknown",
        args=_memory_tool_args(trace.get("args") or {}), outcome=result,
        tool_call_ref=outcome.get("id") or turn_id, source=source, turn_id=turn_id)


class _EntityView:
    """Adapts a perception entity dict to the attribute access extraction expects."""

    # ``polarity`` is carried deliberately. With ``__slots__``, leaving it out does not
    # raise -- it just makes every entity look as though perception had no opinion, so
    # capture would silently fall back to reading the evidence text and the model's
    # scope-aware judgement would never be used.
    __slots__ = ("name", "value", "source_turn_id", "source_text", "polarity")

    def __init__(self, item: dict) -> None:
        self.name = item.get("name")
        self.value = item.get("value")
        self.source_turn_id = item.get("source_turn_id")
        self.source_text = item.get("source_text")
        self.polarity = item.get("polarity")


def _resolved_recall(state: dict, services: MemoryServices):
    if not services.enabled:
        return None
    identity = state.get("identity") or {}
    if identity.get("status") != "resolved" or not identity.get("customer_ref"):
        return None
    customer_ref = identity["customer_ref"]
    recall = services.recall_engine(state["call_date"])
    return customer_ref, recall


#: Tools whose success is a promise or a change the customer may ask about next time.
_ACTION_TOOLS = {"schedule.callback", "handoff.transfer", "order.create", "order.update"}
_ACTION_ARGS = ("callback_at", "order_id", "action", "new_variant_sku", "sku", "payment")


def _previous_actions(events) -> dict[str, list[dict]]:
    """What earlier calls actually did, from their tool events.

    "Hôm trước em hẹn gọi lại / đã chuyển nhân viên / đã đổi size cho chị" is what a
    returning customer asks about. The summary may not say it; the committed tool events
    do. Only the facts a person would repeat are kept: which action, when, the key ids.
    """
    out: dict[str, list[dict]] = {}
    for event in events:
        payload = event.payload or {}
        tool = payload.get("tool")
        if str(event.kind) != "tool_confirmed" or tool not in _ACTION_TOOLS:
            continue
        args = payload.get("args") or {}
        entry = {"tool": tool, "on": str(payload.get("checked_on") or event.times.occurred_at)}
        entry.update({key: args[key] for key in _ACTION_ARGS if args.get(key)})
        brief = args.get("brief") if isinstance(args.get("brief"), dict) else {}
        if brief.get("escalation_reason"):
            entry["reason"] = str(brief["escalation_reason"])[:160]
        if args.get("note"):
            entry["note"] = str(args["note"])[:160]
        actions = out.setdefault(event.episode_id, [])
        if entry not in actions:
            actions.append(entry)
    return {key: value[-4:] for key, value in out.items()}


def _previous_basket(episodes, events) -> dict | None:
    """Use the last disclosed, still-open basket in the recalled episodes."""
    by_episode: dict[str, list] = {}
    for event in events:
        by_episode.setdefault(event.episode_id, []).append(event)
    for episode in episodes:
        for event in sorted(by_episode.get(episode.episode_id, []), key=lambda e: e.seq, reverse=True):
            if event.kind is EventKind.TOOL_CONFIRMED and event.payload.get("tool") == "order.create":
                return None
            if event.kind is EventKind.QUOTE_ISSUED and isinstance(event.payload.get("basket"), dict):
                return event.payload["basket"]
    return None


def recall_episodic_patch(state: dict, services: MemoryServices) -> dict | None:
    """Load an episodic snapshot once per (session, resolved customer) scope."""
    resolved = _resolved_recall(state, services)
    if resolved is None:
        return None
    customer_ref, recall = resolved
    episodes = recall.recent_episodes(customer_ref)
    try:
        events = services.store.load_events(tuple(episode.episode_id for episode in episodes)) if episodes else ()
    except Exception:  # noqa: BLE001 - recall degrades to no events, never fails the turn
        events = ()
    actions = _previous_actions(events)
    basket = _previous_basket(episodes, events)
    return {
        "items": [{
            "session_id": episode.business_session_ref,
            "date": episode.call_date.isoformat(),
            "channel": episode.channel,
            "summary": episode.summary_text or "",
            "summary_state": str(episode.summary_state),
            "outcome": str(episode.outcome) if episode.outcome else None,
            "actions": actions.get(episode.episode_id, []),
        } for episode in episodes],
        "sources": [episode.business_session_ref for episode in episodes],
        **({"previous_basket": basket} if basket is not None else {}),
        "snapshot_scope": {"session_id": state["session_id"],
                           "customer_ref": customer_ref},
    }


def recall_profile_patch(state: dict, services: MemoryServices) -> dict | None:
    """Refresh the profile and dated commerce snapshot for the current user turn."""
    resolved = _resolved_recall(state, services)
    if resolved is None:
        return None
    customer_ref, recall = resolved
    view = recall.profile_view(customer_ref)
    quotes_history = [{
        "sku": quote.variant_sku or quote.sku,
        "base_sku": quote.sku,
        "variant_sku": quote.variant_sku,
        "price_quoted_vnd": quote.price_quoted_vnd,
        "promo_code": quote.promo_code,
        "promo_still_active": None,
        "quoted_on": quote.quoted_on.isoformat(),
        "is_current_price": False,
    } for quote in services.store.load_quotes(customer_ref)]
    stale_warnings = list(view.stale_warnings)
    return {
        "profile": {
            "data": {
                fact.btc_export_key: {
                    "value": fact.value, "status": fact.status,
                    "confirmation": str(fact.confirmation_status),
                    "source": fact.source_ref,
                } for fact in view.facts
            },
            "customer_ref": customer_ref,
            "version": len(view.facts),
            "must_not_ask": list(view.must_not_ask),
            "stale_warnings": stale_warnings,
            "open_questions": list(view.open_questions),
        },
        "commerce": {
            "quotes_history": quotes_history,
            "orders": [{
                "order_id": ref.external_id,
                "variant_sku": ref.variant_sku or "",
                "status": ref.lifecycle_state or str(ref.result_state),
            } for ref in services.store.load_commerce_refs(customer_ref)
                if ref.ref_kind == "order"],
            "journeys": [{
                "need_scope": journey.need_scope,
                "status": str(journey.status),
                "pending_action": journey.pending_action,
                "blocker": journey.blocker,
                "episodes": len(journey.episode_ids),
                "last_activity_at": journey.last_activity_at.isoformat(),
                "is_stale": recall.journey_is_stale(journey),
            } for journey in recall.open_journeys(customer_ref)],
        },
    }


def recall_patch(state: dict, services: MemoryServices) -> dict | None:
    """Compatibility helper returning every memory branch available to the state."""
    profile = recall_profile_patch(state, services)
    episodic = recall_episodic_patch(state, services)
    if profile is None or episodic is None:
        return None
    return {**profile, "episodic": episodic}


#: Entities the rules read straight from the customer's words. When the rules found one of
#: these in a turn, the model's reading of the same name in that turn is not added to it.
HARD_ENTITIES = frozenset({
    "phone_ref", "zalo_id_ref", "fb_id_ref", "budget_vnd", "price_vnd", "qty", "size", "color",
    "payment", "callback_at", "callback_date", "order_id"})


def merge_extraction(rules: PerceptionResult, llm: PerceptionResult) -> PerceptionResult:
    """The rules win on hard entities; the model adds the soft ones (design 6.9a).

    The model's entities already passed ``_checked_result`` (verbatim evidence, polarity), so
    nothing is re-checked here. The intent is the model's, the uncertainties are both sides'.
    """
    held = {(e.name, e.source_turn_id) for e in rules.entities if e.name in HARD_ENTITIES}
    seen = {(e.name, e.value, e.source_text) for e in rules.entities}
    merged = list(rules.entities)
    for entity in llm.entities:
        key = (entity.name, entity.value, entity.source_text)
        if key in seen:
            continue
        if entity.name in HARD_ENTITIES and (entity.name, entity.source_turn_id) in held:
            continue
        merged.append(entity)
        seen.add(key)
    return PerceptionResult(
        intent=llm.intent, entities=merged,
        uncertainties=list(dict.fromkeys([*rules.uncertainties, *llm.uncertainties])))


def remember_turn(state: dict, services: MemoryServices) -> dict:
    """Persist what this turn produced; return the state patch, never an exception."""
    if not services.enabled:
        return {}
    try:
        return _remember(state, services)
    except Exception as error:  # noqa: BLE001 - a memory fault must not fail a turn
        services.last_error = f"{type(error).__name__}: {error}"
        # A swallowed failure here once silently dropped every fact said before a chat
        # customer was identified. Name it (type and location only, no values).
        frame = error.__traceback__
        while frame is not None and frame.tb_next is not None:
            frame = frame.tb_next
        _log.warning("memory write failed: %s at %s:%s", type(error).__name__,
                     frame.tb_frame.f_code.co_name if frame else "?",
                     frame.tb_lineno if frame else "?")
        return {"profile_update": {
            "patch": {"error": type(error).__name__},
            "source_turn_id": state["turn_id"], "status": "failed"}}


def _remember(state: dict, services: MemoryServices) -> dict:
    """Defer sourced candidates until a speaker is resolved; then replay them."""
    subject = subject_from_state(state)
    source = turn_source(state, services)
    # Traced before the candidates are built, so a turn that produces none still says
    # what it had to work with. "No candidates" and "candidates that were all refused"
    # are different bugs, and the return below used to make them look the same.
    capture_trace.trace_perception(state)
    capture_trace.trace_working(state)
    # Computed from the unfiltered entities, because candidates_for_turn has already
    # dropped the contested ones by the time it returns -- so the fact that there *was*
    # a conflict has to be read before the filtering, or it is lost with them.
    contested = ambiguous_keys(candidates_from_entities(
        [_EntityView(item) for item in (state.get("perception") or {}).get("entities", [])],
        source, turn_id=state["turn_id"]))
    current = candidates_for_turn(state, source)
    capture_trace.trace_candidates(state, current)
    if contested:
        capture_trace.record("ambiguous", turn_id=state.get("turn_id"),
                             canonical_keys=list(contested))
    deferred = list(state.get("deferred_candidates") or [])
    known = {item.get("candidate_id") for item in deferred}
    if not subject.is_resolved:
        additions = []
        for candidate in current:
            if candidate.candidate_id in known:
                continue
            additions.append(candidate.model_dump(mode="json"))
            known.add(candidate.candidate_id)
        return {"deferred_candidates": [*deferred, *additions]} if additions else {}

    candidates = [MemoryCandidate.model_validate(item) for item in deferred]
    known = {candidate.candidate_id for candidate in candidates}
    for candidate in current:
        if candidate.candidate_id not in known:
            candidates.append(candidate)
            known.add(candidate.candidate_id)
    if not candidates:
        return _patch_from(TurnWriteResult(()), state, contested)
    engine = services.write_engine(state["call_date"])
    episode = _ensure_episode(state, subject, engine)
    result = engine.write_turn(candidates=candidates, subject=subject, source=source,
                               episode=episode)
    capture_trace.trace_outcomes(state, result)
    if episode is not None:
        link_journey(state, engine, episode)
    patch = _patch_from(result, state, contested)
    if deferred:
        patch["deferred_candidates"] = []
    return patch


def _ensure_episode(state: dict, subject: SessionSubject, engine: WriteEngine):
    """Open this session's episode if it is not open yet."""
    existing = engine.episodes.current_episode(state["session_id"])
    if existing is not None:
        return existing
    episode, _ = engine.episodes.open(
        episode_id=f"ep-{state['session_id']}", customer_ref=subject.customer_ref,
        business_session_ref=state["session_id"], channel=state["channel"],
        operation_id=f"open|{state['session_id']}")
    return episode


#: What to ask, per reason the write was put off. The agent reads ``question`` and
#: asks it, so a reason code here reaches the customer verbatim -- which is what used
#: to happen, and why a deferred change of mind was never resolved into a write.
_DEFERRAL_QUESTIONS = {
    "conflict_with_confirmed":
        "Khách đã đổi ý so với lựa chọn đã chốt trước đó. Xác nhận lại lựa chọn mới?",
    "unverified_subject":
        "Chưa xác minh được khách. Xác nhận lại thông tin định danh?",
    "needs_confirmation":
        "Thông tin này cần khách xác nhận trước khi lưu. Xác nhận lại?",
}

#: Deliberately not the reason code: an unmapped reason must still produce a sentence
#: a customer can answer, because the fallback is what a new reason code lands on.
_DEFAULT_DEFERRAL_QUESTION = "Cần xác nhận lại thông tin này với khách?"


def _question_for(reason_code: str | None) -> str:
    """A question the agent can actually ask, for a write that was put off."""
    return _DEFERRAL_QUESTIONS.get(reason_code or "", _DEFAULT_DEFERRAL_QUESTION)


def _ambiguity_items(contested: Iterable[str], state: dict) -> list[dict]:
    """Open questions for keys this turn asserted two values for.

    Dropping both is the right write and the wrong ending: it would be a second silent
    loss, which is the failure this whole investigation started from. The customer is
    the only one who can say which value they meant, so the agent is given something to
    ask.
    """
    return [{
        "id": f"ambiguous-{state['turn_id']}-{key}",
        "kind": "memory_ambiguous",
        "subject_ref": (state.get("identity") or {}).get("customer_ref") or "unverified",
        "question": _AMBIGUOUS_CHOICE_QUESTION,
        "proposed_value": None,
        "source_turn_id": state["turn_id"],
    } for key in contested]


_AMBIGUOUS_CHOICE_QUESTION = (
    "Khách nêu hai giá trị khác nhau trong cùng một lượt. Hỏi lại khách chốt giá trị nào?"
)


def _patch_from(result: TurnWriteResult, state: dict,
                contested: Iterable[str] = ()) -> dict:
    """Carry deferred candidates into pending_items and clear a settled update."""
    patch: dict[str, Any] = {}
    deferred = _ambiguity_items(contested, state) + [{
        "id": outcome.candidate_id,
        "kind": "memory_deferred",
        "subject_ref": outcome.admission.customer_ref or "unverified",
        "question": _question_for(outcome.reason_code),
        "proposed_value": None,
        "source_turn_id": state["turn_id"],
    } for outcome in result.deferred]
    existing = list(state.get("pending_items") or [])
    known = {item["id"] for item in existing}
    additions = [item for item in deferred if item["id"] not in known]
    if additions:
        patch["pending_items"] = existing + additions
    if state.get("profile_update") and result.receipts:
        patch["profile_update"] = None
    return patch


@dataclass(frozen=True)
class ErasureResult:
    """What an erasure removed, and what it could not reach."""

    customer_ref: str
    sessions: tuple[str, ...]
    before: dict[str, int]
    after: dict[str, int]
    unreachable: tuple[str, ...]

    @property
    def store_is_clear(self) -> bool:
        """Whether every count this store can see reached zero."""
        return all(count == 0 for count in self.after.values())


UNREACHABLE_COPIES: tuple[str, ...] = (
    "sqlite WAL frames not yet checkpointed",
    "database backups",
    "exported evaluation traces and logs",
    "LangGraph checkpoints in other processes",
    "the CRM seed, which can re-introduce an erased customer",
)


def erase_customer(state: dict, services: MemoryServices, *, customer_ref: str,
                   reason: str, trust_by_session: dict | None = None) -> ErasureResult:
    """Erase a customer from memory and from the working state this process holds."""
    if not services.enabled:
        return ErasureResult(customer_ref, (), {}, {}, UNREACHABLE_COPIES)
    sessions = services.store.sessions_for(customer_ref)
    before = services.store.erasure_report(customer_ref)
    services.store.erase_customer(customer_ref, reason)
    unreachable = UNREACHABLE_COPIES
    for session in sessions:
        (trust_by_session or {}).pop(session, None)
    return ErasureResult(customer_ref, sessions, before,
                         services.store.erasure_report(customer_ref),
                         unreachable)


def close_session(state: dict, services: MemoryServices, *,
                  summary_text: str | None = None,
                  outcome: EpisodeOutcome | None = None,
                  close_mode: CloseMode = CloseMode.EXPLICIT,
                  identity_status_final: str | None = None,
                  candidate_count: int = 0) -> None:
    """Close this session's episode, or record it as orphaned."""
    if not services.enabled:
        return
    engine = services.write_engine(state["call_date"])
    episode = engine.episodes.current_episode(state["session_id"])
    if episode is None:
        status = identity_status_final or (
            (state.get("identity") or {}).get("status") or "unresolved")
        if status == "resolved":
            return
        engine.episodes.record_orphan(
            business_session_ref=state["session_id"], channel=state["channel"],
            identity_status_final=_known_status(status),
            candidate_count=candidate_count,
            turn_count=len(state.get("messages") or []))
        return
    if summary_text is None or outcome is None:
        # Nobody that closes a session supplies these, so without this the episode closes
        # with no summary and the journey never advances (design W2).
        from ecommerce_callcenter_agent.memory.episode_summary import summarize_session
        try:
            built = summarize_session(state)
        except Exception:   # W2 must never be the reason a session fails to close
            built = None
        if built is not None:
            summary_text = summary_text if summary_text is not None else built.text
            outcome = outcome if outcome is not None else built.outcome
    engine.episodes.close(
        episode=episode, close_mode=close_mode,
        operation_id=f"close|{state['session_id']}",
        summary_text=summary_text, outcome=outcome,
        unresolved_items=tuple(
            item["question"] for item in (state.get("pending_items") or [])))
    _advance_journey_on_outcome(state, engine, episode, outcome)


def _advance_journey_on_outcome(state: dict, engine: WriteEngine, episode,
                                outcome: EpisodeOutcome | None) -> None:
    """Move this episode's journey as far as the recorded outcome actually proves."""
    status = _OUTCOME_STATUS.get(str(outcome)) if outcome is not None else None
    if status is None:
        return
    journey = next((j for j in engine.episodes.open_journeys(
        episode.customer_ref, limit=_JOURNEY_WINDOW)
        if episode.episode_id in j.episode_ids), None)
    if journey is None or journey.status == status:
        return
    engine.episodes.advance_journey(
        journey=journey, status=status,
        operation_id=f"journey-outcome|{journey.journey_id}|{episode.episode_id}",
        transition_source=f"episode_outcome:{episode.episode_id}:{outcome}",
        pending_action=_PENDING_ACTION.get(str(outcome)))


_PENDING_ACTION = {
    "hen_goi_lai": "Khách đang cân nhắc; tiếp nối từ lần tư vấn trước.",
    "chot_don": "Đơn chưa được xác nhận bằng công cụ; đối soát trước khi khẳng định.",
}
