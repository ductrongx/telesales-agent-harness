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
import os
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path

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
#: is a hallucination risk rather than a help. Decision labels and unresolved work are never
#: shed: ``identity_status``, ``must_not_ask``, ``open_blockers``, ``stale_warnings``,
#: ``open_questions`` and ``pending_task``.
_SHEDDABLE = ("recalled", "orders", "products_advised", "profile_facts", "last_session")

#: The groups that are never shed, named rather than implied, because ``budget_status``
#: reports on exactly this set.
MANDATORY_FIELDS = ("identity_status", "must_not_ask", "open_blockers", "stale_warnings",
                    "open_questions", "pending_task")

#: How many shed groups are named in the prompt before the rest become a count. Without a
#: cap, the note about shedding grows every time something is shed -- so the tighter the
#: budget, the more of it the bookkeeping takes.
_MAX_OMITTED_NAMED = 3

#: These mean the authoritative projection has explicitly withdrawn the record. Anything
#: else -- including ``stale`` -- is carried: stale is labelled upstream and remains
#: useful, and dropping it silently would turn an uncertain preference into no
#: information at all.
_WITHDRAWN_STATUSES = frozenset({"deleted", "rejected", "superseded", "revoked"})

#: Keys the sources spell differently for *one and the same relation*. Applied before the
#: typed dedup so an SQL fact and a semantic memory about the same thing collide instead
#: of both being carried. Aliasing is a rename, never a merge of two values.
#:
#: The bar for entry is deliberately high: two keys may be aliased only when the business
#: contract says they denote the same relation between the same two things. Spelling,
#: language and units may differ; the relation may not.
#:
#: ``product_interest`` and ``product_advised`` are **not** here, and must not be added.
#: "the customer asked about X" and "the agent recommended Y" are different relations with
#: different subjects, and merging them would let a recommendation be graded as a thing
#: the customer wanted -- wrong in the episode history and wrong in CCR.
_ALIASES = {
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
    "source_turn_ref", "scope", "status", "actions"})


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
        # What that call actually did (callback booked, transfer sent, order changed): the
        # thing a returning customer asks the result of.
        "actions": list(latest.get("actions") or []),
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


#: Where a fact is true. ``room_area_m2 = 25`` of the bedroom and of the living room are
#: two facts, and a dedup key that ignored the subject would keep whichever came first.
_SUBJECT_FIELDS = ("subject_ref", "subject", "scope_ref", "product_ref", "sku",
                   "variant_sku", "room", "episode_id")


def _subject_of(item: Mapping) -> str:
    """What this fact is about, beyond its name. Empty when the source does not say."""
    for field in _SUBJECT_FIELDS:
        value = item.get(field)
        if value:
            return f"{field}={' '.join(str(value).casefold().split())}"
    return ""


def _typed_key(item: Mapping, customer_ref: str | None) -> tuple | None:
    """A strict duplicate key. Never fuzzy text similarity for a customer fact.

    Text similarity would call "có trẻ nhỏ" and "không có trẻ nhỏ" the same memory, and
    two different amounts or dates near-identical. Two records are the same record only
    when they agree on every component below.

    Polarity is not a separate component because it is already inside the normalised
    value -- "không có trẻ nhỏ" and "có trẻ nhỏ" normalise differently and therefore do
    not collide. Making it its own field would mean parsing Vietnamese negation here,
    which is a worse way to get the same answer.
    """
    name = item.get("canonical_key") or item.get("key")
    value = item.get("value")
    if not name or value is None:
        return None
    return (str(customer_ref or ""), str(item.get("scope") or ""), _subject_of(item),
            canonical_name(name), _normalised_value(value))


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
    sql_typed = {
        _typed_key({"key": key, **(value if isinstance(value, Mapping)
                                   else {"value": value})}, customer_ref)
        for key, value in facts.items()}
    sql_typed.discard(None)
    seen: set[str] = set()
    ranked = sorted(
        (item for item in (semantic.get("items") or []) if isinstance(item, Mapping)),
        key=lambda item: canonical_name(item.get("key")) not in subjects)
    entries = []
    for item in ranked:
        if not _admissible(item, customer_ref):
            continue
        # The SQL projection *is* the profile scope, so a profile-scoped memory is
        # compared against it under the same scope component. An episodic memory is not:
        # something said in one call is not the same record as a standing profile fact,
        # even when the words match.
        typed = _typed_key(
            {**item, "scope": "" if item.get("scope") in (None, "", "profile")
             else item["scope"]},
            customer_ref)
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
        # Which product the open need is about. Two quotes from one call (the advised
        # model and the one rejected as over budget) are otherwise indistinguishable, and a
        # returning caller who says "cái máy hôm trước" means this one.
        "current_interest": [str(journey["need_scope"]).split(":", 1)[-1]
                             for journey in (commerce.get("journeys") or [])
                             if isinstance(journey, Mapping) and journey.get("need_scope")
                             and str(journey["need_scope"]).startswith("product:")][:MAX_BLOCKERS],
        "products_advised": _quotes(commerce, customer_ref),
        "orders": _orders(commerce, customer_ref),
        "open_blockers": blockers,
        "open_questions": list(profile.get("open_questions") or []),
        # Keep usable facts, stale facts, and explicitly disputed/missing slots legible
        # under separate labels; stale values must not be silently treated as current.
        "must_not_ask": list(profile.get("must_not_ask") or []),
        "stale_warnings": [*(profile.get("stale_warnings") or []), *stale_from_journeys],
        "pending_task": next_action,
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


#: The alias the agent runs under, as ``run_eval --model`` passes it. Resolved through
#: ``configs/model.yaml`` because an alias is not a tokenizer: ``fast`` has no encoding,
#: ``openai/gpt-4.1-mini`` does.
AGENT_MODEL_ALIAS = "fast"
_MODEL_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "model.yaml"


def deployed_model() -> str:
    """The model the brief is measured against: the one that will read it.

    Not ``SALES_LLM_MODEL`` -- that names the simulated customer and judge in the
    evaluation harness, and nothing the agent itself runs on. Measuring the brief against
    it would be precise about the wrong tokenizer.
    """
    override = os.environ.get("BRIEF_TOKEN_MODEL")
    if override:
        return override
    alias = os.environ.get("AGENT_MODEL_ALIAS", AGENT_MODEL_ALIAS)
    resolved = _resolve_alias(alias)
    return resolved or "gpt-4o-mini"


@lru_cache(maxsize=8)
def _resolve_alias(alias: str) -> str | None:
    """``fast`` -> ``openai/gpt-4.1-mini``, or ``None`` when the config cannot say."""
    try:
        import yaml

        config = yaml.safe_load(_MODEL_CONFIG.read_text(encoding="utf-8"))
        for deployment in config.get("model_list") or []:
            if deployment.get("model_name") == alias:
                return deployment["litellm_params"]["model"]
    except Exception:  # noqa: BLE001 - a missing config is not worth failing a turn over
        return None
    return None


def model_token_counter(model: str | None = None) -> Callable[[str], int]:
    """A counter for one model, to pass as ``count_tokens``.

    Still a measurement of the brief alone. A hard guarantee on what the model receives
    has to be taken on the fully assembled request -- system prompt, history, tool
    definitions and all -- which this module cannot see and must not pretend to bound.
    """
    name = model or deployed_model()

    def count(text: str) -> int:
        return count_message_tokens([{"role": "system", "content": text}], model=name)

    return count


def _tokens(brief: Mapping, token_counter: Callable[[str], int] | None) -> int:
    serialized = serialize_for_prompt(brief)
    if token_counter is not None:
        return int(token_counter(serialized))
    return count_message_tokens([{"role": "system", "content": serialized}],
                                model=deployed_model())


def _mandatory_only(brief: Mapping) -> dict:
    return {key: value for key, value in brief.items() if key in MANDATORY_FIELDS}


#: Each group is halved before it is emptied. Emptying a group outright overshoots -- a
#: brief needing 286 fewer tokens would drop 373 and lose the ranked fact the turn is
#: about along with the rest. Halving first spends only as much of the group as the
#: budget actually needs, and ranking has already put the most relevant entries first.
_SHED_STEPS = (0.5, 0.25, 0.0)


def _shed_plan() -> list[tuple[str, float]]:
    """Every (group, keep-fraction) step, in the order they are taken.

    Each group is trimmed through all its steps before the next group is touched, so the
    shedding order the comment on ``_SHEDDABLE`` describes still holds: a record is never
    given up while a paraphrase is still there to give.
    """
    return [(field, keep) for field in _SHEDDABLE for keep in _SHED_STEPS]


def _trim(group: object, keep: float) -> object:
    """A group reduced to its first ``keep`` share, keeping at least one while above 0."""
    if isinstance(group, Mapping):
        items = list(group.items())
        return dict(items[:max(1, int(len(items) * keep))]) if keep else {}
    if isinstance(group, list):
        return group[:max(1, int(len(group) * keep))] if keep else []
    return None if keep == 0 else group


def _shed(brief: dict, field: str, keep: float = 0.0) -> bool:
    """Reduce one group. False when the step would change nothing."""
    current = brief.get(field)
    if not current:
        return False
    reduced = _trim(current, keep)
    if reduced == current:
        return False
    brief[field] = reduced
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
    if state["identity"].get("reason") in ("self_identified", "self_registered"):
        # Chosen by a name the caller said on a shared number: enough to continue the
        # conversation, not enough to read out which orders this person has placed.
        brief["orders"] = []
        brief["identity_method"] = state["identity"]["reason"]
    # Added before the budget is measured, not after. Both are part of what the prompt
    # receives, and a brief measured without them can pass the check and still arrive
    # over the limit -- ``omitted_for_budget`` in particular grows as shedding proceeds,
    # so it has to be inside the loop's measurement rather than appended once it ends.
    brief["available"] = True
    before = _tokens(brief, count_tokens)

    shed: list[str] = []
    for field, keep in _shed_plan():
        if _tokens(brief, count_tokens) <= limit:
            break
        if not _shed(brief, field, keep):
            continue
        # Named once however many steps it took. "profile_facts was reduced" and
        # "profile_facts was reduced three times" are the same fact to the agent.
        if field not in shed:
            shed.append(field)
        # Only the groups that ended up *empty* are named. A trimmed group is visibly
        # shorter and still answers; calling it omitted would tell the agent to ask for
        # something it already has. The list is capped because one that grows with every
        # cut means the tighter the budget, the larger the share of it spent saying what
        # the budget made us drop. ``_budget_meta`` keeps the full detail for the trace.
        gone = [name for name in shed if not brief.get(name)]
        brief["omitted_for_budget"] = (
            gone[:_MAX_OMITTED_NAMED] if len(gone) <= _MAX_OMITTED_NAMED
            else [*gone[:_MAX_OMITTED_NAMED], f"+{len(gone) - _MAX_OMITTED_NAMED}"])
        if not gone:
            brief.pop("omitted_for_budget", None)

    after = _tokens(brief, count_tokens)
    if after > limit:
        # Everything sheddable is gone and the must-keep set alone still does not fit.
        # This is not ``needs_clarification``: the agent is not missing something it
        # should ask the customer about, the prompt is simply over budget. Cutting into
        # must_not_ask to hit the number would trade a visible problem for an invisible
        # one -- the agent would re-ask and nothing would say why.
        brief["budget_status"] = "mandatory_overflow"
        after = _tokens(brief, count_tokens)
    brief["_budget_meta"] = {
        "limit": limit, "tokens_before": before, "tokens_after": after,
        "shed": shed, "mandatory_tokens": _tokens(_mandatory_only(brief), count_tokens),
        "counter": "injected" if count_tokens is not None else "default",
        # Named so a number is never read as more than it is. ``litellm`` returns a count
        # for a model it does not know rather than refusing, so a figure measured against
        # an unrecognised name is an estimate under some other model's encoding -- usually
        # a larger one, which errs the safe way for a budget but is not a measurement.
        "model": None if count_tokens is not None else deployed_model(),
    }
    return brief
