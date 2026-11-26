"""The read path: what memory offers a turn, and the briefs built from it."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Literal

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.episode import EpisodeService
from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, Episode, Journey, LifecycleStatus, ProfileFact,
)
from ecommerce_callcenter_agent.memory.store import MemoryStore, ProfileQuery

FactStatus = Literal["usable", "stale", "disputed"]
BRIEF_EPISODE_LIMIT = 3
BRIEF_JOURNEY_LIMIT = 2


@dataclass(frozen=True)
class RecalledFact:
    """One fact offered to a turn, with the label the projection needs."""

    fact_id: str
    canonical_key: str
    btc_export_key: str
    value: object
    status: FactStatus
    source_ref: str | None
    valid_until: date | None
    confirmation_status: ConfirmationStatus
    #: Where the value came from: the customer's words, a tool result, the CRM. A size or
    #: colour a tool returned for a variant the agent picked is not the customer's choice.
    source_kind: str | None = None

    @property
    def is_usable(self) -> bool:
        return self.status == "usable"


@dataclass(frozen=True)
class ProfileView:
    """Every fact memory holds for a customer, labelled rather than filtered."""

    facts: tuple[RecalledFact, ...]

    def by_status(self, status: FactStatus) -> tuple[RecalledFact, ...]:
        return tuple(fact for fact in self.facts if fact.status == status)

    @property
    def usable(self) -> tuple[RecalledFact, ...]:
        return self.by_status("usable")

    def value_of(self, btc_export_key: str) -> object | None:
        """The usable value for a slot, or None."""
        for fact in self.facts:
            if fact.btc_export_key == btc_export_key and fact.is_usable:
                return fact.value
        return None

    @property
    def must_not_ask(self) -> tuple[str, ...]:
        """Slots the agent must not ask openly about, stale ones included."""
        return tuple(dict.fromkeys(
            fact.btc_export_key for fact in self.facts if fact.status != "disputed"))

    @property
    def stale_warnings(self) -> tuple[str, ...]:
        return tuple(f"{fact.btc_export_key} cần xác nhận lại"
                     for fact in self.by_status("stale"))

    @property
    def open_questions(self) -> tuple[str, ...]:
        return tuple(f"{fact.btc_export_key} khách đã phủ nhận, cần hỏi lại"
                     for fact in self.by_status("disputed"))


class RecallEngine:
    """Reads memory for one verified customer and projects it into the graded shapes."""

    def __init__(self, store: MemoryStore, clock: BusinessClock) -> None:
        self._store = store
        self._clock = clock
        self._episodes = EpisodeService(store, clock)


    def profile_view(self, customer_ref: str) -> ProfileView:
        """Load and label every fact for this customer."""
        rows = self._store.load_profile(ProfileQuery(
            customer_ref=customer_ref, call_date=self._clock.call_date))
        return ProfileView(tuple(self._label(fact) for fact in rows))

    def _label(self, fact: ProfileFact) -> RecalledFact:
        return RecalledFact(
            fact_id=fact.fact_id, canonical_key=fact.canonical_key,
            btc_export_key=fact.btc_export_key, value=fact.value,
            status=self._status_of(fact),
            source_ref=fact.provenance.source_turn_ref or fact.provenance.source_session_ref,
            valid_until=fact.valid_until,
            confirmation_status=fact.confirmation_status,
            source_kind=str(getattr(fact.provenance.source_kind, "value",
                                    fact.provenance.source_kind)))

    def _status_of(self, fact: ProfileFact) -> FactStatus:
        """Classify against the business date, in this order."""
        if fact.confirmation_status is ConfirmationStatus.DISPUTED:
            return "disputed"
        if fact.lifecycle_status is LifecycleStatus.STALE:
            return "stale"
        return "usable" if fact.is_fresh_at(self._clock.call_date) else "stale"

    def quoted_facts(self, customer_ref: str) -> tuple[RecalledFact, ...]:
        """What commerce told or recorded for this customer before, in the shape the manifest uses."""
        facts: list[RecalledFact] = []
        seen: set[tuple[str, object]] = set()

        def emit(fact_id: str, key: str, canonical: str, value: object, source_ref: str) -> None:
            if value in (None, ""):
                return
            sig = (key, value)
            if sig in seen:
                return
            seen.add(sig)
            facts.append(RecalledFact(
                fact_id=fact_id,
                canonical_key=canonical, btc_export_key=key, value=value,
                status="usable", source_ref=source_ref,
                valid_until=None,
                confirmation_status=ConfirmationStatus.STATED))

        for quote in self._store.load_quotes(customer_ref):
            for key, canonical, value in (
                ("product_advised", "need.product_advised", quote.sku),
                ("price_quoted_vnd", "quote.price_quoted_vnd", quote.price_quoted_vnd),
                ("promo_code", "quote.promo_code", quote.promo_code),
                ("variant_sku", "commerce.variant_sku", quote.variant_sku),
            ):
                emit(f"{quote.quote_id}:{key}", key, canonical, value, quote.episode_id)
        for ref in self._store.load_commerce_refs(customer_ref):
            if ref.ref_kind == "order":
                emit(f"{ref.ref_id}:order_id", "order_id", "commerce.order_id",
                     ref.external_id, ref.source_episode_id)
                if ref.variant_sku:
                    emit(f"{ref.ref_id}:variant_sku", "variant_sku", "commerce.variant_sku",
                         ref.variant_sku, ref.source_episode_id)
        return tuple(facts)

    def recent_episodes(self, customer_ref: str,
                        limit: int = BRIEF_EPISODE_LIMIT) -> tuple[Episode, ...]:
        """The episode window the brief reads, newest first."""
        return self._episodes.recent_episodes(customer_ref, limit=limit)

    def open_journeys(self, customer_ref: str,
                      limit: int = BRIEF_JOURNEY_LIMIT) -> tuple[Journey, ...]:
        return self._episodes.open_journeys(customer_ref, limit=limit)

    def journey_is_stale(self, journey: Journey) -> bool:
        """Has this need gone quiet long enough to need re-confirming?"""
        return self._episodes.is_cold(journey)

    def freshness_audit(self, customer_ref: str) -> tuple[dict, ...]:
        """Rows whose stored lifecycle disagrees with what the business date implies."""
        findings = []
        for fact in self._store.load_profile(ProfileQuery(
                customer_ref=customer_ref, call_date=self._clock.call_date,
                include_lifecycle=frozenset({LifecycleStatus.ACTIVE,
                                             LifecycleStatus.STALE}))):
            implied = ("stale" if not fact.is_fresh_at(self._clock.call_date)
                       else "active")
            if str(fact.lifecycle_status) != implied:
                findings.append({
                    "fact_id": fact.fact_id,
                    "canonical_key": fact.canonical_key,
                    "stored_lifecycle": str(fact.lifecycle_status),
                    "implied_by_call_date": implied,
                    "valid_until": fact.valid_until.isoformat()
                    if fact.valid_until else None,
                })
        return tuple(findings)

    def manifest_for(self, view: ProfileView,
                     slots: Iterable[str] | None = None) -> tuple[RecalledFact, ...]:
        """The facts a turn actually used, which is what facts_used is projected from."""
        if slots is None:
            return view.usable
        wanted = set(slots)
        return tuple(fact for fact in view.usable if fact.btc_export_key in wanted)


    def call_brief(self, *, customer_ref: str, customer_phone: str,
                   customer_name: str | None = None,
                   started_at_ns: int | None = None,
                   suggested_opening: str | None = None,
                   suggested_next_action: str | None = None,
                   precomputed_parts: tuple[str, ...] | None = None,
                   check_freshness: bool = True,
                   freshness_checker=None) -> dict:
        """Build the call brief, with live freshness checks included in ``latency_ms``."""
        started = started_at_ns if started_at_ns is not None else time.perf_counter_ns()
        view = self.profile_view(customer_ref)
        episodes = self._episodes.recent_episodes(customer_ref, limit=BRIEF_EPISODE_LIMIT)
        journeys = self._episodes.open_journeys(customer_ref, limit=BRIEF_JOURNEY_LIMIT)
        quotes = self._store.load_quotes(customer_ref)
        refs = self._store.load_commerce_refs(customer_ref)
        sessions = self._store.count_prior_sessions(customer_ref)
        products_advised = [_quote_entry(quote) for quote in quotes]
        stale_warnings = list(view.stale_warnings)
        if check_freshness and products_advised:
            if freshness_checker is None:
                from ecommerce_callcenter_agent.memory.freshness import check_products_freshness
                freshness_checker = check_products_freshness
            fresh_warnings = freshness_checker(
                products_advised,
                call_date=self._clock.call_date.isoformat(),
                customer_phone=customer_phone,
            )
            for warning in fresh_warnings:
                if warning not in stale_warnings:
                    stale_warnings.append(warning)
        if precomputed_parts is None:
            parts: list[str] = []
            if episodes:
                parts.append("episodic_summary")
            if view.facts:
                parts.append("profile_facts")
            resolved_precomputed = parts
        else:
            resolved_precomputed = list(precomputed_parts)
        brief = {
            "customer_phone": customer_phone,
            "customer_name": customer_name,
            "honorific": view.value_of("honorific"),
            "is_returning": sessions > 0,
            "n_previous_sessions": sessions,
            "last_session": _last_session(episodes),
            "profile_facts": {fact.btc_export_key: {
                "value": fact.value, "status": fact.status,
                "source": fact.source_ref,
                "confirmation": str(fact.confirmation_status),
                "source_kind": fact.source_kind,
            } for fact in view.facts},
            "products_advised": products_advised,
            "orders": [{"order_id": ref.external_id, "variant_sku": ref.variant_sku or "",
                        "status": ref.lifecycle_state or str(ref.result_state)}
                       for ref in refs if ref.ref_kind == "order"],
            "open_blockers": _blockers(journeys),
            "open_questions": list(view.open_questions),
            "must_not_ask": list(view.must_not_ask),
            "stale_warnings": stale_warnings,
            # The earlier calls this brief draws on; a transfer carries them as provenance.
            "history_refs": [episode.business_session_ref for episode in episodes],
            "suggested_opening": suggested_opening or self._opening(view, episodes),
            "generated_at": _timestamp(self._clock),
            "precomputed_parts": resolved_precomputed,
        }
        if suggested_next_action or journeys:
            brief["suggested_next_action"] = (
                suggested_next_action or _next_action(journeys))
        brief["latency_ms"] = max(0, (time.perf_counter_ns() - started) // 1_000_000)
        return brief

    def handoff_brief(self, *, customer_ref: str, customer_phone: str,
                      escalation_reason: str, conversation_summary: str,
                      next_action: str, customer_name: str | None = None,
                      escalation_reason_detail: str | None = None,
                      channel: str | None = None,
                      open_questions: tuple[str, ...] = (),
                      sentiment: str | None = None) -> dict:
        """Build the handoff brief from what is already committed."""
        view = self.profile_view(customer_ref)
        quotes = self._store.load_quotes(customer_ref)
        latest = quotes[0] if quotes else None
        return {
            "customer_phone": customer_phone,
            "customer_name": customer_name,
            "customer_id": customer_ref,
            **({"channel": channel} if channel else {}),
            "escalation_reason": escalation_reason,
            **({"escalation_reason_detail": escalation_reason_detail}
               if escalation_reason_detail else {}),
            "conversation_summary": conversation_summary,
            "product_advised": (latest.variant_sku or latest.sku) if latest else None,
            "price_quoted_vnd": latest.price_quoted_vnd if latest else None,
            "promo_code": latest.promo_code if latest else None,
            "facts_confirmed": {
                fact.btc_export_key: fact.value for fact in view.facts
                if fact.confirmation_status is ConfirmationStatus.CONFIRMED
                and fact.status != "disputed"},
            "open_questions": list(open_questions) + list(view.open_questions),
            **({"sentiment": sentiment} if sentiment else {}),
            "next_action": next_action,
            "history_refs": [episode.business_session_ref for episode
                             in self._episodes.recent_episodes(customer_ref, limit=10)],
            "generated_at": _timestamp(self._clock),
        }


    def _opening(self, view: ProfileView, episodes: tuple[Episode, ...]) -> str:
        """A continuity line assembled from facts, not written by a model."""
        honorific = view.value_of("honorific") or "anh/chị"
        if not episodes:
            return f"Dạ em xin nghe, {honorific} cần em tư vấn gì ạ?"
        last = episodes[0]
        days = self._clock.days_since(last.call_date)
        when = "hôm nay" if days <= 0 else f"{days} ngày trước"
        product = view.value_of("product_advised")
        if product:
            return (f"Dạ em nhận ra số của {honorific}. Lần trước ({when}) mình đã trao đổi "
                    f"về {product}, {honorific} muốn tiếp tục không ạ?")
        return (f"Dạ em nhận ra số của {honorific}. Mình có trao đổi {when}, "
                f"{honorific} cần em hỗ trợ tiếp phần nào ạ?")


def _timestamp(clock: BusinessClock) -> str:
    """An RFC 3339 timestamp, which is what format: date-time asks for."""
    moment = clock.recorded_at()
    if isinstance(moment, datetime):
        return moment.isoformat()
    return str(moment)


def _last_session(episodes: tuple[Episode, ...]) -> dict | None:
    """The most recent episode, or None for a first-time caller."""
    if not episodes:
        return None
    last = episodes[0]
    return {
        "session_id": last.business_session_ref,
        "date": last.call_date.isoformat(),
        "channel": last.channel,
        "summary": last.summary_text or "",
        **({"outcome": str(last.outcome)} if last.outcome else {}),
    }


def _quote_entry(quote) -> dict:
    """One advised product."""
    return {
        "sku": quote.variant_sku or quote.sku,
        "price_quoted_vnd": quote.price_quoted_vnd,
        "promo_code": quote.promo_code,
        "promo_still_active": None,
        "quoted_on": quote.quoted_on.isoformat(),
    }


def _blockers(journeys: tuple[Journey, ...]) -> list[str]:
    blockers = []
    for journey in journeys:
        if journey.blocker:
            label = journey.blocker.get("label") or journey.blocker.get("key")
            if label:
                blockers.append(str(label))
    return blockers


def _next_action(journeys: tuple[Journey, ...]) -> str:
    for journey in journeys:
        if journey.pending_action:
            return journey.pending_action
    return "xác nhận lại nhu cầu hiện tại của khách"
