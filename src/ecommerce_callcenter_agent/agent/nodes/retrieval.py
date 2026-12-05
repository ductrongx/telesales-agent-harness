"""Refresh turn policy and identity-scoped memory without adding a reasoning call."""
from __future__ import annotations

import asyncio
import os
import re
import time
import unicodedata
from datetime import date
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.policy_budget import (
    POLICY_BUDGET_TOKENS, pack_policy,
)
from ecommerce_callcenter_agent.agent.state import AgentState

#: Built by ``scripts/ingest_policy.py``. Named here so the one place that opens it
#: is the one place that knows where it lives.
_POLICY_INDEX = Path(__file__).resolve().parents[3].parent / "outputs" / "rag" / "index.json"


_FOLLOW_UP = re.compile(
    r"^(?:vay|the|con|voi|luc do|truoc do)\b"
    r"|\b(?:no|cai do|don do|may do|san pham do|y do)\b"
)
_LEADING_FILLER = re.compile(
    r"^(?:(?:da|chao)[\s,:-]+)*(?:(?:cho\s+(?:em|anh|chi|minh|toi)\s+hoi)"
    r"|(?:xin\s+hoi)|(?:cho\s+hoi)"
    r"|(?:(?:em|anh|chi|minh|toi)\s+(?:muon|can)\s+(?:hoi|biet)))"
    r"[\s,:;-]*"
)
_TRAILING_FILLER = re.compile(
    r"(?:\s+(?:a|nha|nhe|giup\s+(?:em|minh|toi)|voi|la\s+gi|nhu\s+the\s+nao|"
    r"the\s+nao|ra\s+sao|duoc\s+khong|co\s+duoc\s+khong))+\s*[?.!,;:]*$"
)
_FOLLOW_UP_LEAD = re.compile(r"^(?:vay|the|con|voi|luc do|truoc do)\b[\s,:;-]*")
_ORDER_SCOPE = re.compile(
    r"\b(?:don (?:nay|do|hang|mua|dat|tao))\b"
)
_DEFECT_REPORT = re.compile(
    r"\b(?:loi (?:ky thuat|nha san xuat|tu nha may|nguon|motor|bo mach)|"
    r"khong (?:len nguon|bat len|khoi dong)|bat khong len nguon)\b"
)
_REMEDY_TOPIC = re.compile(r"\b(?:doi (?:may|moi|tra|hang)|bao hanh|sua |xu ly)\b")
_ORDER_CONFIRMATION = re.compile(
    r"(?:(?:ok|oke|dong y|duoc|vay|da|uh|u|vang)[\s,;:]+)?"
    r"(?:len don|chot don|dat hang|tao don)"
    r"(?:[\s,;:]+(?:giup (?:em|anh|chi|minh|toi)|cho (?:em|anh|chi|minh|toi)|nhe|nha|a))?"
    r"[\s.!?]*"
)


def _fold(text: str) -> str:
    folded = []
    for original in text:
        for char in unicodedata.normalize("NFD", original.lower().replace("đ", "d")):
            if unicodedata.category(char) != "Mn":
                folded.append(char)
    return "".join(folded)


def _remove_folded_match(text: str, pattern: re.Pattern, *, leading: bool) -> str:
    """Apply an accent-insensitive regex to original text without losing its accents."""
    folded, offsets = [], []
    for index, original in enumerate(text):
        for char in unicodedata.normalize("NFD", original.lower().replace("đ", "d")):
            if unicodedata.category(char) != "Mn":
                folded.append(char)
                offsets.append(index)
    match = pattern.search("".join(folded))
    if match is None or not offsets:
        return text
    if leading and match.start() != 0:
        return text
    start = offsets[match.start()] if match.start() < len(offsets) else len(text)
    end = offsets[match.end() - 1] + 1 if match.end() else start
    if leading:
        text = text[end:]
    else:
        text = text[:start]
    return " ".join(text.split()).strip(" ,;:-!? .")


def simplify_search_text(text: str) -> str:
    """Remove generic conversational wrappers; retain query terms and explicit facts."""
    query = " ".join(text.split())
    query = _remove_folded_match(query, _LEADING_FILLER, leading=True)
    for _ in range(3):
        simplified = _remove_folded_match(query, _TRAILING_FILLER, leading=False)
        if simplified == query:
            break
        query = simplified
    query = query.strip(" ,;:-!? .")
    return query or text.strip()


def _current_user_message(state: AgentState) -> HumanMessage:
    matches = [message for message in state["messages"]
               if isinstance(message, HumanMessage)
               and message.additional_kwargs.get("turn_id") == state["turn_id"]]
    if not matches:
        try:
            context = get_runtime().context
        except RuntimeError:
            context = None
        if context is not None and context.final_continuation:
            matches = [message for message in reversed(state["messages"])
                       if isinstance(message, HumanMessage)
                       and (message.additional_kwargs.get("visibility") in {"public", "conversation"}
                            or _resolved_scope(state) is not None)
                       and isinstance(message.content, str) and message.content.strip()][:1]
    if len(matches) != 1 or not isinstance(matches[0].content, str):
        raise ValueError("current_turn_message_missing_or_ambiguous")
    return matches[0]


def policy_query(state: AgentState) -> str:
    """Strip generic chat wrappers and resolve elliptical follow-ups from sourced turns."""
    current = _current_user_message(state)
    question = current.content.strip()
    if not question:
        raise ValueError("current_turn_message_empty")
    simplified = simplify_search_text(question)
    folded = _fold(question)
    follow_up = bool(_FOLLOW_UP.search(folded))
    if not follow_up and not _REMEDY_TOPIC.search(folded):
        return simplified

    previous = [message for message in state["messages"]
                if isinstance(message, HumanMessage)
                and message is not current
                and message.additional_kwargs.get("turn_id") != state["turn_id"]
                and (message.additional_kwargs.get("visibility") in {"public", "conversation"}
                     or (message.additional_kwargs.get("visibility") == "private"
                         and _resolved_scope(state) is not None))
                and isinstance(message.content, str) and message.content.strip()]
    previous = previous[-2:]
    if not follow_up:
        previous = [message for message in previous[-1:] if _DEFECT_REPORT.search(_fold(message.content))]
    if not previous:
        return question if follow_up else simplified
    context_queries = []
    for message in previous:
        prior = simplify_search_text(message.content)
        if prior and prior not in context_queries:
            context_queries.append(prior[:320])
    follow_up = _remove_folded_match(simplified, _FOLLOW_UP_LEAD, leading=True)
    parts = [*context_queries, follow_up]
    return " ".join(part for part in parts if part).strip() or question


def _skip_automatic_policy(state: AgentState) -> bool:
    """Avoid a policy lookup for a standalone order confirmation.

    No control route overrides this: the escape hatch is the ``policy_search`` tool, which
    takes a query and so asks a better question than a blanket refresh would.

    The turn that opens a call has no customer words to search with, so it skips as well.
    """
    try:
        context = get_runtime().context
    except RuntimeError:
        context = None
    if context is not None and getattr(context, "opening_call", False):
        return True
    return bool(_ORDER_CONFIRMATION.fullmatch(_fold(_current_user_message(state).content.strip())))


def _resolved_scope(state: AgentState) -> dict | None:
    identity = state.get("identity") or {}
    customer_ref = identity.get("customer_ref")
    if identity.get("status") != "resolved" or not isinstance(customer_ref, str) or not customer_ref:
        return None
    return {"session_id": state["session_id"], "customer_ref": customer_ref}


def retrieval_projection(state: AgentState) -> dict:
    """What the model may see of the context this node loaded, minus customer memory.

    It lives here, beside the node that writes the group, so that the shape the prompt
    receives and the shape retrieval produces cannot drift apart: a branch added to the
    state group is not in the prompt until this function says so.

    Policy is public: it is the same for every caller, so it goes to the prompt whole.
    The three private branches -- profile, episodic, commerce -- do not: they are composed
    and budgeted by ``agent.brief.compact_call_brief``. ``status`` stays here because the
    model has to be able to tell "nothing recalled" from "the lookup failed".
    """
    from ecommerce_callcenter_agent.agent.policy_budget import prompt_view

    retrieval = state["retrieval_context"]
    status = retrieval["status"]
    policy = retrieval["policy"] or {}
    policy_view = {"items": [prompt_view(item) for item in policy.get("items") or []]}
    if (policy.get("budget") or {}).get("general_policy_only"):
        policy_view["scope"] = "general_policy_only"
    return {"policy": policy_view,
            # Only what tells "nothing found" from "the lookup failed": the turn ids,
            # scopes and sources are the node's bookkeeping, not facts for the reply.
            "status": {key: value for key, value in status.items()
                       if key.endswith("_status") or (key == "errors" and value)}}


def retrieval_needed(state: AgentState) -> bool:
    """Route once per user turn. Nothing the model can call refreshes this on demand."""
    retrieval = state["retrieval_context"]
    status = retrieval["status"]
    if status.get("policy_turn_id") != state["turn_id"]:
        return True
    scope = _resolved_scope(state)
    if scope is None:
        return False
    if status.get("episodic_scope") != scope:
        return True
    return status.get("profile_turn_id") != state["turn_id"]


def _explicit_perception_dates(state: AgentState, current_message: str) -> dict[str, date]:
    """Accept a perceived date only when its exact absolute date appears in sourced text."""
    allowed = {
        "order_created_at": re.compile(r"\b(?:dat|tao|mua|don (?:ngay|hom))\b"),
        "received_at": re.compile(r"\b(?:nhan|giao)\b"),
        "requested_at": re.compile(r"\b(?:yeu cau|de nghi|bao doi|gui yeu cau)\b"),
    }
    out = {}
    for entity in (state.get("perception") or {}).get("entities", []):
        name = entity.get("name")
        source_text = entity.get("source_text")
        value = entity.get("value")
        if (name not in allowed or entity.get("source_turn_id") != state["turn_id"]
                or not isinstance(source_text, str) or source_text not in current_message
                or not allowed[name].search(_fold(source_text))
                or not isinstance(value, str)):
            continue
        if name == "order_created_at" and re.search(r"\b(?:nhan|giao)\b", _fold(source_text)):
            continue
        match = re.search(r"(?<!\d)(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?!\d)",
                          source_text)
        if not match:
            continue
        try:
            parsed = (date.fromisoformat(match[1]) if "-" in match[1]
                      else date(int(match[1].split("/")[2]),
                                int(match[1].split("/")[1]),
                                int(match[1].split("/")[0])))
        except ValueError:
            continue
        if parsed.isoformat() == value and parsed <= date.fromisoformat(state["call_date"]):
            out[name] = parsed
    return out


#: "đơn tạo ngày 30/9", "nhận hàng hôm 2/10": the event word, then a day/month the customer
#: said (after spoken numbers are written as digits). The event word decides which date it is.
_DATE_EVENT = r"don|dat|tao|mua|nhan|giao|yeu cau|bao doi|gui yeu cau"
_STATED_DATE = re.compile(
    rf"\b(?P<event>{_DATE_EVENT})\b(?:(?!\b(?:{_DATE_EVENT})\b)[^,.;?]){{0,25}}?"
    r"(?:ngay|hom|mung|vao)?\s*(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{4}))?(?!\d)")
_EVENT_FIELD = {"don": "order_created_at", "dat": "order_created_at", "tao": "order_created_at",
                "mua": "order_created_at", "nhan": "received_at", "giao": "received_at",
                "yeu cau": "requested_at", "bao doi": "requested_at",
                "gui yeu cau": "requested_at"}


def _stated_dates(text: str, call_date: str) -> dict[str, date]:
    """Dates the customer said, tied to the event they named, year inferred from the call.

    Customers say "ngày ba mươi tháng chín", never the year. These are the customer's own
    words -- the parameters of their question, hypothetical or not -- and they pick which
    policy version applies. A date later than the call belongs to the previous year.
    """
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

    today = date.fromisoformat(call_date)
    out: dict[str, date] = {}
    for match in _STATED_DATE.finditer(_fold(canonical(text or ""))):
        field = _EVENT_FIELD[match["event"]]
        year = int(match["y"]) if match["y"] else today.year
        try:
            parsed = date(year, int(match["m"]), int(match["d"]))
        except ValueError:
            continue
        if not match["y"] and parsed > today:
            try:
                parsed = parsed.replace(year=year - 1)
            except ValueError:
                continue
        out.setdefault(field, parsed)
    return out


def _policy_context(query: str, state: AgentState):
    from ecommerce_callcenter_agent.rag.schemas import PolicyContext

    # The RAG applicability layer resolves explicit order dates from this sourced query.
    # The only unconditional date is the host-provided business date.
    scope = "order" if _ORDER_SCOPE.search(_fold(query)) else "general"
    current = _current_user_message(state)
    dates = {**_stated_dates(current.content, state["call_date"]),
             **_explicit_perception_dates(state, current.content)}
    return PolicyContext(call_date=state["call_date"], scope=scope,
                         order_created_at=dates.get("order_created_at"),
                         received_at=dates.get("received_at"),
                         requested_at=dates.get("requested_at"))


#: Retrieval mode, declared rather than discovered. ``jina-v3 hybrid`` is the configuration
#: the benchmark chose and remains the target; ``linked`` is lexical, needs no model, and is
#: what runs until the encoder is installed.
#:
#: There is deliberately no silent fallback from one to the other. A run whose retrieval
#: mode depended on which packages happened to be importable is a run whose numbers cannot
#: be reproduced or compared -- and the difference between the two modes is exactly the
#: kind of thing that would be mistaken for a memory effect in an A/B.
POLICY_MODE_ENV = "SUDO_POLICY_MODE"
DEFAULT_POLICY_MODE = "linked"


def _default_policy_search():
    """The search callable and the name of the mode it implements.

    Raises when the configured mode cannot be built. Falling back would hide a missing
    encoder behind a quietly different retrieval strategy.
    """
    mode = os.environ.get(POLICY_MODE_ENV, DEFAULT_POLICY_MODE).strip().lower()
    if mode == "off":
        # A diagnostic setting, not a deployment one. The policy branch issues no query
        # and the turn records ``policy_mode: off`` -- there is no path by which this
        # becomes a quiet degradation that a later reader mistakes for retrieval working.
        return None, "off"
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index

    ensure_policy_index(_POLICY_INDEX)
    if mode == "linked":
        from ecommerce_callcenter_agent.rag.search import PolicySearch

        return PolicySearch(_POLICY_INDEX, method="linked"), "linked"
    if mode in ("hybrid", "dense"):
        from ecommerce_callcenter_agent.rag.selected import SELECTED_MODEL, search_rag

        def search(query, **kwargs):
            return search_rag(query, mode=mode, **kwargs)

        return search, f"{SELECTED_MODEL}-{mode}"
    raise ValueError(
        f"{POLICY_MODE_ENV}={mode!r} is not a retrieval mode; use linked, hybrid or dense")


def _search_policy(search, query: str, context):
    from ecommerce_callcenter_agent.rag.schemas import AccessContext

    if hasattr(search, "search_policy"):
        return search.search_policy(query, context=context, top_k=5,
                                    access_context=AccessContext())
    return search(query, context=context, top_k=5, access_context=AccessContext())


def _general_policy_result(search, query: str, context, result):
    """Recover public baseline rules when only the requested entity lacks evidence."""
    from ecommerce_callcenter_agent.agent.return_window import CUTOVER
    from ecommerce_callcenter_agent.rag.applicability import comparison_query, resolve_context
    from ecommerce_callcenter_agent.rag.schemas import PolicyContext

    text = _fold(query)
    if _DEFECT_REPORT.search(text) and result.status in {"ok", "needs_context", "no_result"}:
        ids = {"DT-05", "DT-OLD-05"}
        if not any(hit.chunk.chunk_id in ids for hit in result.items):
            scope = resolve_context(query, context)
            comparison = scope.order_created_at is None and scope.call_date >= CUTOVER
            baseline = PolicyContext(scope.call_date, order_created_at=scope.order_created_at)
            lookup = "Chính sách đổi mới sản phẩm khi trung tâm bảo hành xác nhận lỗi nhà sản xuất"
            if comparison:
                lookup += " so với bản cũ và hiện hành"
            fallback = _search_policy(search, lookup, baseline)
            if fallback.status == "ok" and any(hit.chunk.chunk_id in ids for hit in fallback.items):
                return fallback
    if result.status not in {"needs_context", "no_result"} or result.reason not in {
        "missing_entity", "missing_entity_context",
    }:
        return None
    context = resolve_context(query, context)
    if context.scope != "general" or context.order_created_at or comparison_query(query):
        return None
    warranty = bool(re.search(r"\bbao hanh\b", text))
    returns = bool(re.search(r"\b(?:doi tra|doi size|doi mau|tra hang|hoan tien)\b", text))
    if warranty == returns:
        return None
    general_query = (
        "Phạm vi bảo hành lỗi kỹ thuật hao mòn linh kiện phụ kiện điều kiện bảo hành"
        if warranty else "Thời hạn và điều kiện đổi trả sản phẩm hoàn tiền"
    )
    fallback = _search_policy(search, general_query, context)
    if fallback.status == "ok":
        return fallback
    return None


def _public_result(result) -> tuple[list[dict], list[dict]]:
    """Project only accessible SearchHits into model-facing items and source metadata."""
    items, sources = [], []
    if result.status != "ok":
        return items, sources
    for hit in result.items:
        chunk = hit.chunk
        # Defense in depth: the search API already projects access-safe chunks.
        if chunk.classification == "restricted" or not chunk.content:
            continue
        from ecommerce_callcenter_agent.rag.schemas import model_visible_metadata
        item = {
            "chunk_id": chunk.chunk_id, "title": chunk.title,
            "document_title": chunk.document_title, "content": chunk.content,
            "source": chunk.source, "version": chunk.version,
            "classification": chunk.classification, "score": hit.score,
            "metadata": model_visible_metadata(chunk.metadata),
        }
        items.append(item)
        sources.append({"chunk_id": chunk.chunk_id, "source": chunk.source,
                        "document_title": chunk.document_title, "version": chunk.version})
    return items, sources


def _empty_private_context(retrieval: dict) -> dict:
    context = dict(retrieval)
    context["episodic"] = {"items": [], "sources": [], "snapshot_scope": None}
    context["profile"] = {"data": {}, "customer_ref": None, "version": None,
                          "must_not_ask": [], "stale_warnings": [], "open_questions": []}
    context["commerce"] = {"quotes_history": [], "orders": [], "journeys": []}
    return context


def _normalize_private_patch(value: dict, scope: dict, source: str) -> dict:
    patch = dict(value)
    if "episodic" in patch:
        episodic = dict(patch["episodic"])
        episodic.setdefault("snapshot_scope", scope)
        episodic.setdefault("items", [])
        episodic.setdefault("sources", [])
        patch["episodic"] = episodic
    if "profile" in patch:
        profile = dict(patch["profile"])
        profile.setdefault("data", {})
        profile.setdefault("customer_ref", scope["customer_ref"])
        profile.setdefault("version", None)
        profile.setdefault("must_not_ask", [])
        profile.setdefault("stale_warnings", [])
        profile.setdefault("open_questions", [])
        patch["profile"] = profile
    patch["source"] = source
    return patch


def _address_as_token(profile: dict, runtime_context) -> dict:
    """A remembered address reaches the model as a vault token, never as the address.

    Memory keeps the delivery address as the customer said it; what is read back into the
    prompt is the same masked form a labelled address has when it is said, and it turns back
    into the address only in the customer's own reply.
    """
    trust = getattr(runtime_context, "trust", None)
    entry = ((profile or {}).get("data") or {}).get("address")
    if trust is None or not isinstance(entry, dict) or not isinstance(entry.get("value"), str):
        return profile
    data = {**profile["data"], "address": {**entry, "value": trust.vault.token(entry["value"], "ADDR")}}
    return {**profile, "data": data}


async def _refresh_commerce_quotes(state: AgentState, context, commerce: dict) -> dict:
    """Check past quotes against the same commerce session that owns current orders."""
    from ecommerce_callcenter_agent.agent.brief import MAX_QUOTES
    from ecommerce_callcenter_agent.agent.nodes.tool import _prepare_arguments
    from ecommerce_callcenter_agent.memory.freshness import check_products_freshness

    client = getattr(context, "crm_client", None)
    if client is None or not commerce.get("quotes_history"):
        return commerce
    quotes = [dict(quote) for quote in commerce["quotes_history"] if isinstance(quote, dict)]
    for quote in quotes:
        quote["promo_still_active"] = None
    skus = list(dict.fromkeys(quote.get("sku") for quote in quotes if isinstance(quote.get("sku"), str)))
    skus = skus[:MAX_QUOTES]
    promo_skus = {quote.get("sku") for quote in quotes if quote.get("promo_code")}

    async def read(name: str, sku: str) -> tuple[tuple[str, str], dict]:
        args, trusted = _prepare_arguments(state, context, name, {"sku": sku, "on": state["call_date"]})
        if name == "pricing_get_quote" and not args.get("customer_phone"):
            return (name, sku), {}
        result = await client.call_tool(name, args, trusted_context=trusted, timeout=0.4)
        return (name, sku), result.data if result.ok and isinstance(result.data, dict) else {}

    requests = [read("inventory_check", sku) for sku in skus]
    requests.extend(read("pricing_get_quote", sku) for sku in skus if sku in promo_skus)
    try:
        results = await asyncio.wait_for(asyncio.gather(*requests, return_exceptions=True), timeout=0.5)
    except TimeoutError:
        results = []
    observed = dict(result for result in results if isinstance(result, tuple))
    warnings = check_products_freshness(
        quotes, call_date=state["call_date"], max_skus=MAX_QUOTES,
        inventory_fn=lambda sku, **_: observed.get(("inventory_check", sku), {}),
        quote_fn=lambda sku, **_: observed.get(("pricing_get_quote", sku), {}),
    )
    return {**commerce, "quotes_history": quotes,
            "stale_warnings": list(dict.fromkeys([*(commerce.get("stale_warnings") or []), *warnings]))}


async def retrieval_node(state: AgentState) -> dict:
    """Run policy search and independent memory branches; never call an LLM here."""
    runtime = get_runtime()
    runtime_context = runtime.context if runtime else None
    skip_policy = _skip_automatic_policy(state)
    search = getattr(runtime_context, "policy_search", None)
    policy_mode = "injected" if search is not None else None
    if search is None and not skip_policy:
        search, policy_mode = _default_policy_search()
        if search is None:
            # Mode ``off``. Treated exactly like a non-policy turn so no second code path
            # exists, but given its own status so a run can never be read as one where
            # retrieval ran and found nothing.
            skip_policy = True

    retrieval = dict(state["retrieval_context"])
    policy_status = "error"
    policy_reason = None
    policy_count = 0
    if skip_policy:
        retrieval["policy"] = {"items": [], "sources": [],
                               "refreshed_for_turn_id": None,
                               "budget": {"mode": policy_mode or "skipped", "kept": 0,
                                          "tokens": 0, "complete": True}}
        policy_status = "disabled" if policy_mode == "off" else "skipped_non_policy"
    else:
        try:
            query = policy_query(state)
            context = _policy_context(query, state)
            started = time.perf_counter()
            result = _search_policy(search, query, context)
            fallback = _general_policy_result(search, query, context, result)
            search_ms = round((time.perf_counter() - started) * 1000, 1)
            items, sources = _public_result(fallback or result)
            # Policy gets its own budget, separate from the Call Brief's. The two blocks
            # sit side by side in the prompt and compete for nothing: a policy condition
            # dropped to make room for a profile fact would be the wrong trade.
            packed, policy_meta = pack_policy(items, budget=POLICY_BUDGET_TOKENS)
            policy_meta["search_ms"] = search_ms
            policy_meta["mode"] = policy_mode
            if fallback is not None:
                policy_meta["general_policy_only"] = True
            retrieval["policy"] = {
                "items": packed,
                # Sources stay whole. They are short, and they are how the agent can name
                # a document it was shown only part of.
                "sources": sources,
                "refreshed_for_turn_id": state["turn_id"],
                "budget": policy_meta,
            }
            policy_count = len(packed)
            policy_status = "partial" if fallback is not None else result.status
            policy_reason = result.reason
        except Exception as error:  # noqa: BLE001 - retrieval failure must not stale-feed policy
            retrieval["policy"] = {"items": [], "sources": [],
                                   "refreshed_for_turn_id": None}
            policy_reason = type(error).__name__

    scope = _resolved_scope(state)
    memory = getattr(runtime_context, "memory", None) if runtime_context else None
    errors = []
    branch_results = {
        "policy": {"status": policy_status, "count": policy_count,
                   "reason": policy_reason},
        "episodic": {"status": "not_applicable" if scope is None else "not_configured"},
        "profile": {"status": "not_applicable" if scope is None else "not_configured"},
    }

    if scope is None:
        retrieval = _empty_private_context(retrieval)
        episodic_attempt = None
        profile_turn = None
    else:
        prior_status = state["retrieval_context"]["status"]
        prior_episodic = state["retrieval_context"].get("episodic") or {}
        scope_changed = prior_status.get("episodic_scope") != scope
        if scope_changed:
            retrieval = _empty_private_context(retrieval)

        episodic_attempt = scope
        profile_turn = state["turn_id"]
        episodic_already_loaded = (not scope_changed
                                   and prior_episodic.get("snapshot_scope") == scope)
        source = getattr(memory, "source_name", "memory") if memory is not None else None
        if memory is not None:
            if episodic_already_loaded:
                branch_results["episodic"] = {"status": "snapshot_reused",
                                               "source": source,
                                               "count": len(prior_episodic.get("items", []))}
            else:
                try:
                    loader = getattr(memory, "load_episodic_snapshot", None)
                    if loader is None:
                        from ecommerce_callcenter_agent.agent.memory import recall_episodic_patch
                        patch = recall_episodic_patch(state, memory)
                    else:
                        patch = loader(state["session_id"], scope["customer_ref"],
                                       state["call_date"])
                    if patch is not None:
                        normalized = _normalize_private_patch(
                            {"episodic": patch.get("episodic", patch)}, scope, source or "memory")
                        retrieval["episodic"] = normalized["episodic"]
                        branch_results["episodic"] = {
                            "status": "loaded", "source": source or "memory",
                            "count": len(normalized["episodic"].get("items", []))}
                    else:
                        branch_results["episodic"] = {"status": "not_configured"}
                except Exception as error:  # noqa: BLE001 - independent branch degradation
                    retrieval["episodic"] = {"items": [], "sources": [],
                                               "snapshot_scope": None}
                    branch_results["episodic"] = {"status": "error",
                                                   "reason": type(error).__name__}
                    errors.append(f"episodic:{type(error).__name__}")
            try:
                refresher = getattr(memory, "refresh_profile", None)
                if refresher is None:
                    from ecommerce_callcenter_agent.agent.memory import recall_profile_patch
                    patch = recall_profile_patch(state, memory)
                else:
                    patch = refresher(scope["customer_ref"], state["call_date"])
                if patch is not None:
                    normalized = _normalize_private_patch(
                        {"profile": patch.get("profile", patch),
                         **({"commerce": patch["commerce"]} if "commerce" in patch else {})},
                        scope, source or "memory")
                    retrieval["profile"] = _address_as_token(
                        normalized["profile"], runtime_context)
                    if "commerce" in normalized:
                        retrieval["commerce"] = await _refresh_commerce_quotes(
                            state, runtime_context, normalized["commerce"])
                    branch_results["profile"] = {
                        "status": "refreshed", "source": source or "memory",
                        "version": normalized["profile"].get("version")}
                else:
                    retrieval["profile"] = _empty_private_context(retrieval)["profile"]
                    retrieval["commerce"] = _empty_private_context(retrieval)["commerce"]
                    branch_results["profile"] = {"status": "not_configured"}
            except Exception as error:  # noqa: BLE001 - profile refresh is independent
                retrieval["profile"] = _empty_private_context(retrieval)["profile"]
                retrieval["commerce"] = _empty_private_context(retrieval)["commerce"]
                branch_results["profile"] = {"status": "error",
                                              "reason": type(error).__name__}
                errors.append(f"profile:{type(error).__name__}")
        elif episodic_already_loaded:
            branch_results["episodic"] = {
                "status": "snapshot_reused", "source": "previous_snapshot",
                "count": len(prior_episodic.get("items", []))}
        else:
            retrieval["episodic"] = {"items": [], "sources": [],
                                      "snapshot_scope": None}
        # A memory-free runtime must not reuse private data from a prior runtime/config.
        if memory is None:
            retrieval["profile"] = _empty_private_context(retrieval)["profile"]
            retrieval["commerce"] = _empty_private_context(retrieval)["commerce"]

    if policy_status == "error":
        errors.append(f"policy:{policy_reason or 'unknown'}")
    orchestration = {
        **state["orchestration"], "next_action": None,
        "step_count": state["orchestration"]["step_count"] + 1,
        "last_result": {
            "node": "retrieval", "ok": policy_status != "error",
            "status": policy_status, **branch_results,
        },
    }
    return {
        "retrieval_context": {
            **retrieval,
            "status": {
                "policy_turn_id": state["turn_id"],
                "episodic_scope": episodic_attempt,
                "profile_turn_id": profile_turn,
                "errors": errors,
                **{f"{name}_status": value["status"]
                   for name, value in branch_results.items()},
                **({"episodic_source": branch_results["episodic"]["source"]}
                   if branch_results["episodic"].get("source") else {}),
                **({"profile_source": branch_results["profile"]["source"]}
                   if branch_results["profile"].get("source") else {}),
            },
        },
        "orchestration": orchestration,
    }
