"""A token budget for retrieved policy, with conditions kept together.

Policy is the larger half of the prompt's data block -- measured at 923 tokens against the
Call Brief's 738 -- and until now it had no budget at all. This module gives it one.

It cannot work the way the Call Brief's budget works. A profile fact that is dropped costs
the agent a detail; a policy *condition* that is dropped costs the customer a wrong answer.
"Đổi trả trong 7 ngày" without "hàng phải còn nguyên tem" is not a shorter version of the
policy, it is a different and wrong policy. So the rules here are:

* **Cut the bookkeeping first.** Nearly 40% of a retrieved chunk is metadata the model
  cannot use -- a SHA-256 of the source file, a heading that repeats the title, an id that
  repeats the id. All of that goes before one sentence of policy text does.
* **Keep a document's clauses together.** Chunks are packed by source document, in rank
  order, so the budget is spent on one policy understood whole rather than on the opening
  line of four policies.
* **Never silently truncate a policy.** When the highest-ranked document will not fit, the
  result says so. An agent told its policy context is incomplete can look it up or say it
  will check; an agent handed a severed clause answers confidently and wrongly.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence

from ecommerce_callcenter_agent.agent.budget import count_tokens as count_message_tokens

#: Chosen against a measured 923-token top-5 result. Large enough for one policy document's
#: clauses, small enough that policy stops being the biggest thing in the prompt.
POLICY_BUDGET_TOKENS = 600

#: Metadata the model can act on. Effective dates decide whether a clause applies today,
#: and a warning is the one thing in here that changes what the agent should say.
_KEPT_METADATA = ("effective_from", "effective_until", "warnings")

#: Dropped unconditionally: a file hash, a heading that repeats ``title``, an id that
#: repeats ``chunk_id``, and the ingest-time provenance of the date fields. None of it is
#: usable by a model and together it is about a third of every chunk.
_DROPPED_METADATA = ("source_sha256", "source_heading", "btc_chunk_id",
                     "metadata_sources", "date_basis", "selected_date_basis",
                     "selected_period", "evaluated_call_date", "change_date",
                     "transition", "family")


def _tokens(value: object, counter: Callable[[str], int] | None) -> int:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if counter is not None:
        return int(counter(text))
    return count_message_tokens([{"role": "system", "content": text}])


def trim_item(item: Mapping) -> dict:
    """One retrieved chunk with its bookkeeping removed and its policy text intact."""
    metadata = item.get("metadata")
    kept = {}
    if isinstance(metadata, Mapping):
        kept = {key: metadata[key] for key in _KEPT_METADATA
                if metadata.get(key) not in (None, "", [], {})}
    trimmed = {
        "chunk_id": item.get("chunk_id"),
        "title": item.get("title"),
        "document_title": item.get("document_title"),
        "content": item.get("content"),
        "source": item.get("source"),
        "version": item.get("version"),
        # Kept deliberately, though it costs a few tokens on every chunk. It is what the
        # defence-in-depth check downstream reads to prove no restricted policy reached
        # the prompt; dropping it would remove the evidence rather than the risk.
        "classification": item.get("classification"),
    }
    if kept:
        trimmed["metadata"] = kept
    return {key: value for key, value in trimmed.items() if value not in (None, "")}


#: What the model reads of a chunk (``retrieval_projection``). The file path, version and
#: classification stay in state for the host; the clause id stays because replies and the
#: verifier cite it.
_SHOWN = ("chunk_id", "title", "document_title", "content")


def prompt_view(item: Mapping) -> dict:
    """A packed chunk as the prompt shows it; the budget is measured on this."""
    kept = {key: item[key] for key in _SHOWN if item.get(key) not in (None, "")}
    dates = {key: value for key, value in (item.get("metadata") or {}).items()
             if key.startswith("effective") and value}
    return {**kept, **dates}


def _shown_tokens(items: Sequence[Mapping], counter) -> int:
    return _tokens([prompt_view(item) for item in items], counter)


def _groups(items: Sequence[Mapping]) -> list[list[dict]]:
    """Retrieved chunks grouped by the document they came from, best group first.

    A policy's clauses are spread across chunks of one document. Packing by document keeps
    a condition with the rule it qualifies; packing by score alone would take the headline
    sentence of four policies and the qualifying clause of none.
    """
    order: list[str] = []
    grouped: dict[str, list[dict]] = {}
    for item in items:
        key = str(item.get("source") or item.get("document_title") or "")
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(trim_item(item))
    return [grouped[key] for key in order]


def pack_policy(items: Sequence[Mapping], *, budget: int = POLICY_BUDGET_TOKENS,
                count_tokens: Callable[[str], int] | None = None) -> tuple[list[dict], dict]:
    """Fit retrieved policy into ``budget``, and say what did not fit.

    Returns the packed items and a metadata dict. ``complete`` is the field that matters:
    ``False`` means a document the query ranked highest was not included whole, and the
    agent must treat its policy context as partial.
    """
    groups = _groups(items)
    packed: list[dict] = []
    dropped: list[str] = []
    complete = True

    for index, group in enumerate(groups):
        candidate = [*packed, *group]
        if _shown_tokens(candidate, count_tokens) <= budget:
            packed = candidate
            continue
        dropped.extend(str(item.get("chunk_id")) for item in group)
        if index == 0:
            # The best-matching document does not fit even on its own. Take what fits so
            # the turn is not left with nothing, and mark the context partial -- this is
            # the case where a severed clause would do real harm.
            complete = False
            partial: list[dict] = []
            for item in group:
                if _shown_tokens([*partial, item], count_tokens) > budget:
                    break
                partial.append(item)
            packed = partial
            dropped = [str(item.get("chunk_id")) for item in group
                       if item not in partial]
            break

    meta = {
        "budget": budget,
        "tokens": _shown_tokens(packed, count_tokens) if packed else 0,
        "tokens_before": _shown_tokens([trim_item(item) for item in items], count_tokens)
        if items else 0,
        "retrieved": len(items),
        "kept": len(packed),
        "complete": complete,
    }
    if dropped:
        meta["omitted"] = dropped
    return packed, meta
