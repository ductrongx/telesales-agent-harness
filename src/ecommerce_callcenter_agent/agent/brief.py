"""The Compact Call Brief: what memory tells this turn, within a token budget.

Four groups of customer memory -- profile facts, past calls, what commerce quoted, and
Mem0's semantic recall -- used to reach the prompt as raw state groups, unranked and
unbounded. This module composes them into one brief and spends a fixed budget on it, so
that a customer with a long history costs a bounded number of tokens rather than a
growing one.

Three rules shape everything here:

* **It reads state, never the store.** ``retrieval_node`` has already loaded these groups
  for the turn. Assembling from state keeps the prompt builder free of I/O, keeps it
  testable with plain dicts, and keeps the brief consistent with what retrieval actually
  recorded rather than with a second, later read of the database.
* **Nothing is cut silently.** When the budget cannot hold what must be kept, the brief
  says so with ``budget_status`` instead of quietly returning less. A short brief and a
  brief that had to drop something are different facts about the turn.
* **It never guesses which of two facts is true.** Records are dropped only when the
  authoritative layer has marked them withdrawn, or when they name a different customer.
  Two conflicting *active* values are both carried; reconciling them is ``ProfileService``'s
  job, upstream of this prompt-facing projection.

The field names follow ``dataset/btc/schemas/call_brief.schema.json`` so the prompt and the
BTC export speak one vocabulary. This is a projection of that object, not an instance of
it: the schema carries ``customer_phone`` and ``customer_name`` for the staff console, and
raw identifiers are exactly what must not reach a model.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping

from ecommerce_callcenter_agent.agent.budget import count_tokens as count_message_tokens
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.memory.semantic import content_hash

#: Upper end of the 450-800 range the memory design proposes. A starting point to measure
#: against, not a tuned value.
BRIEF_BUDGET_TOKENS = 800

MAX_PROFILE_FACTS = 8
MAX_QUOTES = 4
MAX_ORDERS = 3
MAX_BLOCKERS = 3
MAX_SUMMARY_CHARS = 400

#: Semantic memories in the brief. Fewer than the read gate returns, because by this point
#: they compete with structured facts that carry a status and a source.
MAX_RECALLED = 3

#: Dropped in this order when the brief does not fit. ``recalled`` goes first: it is the
#: only group here that is a paraphrase rather than a record, so it costs the least to
#: lose and risks the least by being lost. Orders next, because order state is the one
#: thing here a tool can answer exactly; historical quotes after that, because stating one
#: is a hallucination risk rather than a help. Everything absent from this list is kept:
#: ``identity_status``, ``must_not_ask``, ``open_blockers`` and ``stale_warnings``.
_SHEDDABLE = ("recalled", "orders", "products_advised", "profile_facts", "last_session")

#: The groups that are never shed, named rather than implied, because ``budget_status``
#: reports on exactly this set.
MANDATORY_FIELDS = ("identity_status", "must_not_ask", "open_blockers", "stale_warnings")

#: These mean the authoritative projection has explicitly withdrawn the record. Anything
#: else -- including ``stale`` -- is carried: stale is labelled upstream and remains
#: useful, and dropping it silently would turn an uncertain preference into no
#: information at all.
_WITHDRAWN_STATUSES = frozenset({"deleted", "rejected", "superseded", "revoked"})

#: Keys the sources spell differently for one subject. Applied before the typed dedup so
#: an SQL fact and a semantic memory about the same thing collide instead of both being
#: carried. Aliasing is a rename, never a merge of two values.
_ALIASES = {
    "product_interest": "product_advised",
    "product": "product_advised",
    "san_pham": "product_advised",
    "budget": "budget_vnd",
    "ngan_sach": "budget_vnd",
    "room_area": "room_area_m2",
    "dien_tich": "room_area_m2",
    "payment": "payment_preference",
    "thanh_toan": "payment_preference",
    "delivery": "delivery_area",
}

#: Fields worth none of the budget when empty. A rendered entry leaves them out rather
#: than spending tokens on ``"promo_code": null``, which the model cannot use and which
#: costs about what a real value costs.
_DROP_WHEN_EMPTY = frozenset({
    "promo_code", "variant_sku", "channel", "outcome", "source", "confirmation",
    "source_turn_ref", "scope", "status"})


def canonical_name(key: object) -> str:
    """One spelling for one subject, for dedup and for ranking."""
    name = " ".join(str(key or "").casefold().split()).replace("-", "_")
    return _ALIASES.get(name, name)


def _empty_commerce() -> dict:
    return {"quotes_history": [], "orders": [], "journeys": []}


# -- filters ------------------------------------------------------------------------


def _is_active(record: object) -> bool:
    """Whether the authoritative layer still stands behind this record."""
    if not isinstance(record, Mapping):
        return True
    return str(record.get("status") or "").casefold() not in _WITHDRAWN_STATUSES


def _belongs_to(record: object, customer_ref: str | None) -> bool:
    """Exclude a record that names a *different* customer.

    Silence is not a mismatch: most rows carry no customer id because retrieval already
    scoped the query, and refusing those would empty the brief. Only an explicit and
    explicitly different id is a reason to drop -- that one means two customers' data met
    somewhere upstream, and the prompt is the last place to catch it.
    """
    if not isinstance(record, Mapping) or not customer_ref:
        return True
    for field in ("customer_ref", "customer_id"):
        named = record.get(field)
        if named and str(named) != str(customer_ref):
            return False
    return True


def _admissible(record: object, customer_ref: str | None) -> bool:
    return _is_active(record) and _belongs_to(record, customer_ref)


def _render(entry: Mapping) -> dict:
    """One record with the keys that carry nothing left out."""
    return {key: value for key, value in entry.items()
            if not (key in _DROP_WHEN_EMPTY and value in (None, "", [], {}))}


# -- ranking ------------------------------------------------------------------------


def _turn_subjects(state: Mapping) -> frozenset[str]:
    """What this turn is about, as canonical names.

    Taken from perception rather than the raw utterance: the intent and the entity names
    are already the turn's own summary of itself, and an utterance would drag whatever
    identifier the customer happened to say into a ranking key.
    """
    perception = state.get("perception") or {}
    subjects = {canonical_name(entity.get("name"))
                for entity in perception.get("entities") or []
                if isinstance(entity, Mapping)}
    intent = " ".join(str(perception.get("intent") or "").casefold().split())
    subjects.update(name for name in _ALIASES.values() if name in intent)
    return frozenset(name for name in subjects if name)


def _rank_facts(facts: Mapping, subjects: frozenset[str]) -> list[tuple[str, object]]:
    """Facts the turn asked about first, then the rest, each group stable by key.

    The order is total and derived only from the inputs, so the same turn always produces
    the same brief -- a brief that reorders between runs makes an evaluation difference
    unreadable.
    """
    return sorted(facts.items(),
                  key=lambda item: (canonical_name(item[0]) not in subjects, str(item[0])))


# -- groups -------------------------------------------------------------------------


def _last_session(episodic: dict, customer_ref: str | None) -> dict | None:
    """The most recent call, as the only episode summary the prompt gets by default."""
    items = [item for item in (episodic.get("items") or [])
             if _admissible(item, customer_ref)]
    if not items:
        return None
    latest = items[0]
    summary = str(latest.get("summary") or "").strip()
    return _render({
        "session_id": latest.get("session_id"),
        "date": latest.get("date"),
        "channel": latest.get("channel"),
        "summary": summary[:MAX_SUMMARY_CHARS],
        "outcome": latest.get("outcome"),
    })


def _blockers(journeys: list) -> tuple[list[str], list[str], str | None]:
    """Open needs, the warnings for the ones that have gone quiet, and the next action."""
    blockers: list[str] = []
    warnings: list[str] = []
    next_action = None
    for journey in journeys[:MAX_BLOCKERS]:
        label = journey.get("blocker") or journey.get("pending_action")
        scope = journey.get("need_scope")
        if label:
            blockers.append(f"{scope}: {label}" if scope else str(label))
        if journey.get("is_stale"):
            warnings.append(
                f"Nhu cầu {scope or 'cũ'} đã lâu không ai nhắc tới; xác nhận lại trước khi tiếp nối.")
        if next_action is None and journey.get("pending_action"):
            next_action = str(journey["pending_action"])
    return blockers, warnings, next_action


def _quotes(commerce: dict, customer_ref: str | None) -> list[dict]:
    """Past quotes, each dated and each labelled as quoted rather than current."""
    entries = []
    for quote in (commerce.get("quotes_history") or []):
        if not _admissible(quote, customer_ref):
            continue
        entries.append(_render({
            "sku": quote.get("sku"),
            "variant_sku": quote.get("variant_sku"),
            "price_quoted_vnd": quote.get("price_quoted_vnd"),
            "quoted_on": quote.get("quoted_on"),
            "promo_code": quote.get("promo_code"),
            # Two names for one guarantee, because both vocabularies are in use: a stored
            # quote is evidence of a past conversation, and today's price only ever comes
            # from a pricing tool.
            "price_status": "quoted",
            "is_current_price": False,
        }))
        if len(entries) >= MAX_QUOTES:
            break
    return entries


def _orders(commerce: dict, customer_ref: str | None) -> list[dict]:
    entries = []
    for order in (commerce.get("orders") or []):
        if not _admissible(order, customer_ref):
            continue
        entries.append(_render(order) if isinstance(order, Mapping) else order)
        if len(entries) >= MAX_ORDERS:
            break
    return entries


def _typed_key(item: Mapping) -> tuple[str, str] | None:
    """A strict duplicate key. Never fuzzy text similarity for a customer fact.

    Text similarity would call "có trẻ nhỏ" and "không có trẻ nhỏ" the same memory, and
    two different amounts or dates near-identical. Only an exact match on canonical name
    plus normalised value counts as a duplicate.
    """
    name = item.get("canonical_key") or item.get("key")
    value = item.get("value")
    if not name or value is None:
        return None
    return canonical_name(name), _normalised_value(value)


def _normalised_value(value: object) -> str:
    if isinstance(value, Mapping):
        value = value.get("value")
    return " ".join(str(value if value is not None else "").casefold().split())


def _recalled(semantic: dict, facts: Mapping, customer_ref: str | None,
              subjects: frozenset[str]) -> list[dict]:
    """Semantic memories, after everything SQL already says is removed.

    SQL is authoritative. A semantic memory that restates a structured fact is a weaker
    copy of it -- no status, no TTL, no evidence row -- and must not compete for either
    the model's attention or the token budget.
    """
    sql_typed = {(canonical_name(key), _normalised_value(value))
                 for key, value in facts.items()}
    seen: set[str] = set()
    ranked = sorted(
        (item for item in (semantic.get("items") or []) if isinstance(item, Mapping)),
        key=lambda item: canonical_name(item.get("key")) not in subjects)
    entries = []
    for item in ranked:
        if not _admissible(item, customer_ref):
            continue
        typed = _typed_key(item)
        if typed and typed in sql_typed:
            continue
        text = str(item.get("text") or "").strip()
        # The same normalisation the batch dedupes on, so a memory that one layer calls a
        # duplicate is not kept by the other.
        digest = content_hash(text)
        if not text or digest in seen:
            continue
        seen.add(digest)
        entries.append(_render({"text": text, "scope": item.get("scope"),
                                "source_turn_ref": item.get("source_turn_ref")}))
        if len(entries) >= MAX_RECALLED:
            break
    return entries


def _assemble(state: AgentState) -> dict:
    identity = state["identity"]
    customer_ref = identity.get("customer_ref")
    retrieval = state["retrieval_context"]
    profile = retrieval.get("profile") or {}
    episodic = retrieval.get("episodic") or {}
    commerce = retrieval.get("commerce") or _empty_commerce()
    semantic = retrieval.get("semantic") or {}
    subjects = _turn_subjects(state)

    blockers, stale_from_journeys, next_action = _blockers(commerce.get("journeys") or [])
    previous = len([item for item in (episodic.get("items") or [])
                    if _admissible(item, customer_ref)])
    facts = {str(key): value for key, value in (profile.get("data") or {}).items()
             if _admissible(value, customer_ref)}
    kept_facts = dict(_rank_facts(facts, subjects)[:MAX_PROFILE_FACTS])

    brief = {
        "identity_status": identity["status"],
        "customer_ref": customer_ref,
        "is_returning": previous > 0,
        "n_previous_sessions": previous,
        "last_session": _last_session(episodic, customer_ref),
        "profile_facts": {key: _render(value) if isinstance(value, Mapping) else value
                          for key, value in kept_facts.items()},
        "products_advised": _quotes(commerce, customer_ref),
        "orders": _orders(commerce, customer_ref),
        "open_blockers": blockers,
        "open_questions": list(profile.get("open_questions") or []),
        # The reason the brief exists at all: without it the agent re-asks what it was told.
        "must_not_ask": list(profile.get("must_not_ask") or []),
        "stale_warnings": [*(profile.get("stale_warnings") or []), *stale_from_journeys],
        # The fourth source, under its own heading. Mixing Mem0's paraphrase into
        # profile_facts would present something with no status and no TTL as a value the
        # store stands behind.
        "recalled": _recalled(semantic, facts, customer_ref, subjects),
    }
    if next_action:
        brief["suggested_next_action"] = next_action
    return brief


# -- budget -------------------------------------------------------------------------


def prompt_brief(brief: Mapping) -> dict:
    """The model-safe shape: diagnostics excluded.

    ``_budget_meta`` is useful in a checkpoint and in a trace, and is never a model input.
    """
    return {key: value for key, value in brief.items() if key != "_budget_meta"}


def serialize_for_prompt(brief: Mapping) -> str:
    """The exact representation the call-brief portion of the prompt is built from.

    The budget is measured on this string and the request is built from the same function,
    so a brief that measured under budget cannot be serialized differently into the prompt
    and arrive over it.
    """
    return json.dumps(prompt_brief(brief), ensure_ascii=False)


def _tokens(brief: Mapping, token_counter: Callable[[str], int] | None) -> int:
    serialized = serialize_for_prompt(brief)
    if token_counter is not None:
        return int(token_counter(serialized))
    return count_message_tokens([{"role": "system", "content": serialized}])


def _mandatory_only(brief: Mapping) -> dict:
    return {key: value for key, value in brief.items() if key in MANDATORY_FIELDS}


def _shed(brief: dict, field: str) -> bool:
    """Give up one field's contents. False when there was nothing there to give up."""
    if field == "last_session":
        if not brief.get("last_session"):
            return False
        brief["last_session"] = None
        return True
    if not brief.get(field):
        return False
    brief[field] = {} if isinstance(brief[field], dict) else []
    return True


def compact_call_brief(state: AgentState, *, budget: int | None = None,
                       budget_tokens: int | None = None,
                       count_tokens: Callable[[str], int] | None = None) -> dict:
    """What the model is told about this customer, and what had to be left out.

    An unresolved speaker gets no customer memory at all. That is a filter rather than a
    flag: a brief the model is asked not to use is a brief the model can still read.

    ``count_tokens`` takes the serialized brief and returns its length for the deployed
    model. Left out, the repository's own message counter is used; that is a proxy, and a
    deployment that needs a hard guarantee injects its tokenizer here *and* measures the
    fully assembled request, which this function cannot see.
    """
    if state["identity"]["status"] != "resolved":
        return {"identity_status": state["identity"]["status"], "available": False,
                "reason": "Chưa xác minh khách; không nạp bộ nhớ riêng tư."}

    # ``budget`` is the name existing callers use; ``budget_tokens`` is the explicit one
    # for an injected tokenizer. Both mean the same limit.
    limit = next((value for value in (budget_tokens, budget) if value is not None),
                 BRIEF_BUDGET_TOKENS)
    brief = _assemble(state)
    # Added before the budget is measured, not after. Both are part of what the prompt
    # receives, and a brief measured without them can pass the check and still arrive
    # over the limit -- ``omitted_for_budget`` in particular grows as shedding proceeds,
    # so it has to be inside the loop's measurement rather than appended once it ends.
    brief["available"] = True
    before = _tokens(brief, count_tokens)

    shed: list[str] = []
    for field in _SHEDDABLE:
        if _tokens(brief, count_tokens) <= limit:
            break
        if not _shed(brief, field):
            continue
        # Named, not counted: "profile_facts was dropped" is actionable, "3 fields were
        # dropped" is not, and the agent can ask or call a tool for what is missing.
        shed.append(field)
        brief["omitted_for_budget"] = list(shed)

    after = _tokens(brief, count_tokens)
    if after > limit:
        # Everything sheddable is gone and the must-keep set alone still does not fit.
        # This is not ``needs_clarification``: the agent is not missing something it
        # should ask the customer about, the prompt is simply over budget. Cutting into
        # must_not_ask to hit the number would trade a visible problem for an invisible
        # one -- the agent would re-ask and nothing would say why.
        brief["budget_status"] = "mandatory_overflow"
    brief["_budget_meta"] = {
        "limit": limit, "tokens_before": before, "tokens_after": after,
        "shed": shed, "mandatory_tokens": _tokens(_mandatory_only(brief), count_tokens),
        "counter": "injected" if count_tokens is not None else "default",
    }
    return brief
