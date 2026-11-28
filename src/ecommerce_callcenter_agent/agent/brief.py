"""The Compact Call Brief: what memory tells this turn, within a token budget.

Three groups of customer memory -- profile facts, past calls and what commerce quoted --
used to reach the prompt as raw state groups, unranked and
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

#: Upper end of the 450-800 range the memory design proposes. A starting point to measure
#: against, not a tuned value.
BRIEF_BUDGET_TOKENS = 800

MAX_PROFILE_FACTS = 12
MAX_QUOTES = 4
MAX_ORDERS = 3
MAX_BLOCKERS = 3
MAX_SUMMARY_CHARS = 400

#: Dropped in this order when the brief does not fit. Orders first, because order state is the one
#: thing here a tool can answer exactly; historical quotes after that, because stating one
#: is a hallucination risk rather than a help. Decision labels and unresolved work are never
#: shed: ``identity_status``, ``must_not_ask``, ``open_blockers``, ``stale_warnings``,
#: ``open_questions`` and ``pending_task``.
_SHEDDABLE = ("orders", "products_advised", "profile_facts", "last_session")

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


#: Core purchase and variant facts that must survive MAX_PROFILE_FACTS capping ahead of
#: secondary metadata (e.g. promo_code, objection) when a customer provides address/payment.
_PRIORITY_FACT_KEYS = frozenset({
    "product_advised", "product_interest", "variant_sku", "size", "color",
    "delivery_area", "address", "payment_preference", "promo_code",
    "price_quoted_vnd", "objection", "blocker",
})


def _rank_facts(facts: Mapping, subjects: frozenset[str]) -> list[tuple[str, object]]:
    """Facts the turn asked about first, then the rest, each group stable by key.

    When more than ``MAX_PROFILE_FACTS`` facts exist (so truncation will occur), core
    purchase/variant keys (``_PRIORITY_FACT_KEYS``) are prioritised ahead of secondary
    metadata so size/color/address/product facts are never evicted.

    The order is total and derived only from the inputs, so the same turn always produces
    the same brief -- a brief that reorders between runs makes an evaluation difference
    unreadable.
    """
    if len(facts) <= MAX_PROFILE_FACTS:
        return sorted(
            facts.items(),
            key=lambda item: (canonical_name(item[0]) not in subjects, str(item[0])),
        )
    return sorted(
        facts.items(),
        key=lambda item: (
            canonical_name(item[0]) not in subjects,
            canonical_name(item[0]) not in _PRIORITY_FACT_KEYS,
            str(item[0]),
        ),
    )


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
        entry = _render({
            "sku": quote.get("sku"),
            "variant_sku": quote.get("variant_sku"),
            "price_quoted_vnd": quote.get("price_quoted_vnd"),
            "quoted_on": quote.get("quoted_on"),
            "promo_code": quote.get("promo_code"),
            **({"promo_still_active": quote["promo_still_active"]}
               if isinstance(quote.get("promo_still_active"), bool) else {}),
            # Two names for one guarantee, because both vocabularies are in use: a stored
            # quote is evidence of a past conversation, and today's price only ever comes
            # from a pricing tool.
            "price_status": "quoted",
            "is_current_price": False,
        })
        # The same quote recorded twice (once per turn that saw it, one of them with its
        # promo code) is one fact.
        key = tuple(entry.get(name) for name in ("sku", "variant_sku", "price_quoted_vnd",
                                                  "quoted_on"))
        same = next((kept for kept in entries if tuple(
            kept.get(name) for name in ("sku", "variant_sku", "price_quoted_vnd",
                                        "quoted_on")) == key), None)
        if same is None:
            entries.append(entry)
        elif entry.get("promo_code") and not same.get("promo_code"):
            same["promo_code"] = entry["promo_code"]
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


def _assemble(state: AgentState) -> dict:
    identity = state["identity"]
    customer_ref = identity.get("customer_ref")
    retrieval = state["retrieval_context"]
    profile = retrieval.get("profile") or {}
    episodic = retrieval.get("episodic") or {}
    commerce = retrieval.get("commerce") or _empty_commerce()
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
        "stale_warnings": list(dict.fromkeys([*(profile.get("stale_warnings") or []),
                                             *(commerce.get("stale_warnings") or []),
                                             *stale_from_journeys])),
        "pending_task": next_action,
    }
    if next_action:
        brief["suggested_next_action"] = next_action
    if previous and isinstance(episodic.get("previous_basket"), Mapping):
        brief["previous_basket"] = dict(episodic["previous_basket"])
    if brief["is_returning"]:
        anchor: dict[str, object] = {}
        if brief["orders"] and isinstance(brief["orders"][0], Mapping) and brief["orders"][0].get("order_id"):
            anchor["order_id"] = brief["orders"][0]["order_id"]
        if brief["current_interest"]:
            anchor["product"] = brief["current_interest"][0]
        elif brief["products_advised"] and isinstance(brief["products_advised"][0], Mapping):
            sku = brief["products_advised"][0].get("sku")
            if sku:
                anchor["product"] = sku
        if not anchor.get("product"):
            for key in ("product_advised", "product_interest"):
                fact = facts.get(key)
                sku = fact.get("value") if isinstance(fact, Mapping) else fact
                if isinstance(sku, str) and sku:
                    anchor["product"] = sku
                    break
        concerns: list[str] = []
        for journey in (commerce.get("journeys") or [])[:MAX_BLOCKERS]:
            if isinstance(journey, Mapping):
                scope = str(journey.get("need_scope") or "")
                if scope.startswith("product:") and anchor.get("product") \
                        and scope.split(":", 1)[1] != anchor["product"]:
                    continue
                raw_b = journey.get("blocker")
                label = (raw_b.get("label") or raw_b.get("key")) if isinstance(raw_b, Mapping) else raw_b
                if isinstance(label, str) and label.strip() and label.strip() not in concerns:
                    concerns.append(label.strip())
                    break
        for key in ("blocker", "objection"):
            raw = facts.get(key)
            val = raw.get("value") if isinstance(raw, Mapping) else raw
            if isinstance(val, Mapping):
                val = val.get("label") or val.get("key")
            if isinstance(val, str) and val.strip() and val.strip() not in concerns:
                concerns.append(val.strip())
        if concerns:
            anchor["concern"] = concerns[:2]
        if anchor:
            brief["continuity_anchor"] = anchor
    return brief


# -- budget -------------------------------------------------------------------------


def prompt_brief(brief: Mapping) -> dict:
    """The model-safe shape: diagnostics excluded.

    ``_budget_meta`` is useful in a checkpoint and in a trace, and is never a model input.
    """
    shown = {key: value for key, value in brief.items() if key != "_budget_meta"}
    if shown.get("suggested_next_action") == shown.get("pending_task"):
        # Both name the next step; when they agree it is said once.
        shown.pop("suggested_next_action", None)
    return shown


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
