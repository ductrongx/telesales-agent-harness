"""Deterministic read gate between durable memory and an agent turn.

Long-term memory is deliberately richer than a single answer needs.  This module
selects a small, relevant and bounded projection *after* identity resolution and
*before* anything is put in the model context.  It is not an authorization layer:
the caller must already have selected the customer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol, Sequence

from ecommerce_callcenter_agent.memory import keys


class _Fact(Protocol):
    canonical_key: str
    btc_export_key: str
    status: str


@dataclass(frozen=True)
class ReadSelection:
    """The bounded durable-memory projection offered to one turn."""

    facts: tuple[_Fact, ...]
    episodes: tuple[object, ...]
    quotes: tuple[object, ...]
    journeys: tuple[object, ...]


@dataclass(frozen=True)
class MemoryReadGate:
    """Rank memory by the current intent while enforcing context budgets.

    Rules are intentionally code-owned: an LLM never receives an unbounded
    customer record and does not get to decide whether a different customer's
    data may be read.  The fallback is continuity-friendly for underspecified
    intents (a common first utterance in a call centre).
    """

    max_profile_facts: int = 8
    max_episodes: int = 3
    max_quotes: int = 3
    max_journeys: int = 2

    def select(self, *, intent: str | None, entity_names: Iterable[str],
               facts: Sequence[_Fact], episodes: Sequence[object],
               quotes: Sequence[object], journeys: Sequence[object]) -> ReadSelection:
        requested, directly_mentioned = self._requested_keys(intent, entity_names)
        ranked_facts = sorted(
            facts,
            key=lambda fact: self._fact_rank(fact, requested, directly_mentioned),
        )[:self.max_profile_facts]
        normalized_intent = (intent or "").casefold()
        commerce_first = any(token in normalized_intent for token in (
            "gia", "price", "bao_gia", "don", "order", "doi_tra", "bao_hanh",
            "van_chuyen", "thanh_toan", "khieu_nai",
        ))
        # Episodes, quotes and journeys are already returned newest-first by their
        # services.  The gate only narrows their context footprint, never reorders
        # their audit chronology.
        return ReadSelection(
            facts=tuple(ranked_facts),
            episodes=tuple(episodes[:self.max_episodes]),
            quotes=tuple(quotes[:self.max_quotes]) if commerce_first else (),
            journeys=tuple(journeys[:self.max_journeys]),
        )

    @staticmethod
    def _requested_keys(intent: str | None,
                        entity_names: Iterable[str]) -> tuple[frozenset[str], frozenset[str]]:
        requested: set[str] = set()
        directly_mentioned: set[str] = set()
        for name in entity_names:
            spec = keys.spec_for_entity(name) or keys.spec_for_export(name)
            if spec is not None:
                requested.add(spec.canonical_key)
                directly_mentioned.add(spec.canonical_key)
        text = (intent or "").casefold()
        groups = {
            "logistics.": ("giao", "ship", "van_chuyen", "thanh_toan", "payment"),
            "commerce.": ("don", "order", "doi_tra", "bao_hanh"),
            "quote.": ("gia", "price", "bao_gia", "khuyen_mai", "promo"),
            "need.": ("tu_van", "san_pham", "product", "mua", "chon"),
        }
        for prefix, signals in groups.items():
            if any(signal in text for signal in signals):
                requested.update(key for key in keys.BY_CANONICAL
                                 if key.startswith(prefix))
        return frozenset(requested), frozenset(directly_mentioned)

    @staticmethod
    def _fact_rank(fact: _Fact, requested: frozenset[str],
                   directly_mentioned: frozenset[str]) -> tuple[int, int, str]:
        """Sort key, lowest first. Three tiers, each settling a different question.

        Relevance answers "did this turn ask about it": a key the customer named outranks
        one merely implied by the intent, which outranks the rest. Status answers "may the
        agent rely on it": a stale or disputed fact is still worth carrying -- the brief
        marks it -- but never at the expense of a usable one. The last tier is only there
        to make the order total, so the same inputs always produce the same projection.
        """
        if fact.canonical_key in directly_mentioned:
            relevance = 0
        elif fact.canonical_key in requested:
            relevance = 1
        else:
            relevance = 2
        status = 0 if fact.status == "usable" else (1 if fact.status == "stale" else 2)
        # When intent is vague, use needs and stable traits first for continuity.
        fallback = 0 if fact.canonical_key.startswith(("need.", "trait.")) else 1
        return relevance, status, f"{fallback}:{fact.canonical_key}"
