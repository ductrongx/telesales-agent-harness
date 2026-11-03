"""The read path: what memory offers a turn, and the briefs built from it.

Freshness is classified **here**, not filtered in SQL, and that is the defect this module
exists to prevent. A query that dropped expired rows would also drop the only rows
``stale_warnings`` and ``must_not_ask`` can be built from: the brief needs to know that an
address was confirmed eight months ago in order to say "still Cầu Giấy, anh?" instead of
asking from scratch. So selection is by lifecycle and permission, and every row comes back
labelled.

Three states, not two, because a fact can be wrong in two different ways:

* **usable** — active, fresh, not denied. The agent may act on it.
* **stale** — past its validity window. Known, but needs re-confirming, and it still belongs
  in ``must_not_ask``: asking openly about something the customer already told us is the
  exact failure ``repeat_question_rate`` counts, whether or not the value has aged.
* **disputed** — the customer denied it without replacing it. Using it contradicts them;
  hiding it invites the same question again as if nothing had been said. So it is surfaced as
  an open question rather than as a value.

No model runs on this path. ``suggested_opening`` is assembled from the facts because the
opening's job is to confirm continuity, which is a lookup; and because the brief has a 5s
end-to-end budget that a model call on the hot path spends most of. A caller that wants
model-written prose passes it in.

Nothing here reads a phone number out of memory, because memory never stores one. Both brief
schemas require a raw ``customer_phone`` — the handoff one with a ``^0[0-9]{9}$`` pattern that
a mask token cannot satisfy — so the caller supplies it from the trusted CRM region. That is
the documented boundary between what memory keeps and what the host holds.
"""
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
from ecommerce_callcenter_agent.memory.store import EpisodeQuery, MemoryStore, ProfileQuery

FactStatus = Literal["usable", "stale", "disputed"]

#: Episodes the brief looks back over. Three, decided in the design's question log; the
#: fourth adds length to a prompt that an agent reads in a few seconds.
BRIEF_EPISODE_LIMIT = 3

#: Open journeys the brief carries. Two, per §6.4.
BRIEF_JOURNEY_LIMIT = 2


@dataclass(frozen=True)
class RecalledFact:
    """One fact offered to a turn, with the label the projection needs.

    The manifest entry the design asks Pipeline C to record: which item, under which names,
    with which value, from where, and in what state. Built by code so that ``facts_used`` is
    a record of what was actually offered rather than a model's claim about it.
    """

    fact_id: str
    canonical_key: str
    btc_export_key: str
    value: object
    status: FactStatus
    source_ref: str | None
    valid_until: date | None
    confirmation_status: ConfirmationStatus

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
        """The usable value for a slot, or ``None``.

        Only a usable fact answers. A stale or disputed value returned here would be acted on
        by the caller, which is the one thing the three-way label exists to prevent.
        """
        for fact in self.facts:
            if fact.btc_export_key == btc_export_key and fact.is_usable:
                return fact.value
        return None

    @property
    def must_not_ask(self) -> tuple[str, ...]:
        """Slots the agent must not ask openly about, stale ones included.

        A stale value is still something the customer told us. Asking "phòng chị bao nhiêu
        mét vuông?" after they said 22 last month is the redundant open question the grader
        counts, and the right move is a confirming question — which is what the stale label is
        for. A disputed slot is excluded: the customer denied it, so asking again is correct.
        """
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

    # ------------------------------------------------------------------ profile

    def profile_view(self, customer_ref: str) -> ProfileView:
        """Load and label every fact for this customer.

        ``include_lifecycle`` keeps its default of active and stale. Superseded and deleted
        rows are history and are never part of a current answer; the store refuses to include
        deleted ones at all.
        """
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
            confirmation_status=fact.confirmation_status)

    def _status_of(self, fact: ProfileFact) -> FactStatus:
        """Classify against the business date, in this order.

        Denial is checked first. A fact the customer denied is not made usable by being
        recent, and a disputed-and-expired fact is still, first of all, denied.
        """
        if fact.confirmation_status is ConfirmationStatus.DISPUTED:
            return "disputed"
        if fact.lifecycle_status is LifecycleStatus.STALE:
            return "stale"
        return "usable" if fact.is_fresh_at(self._clock.call_date) else "stale"

    def quoted_facts(self, customer_ref: str) -> tuple[RecalledFact, ...]:
        """What commerce told this customer before, in the shape the manifest uses.

        ``price_quoted_vnd``, ``promo_code`` and ``variant_sku`` are graded carry-over slots
        and none of them is a profile fact: a price is true of a moment, not of a person. They
        live in ``quote_history``, so ``profile_view`` cannot see them -- and the evaluation
        adapter read only ``profile_view``, which is why a stored quote could never reach
        ``facts_used`` however faithfully the agent repeated it.

        ``status`` is ``usable`` because the row records what was said on a date that has
        already happened; whether the *price* still applies is a different question, answered
        by the quote snapshot in working memory. A fact may be usable as history and wrong as
        an offer, and conflating the two is what the separation exists to prevent.
        """
        facts: list[RecalledFact] = []
        for quote in self._store.load_quotes(customer_ref):
            for key, canonical, value in (
                ("price_quoted_vnd", "quote.price_quoted_vnd", quote.price_quoted_vnd),
                ("promo_code", "quote.promo_code", quote.promo_code),
                ("variant_sku", "commerce.variant_sku", quote.variant_sku),
            ):
                if value in (None, ""):
                    continue
                facts.append(RecalledFact(
                    fact_id=f"{quote.quote_id}:{key}",
                    canonical_key=canonical, btc_export_key=key, value=value,
                    status="usable", source_ref=quote.episode_id,
                    valid_until=None,
                    confirmation_status=ConfirmationStatus.STATED))
        return tuple(facts)

    def recent_episodes(self, customer_ref: str,
                        limit: int = BRIEF_EPISODE_LIMIT) -> tuple[Episode, ...]:
        """The episode window the brief reads, newest first."""
        return self._episodes.recent_episodes(customer_ref, limit=limit)

    def open_journeys(self, customer_ref: str,
                      limit: int = BRIEF_JOURNEY_LIMIT) -> tuple[Journey, ...]:
        return self._episodes.open_journeys(customer_ref, limit=limit)

    def journey_is_stale(self, journey: Journey) -> bool:
        """Has this need gone quiet long enough to need re-confirming?

        Answered at read time against the business date, like every other staleness question
        here, so a replayed scenario gives the same answer whatever today is.
        """
        return self._episodes.is_cold(journey)

    def freshness_audit(self, customer_ref: str) -> tuple[dict, ...]:
        """Rows whose stored lifecycle disagrees with what the business date implies.

        Read-only, and it exists because of an honest gap: ``lifecycle_status`` can be
        ``stale`` but nothing in this system ever sets it. Freshness is decided at read time
        against ``call_date``, which is what makes a replayed scenario reproducible, so the
        stored flag is redundant for reading and is reserved for the consolidation pipeline
        that is deliberately off during evaluation.

        That leaves a column that looks authoritative and is not. This method is how the gap
        stays visible: it reports which rows a consolidation pass *would* mark, without
        marking them. Rewriting them here would change what a brief says depending on whether
        an audit had run, which is the one thing read-time classification prevents.
        """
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
        """The facts a turn actually used, which is what ``facts_used`` is projected from.

        ``slots`` is what the turn consumed, named by export key. Passing ``None`` claims
        every usable fact was used, which is convenient for a first integration and wrong as
        a habit: the metric is about facts used *meaningfully*, and a brief that lists
        everything claims credit for carrying over a value it never mentioned.
        """
        if slots is None:
            return view.usable
        wanted = set(slots)
        return tuple(fact for fact in view.usable if fact.btc_export_key in wanted)

    # ------------------------------------------------------------------ briefs

    def call_brief(self, *, customer_ref: str, customer_phone: str,
                   customer_name: str | None = None,
                   started_at_ns: int | None = None,
                   suggested_opening: str | None = None,
                   suggested_next_action: str | None = None,
                   precomputed_parts: tuple[str, ...] = ()) -> dict:
        """Build the call brief, with its latency measured rather than reported.

        ``latency_ms`` is counted from the identification event the caller timed, not from
        the start of this function: the budget the design sets is end-to-end from recognising
        the phone number, and measuring only this call would report a number that always
        passes.
        """
        started = started_at_ns if started_at_ns is not None else time.perf_counter_ns()
        view = self.profile_view(customer_ref)
        episodes = self._episodes.recent_episodes(customer_ref, limit=BRIEF_EPISODE_LIMIT)
        journeys = self._episodes.open_journeys(customer_ref, limit=BRIEF_JOURNEY_LIMIT)
        quotes = self._store.load_quotes(customer_ref)
        refs = self._store.load_commerce_refs(customer_ref)
        sessions = self._store.count_prior_sessions(customer_ref)
        brief = {
            # From the trusted region, never from memory: memory stores no phone number, and
            # a mask token cannot satisfy the pattern the handoff schema requires.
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
            } for fact in view.facts},
            "products_advised": [_quote_entry(quote) for quote in quotes],
            "orders": [{"order_id": ref.external_id, "variant_sku": ref.variant_sku or "",
                        "status": ref.lifecycle_state or str(ref.result_state)}
                       for ref in refs if ref.ref_kind == "order"],
            "open_blockers": _blockers(journeys),
            "open_questions": list(view.open_questions),
            "must_not_ask": list(view.must_not_ask),
            "stale_warnings": list(view.stale_warnings),
            "suggested_opening": suggested_opening or self._opening(view, episodes),
            "generated_at": _timestamp(self._clock),
            "precomputed_parts": list(precomputed_parts),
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
        """Build the handoff brief from what is already committed.

        Deliberately does not wait for the episode summary to be final, nor for any
        consolidation pass. A transfer happens mid-conversation; a brief that waited for the
        session to close would arrive after the person it was written for had already started
        talking to the customer.

        ``facts_confirmed`` spans this session and earlier ones, which is the point of it:
        the receiving human must not ask again what the customer already settled, whenever
        that was.
        """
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

    # ------------------------------------------------------------------ prose

    def _opening(self, view: ProfileView, episodes: tuple[Episode, ...]) -> str:
        """A continuity line assembled from facts, not written by a model.

        Its job is to show the customer they were remembered, which is a lookup. Keeping a
        model off this path keeps the brief inside its latency budget and keeps the line
        reproducible, so a grader comparing two runs is comparing the agent and not the
        sampler.
        """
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
    """An RFC 3339 timestamp, which is what ``format: date-time`` asks for.

    Taken from the clock rather than from ``datetime.now`` so a replayed scenario produces a
    stable brief; a fixed clock in a test yields a fixed timestamp.
    """
    moment = clock.recorded_at()
    if isinstance(moment, datetime):
        return moment.isoformat()
    return str(moment)


def _last_session(episodes: tuple[Episode, ...]) -> dict | None:
    """The most recent episode, or ``None`` for a first-time caller.

    Only an episode that produced a summary is described as one. Reporting an empty summary
    would present a session the agent cannot actually recount as if it could.
    """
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
    """One advised product.

    ``promo_still_active`` stays ``None``. Memory knows a promo code was quoted on a date; it
    does not know whether that promo is live now, and answering from storage would turn a
    remembered code into a current claim. The pricing tool answers that, and the stale warning
    is what prompts asking it.
    """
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
