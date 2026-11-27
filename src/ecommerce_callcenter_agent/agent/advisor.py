"""A hint, not an action: which looked-up product fits what the customer said.

When the customer states needs (room size, a small child, a budget) the agent tends to
list several machines and move on, so the call ends with nothing chosen and nothing quoted
-- and memory, which keeps only prices actually read out, has nothing to carry over.

The host ranks the products this call already looked up in the catalog against a
declared table of needs and puts the result in the data block as ``shop_suggestion``
(``suggestion``): the best fit and why, what the others miss, a tie, or that nothing fits.
The model words the advice and quotes the product with the pricing tool; the comparison
against the customer's needs is the host's. ``recommendation`` is the same ranking reduced to
one product, which the guards and memory use.

Needs come from the customer's own words this call (working memory) or the profile memory
of earlier calls. Nothing here is specific to a product line: a category whose catalog
items lack an attribute is simply not filtered on it.
"""
from __future__ import annotations

from typing import Any

#: need slot -> (catalog attribute, test). A need with no matching attribute is ignored.
NEED_TABLE = {
    "room_area_m2": ("room_area_m2", lambda attribute, need: attribute >= need),
    "has_children": ("child_safe_lock", lambda attribute, need: bool(attribute) or not need),
}
BUDGET_TOLERANCE = 1.10   # a product up to 10% over budget may still be the best fit
MAX_LISTED = 5            # products listed as missing a need: enough to be honest, short for the prompt


def _needs(state: dict) -> dict[str, Any]:
    from ecommerce_callcenter_agent.agent.working import room_area_matches_topic, working_projection

    needs: dict[str, Any] = {}
    facts = ((state.get("call_brief") or {}).get("profile_facts") or {})
    for name in (*NEED_TABLE, "budget_vnd"):
        value = facts.get(name)
        if isinstance(value, dict):
            value = value.get("value")
        if value is not None:
            needs[name] = value
    projection = working_projection(state)
    for group in ("stated", "confirmed"):
        for name, value in (projection.get(group) or {}).items():
            if name in NEED_TABLE or name == "budget_vnd":
                needs[name] = value
    if not room_area_matches_topic(state):
        needs.pop("room_area_m2", None)
    # This turn's own words, as read (the model's extraction once merged in): a need said
    # now is not in working memory until the turn ends.
    turn_id = state.get("turn_id")
    for entity in (state.get("perception") or {}).get("entities") or []:
        name = entity.get("name")
        if (name in NEED_TABLE or name == "budget_vnd") and entity.get("value") is not None \
                and entity.get("source_turn_id") == turn_id:
            needs[name] = entity["value"]
    return needs


def _catalog_items(state: dict) -> list[dict]:
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    items: dict[str, dict] = {}
    for event in tool_events(state):
        if event["name"] == "catalog_search" and event["ok"]:
            for item in (event["data"] or {}).get("items") or []:
                if isinstance(item, dict) and isinstance(item.get("sku"), str):
                    items[item["sku"]] = item
    return [item for item in items.values()
            if not (item.get("attributes") or {}).get("discontinued")
            and not (item.get("attributes") or {}).get("bundle_of")]


def advice_check(state: dict, sku: str | None) -> dict | None:
    """A fact for the model: which stated need the product under discussion does not meet.

    Not a decision. The product the agent is advising is checked against the needs the
    customer stated (this call or remembered), on the catalogue's own attributes; when one
    is unmet, the check says which, and which product looked up this call meets them all.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    parent = resolver.parent_of(sku) if sku else None
    product = resolver.product(parent) if parent else None
    needs = _needs(state)
    if not product or not needs:
        return None
    attributes = product.get("attributes") or {}
    unmet = []
    for need, (attribute, test) in NEED_TABLE.items():
        if need in needs and attribute in attributes:
            try:
                if not test(attributes[attribute], needs[need]):
                    unmet.append(f"{need} -> {attribute}={attributes[attribute]}")
            except TypeError:
                continue
    if not unmet:
        return None
    check = {"product": product.get("name"), "unmet_needs": unmet}
    pick = recommendation(state)
    if pick and pick["sku"] != parent:
        check["meets_all_looked_up"] = pick.get("name")
    return check


def _fit(item: dict, needs: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``(attributes that met a stated need, needs this product misses)`` on catalog attributes."""
    attributes = item.get("attributes") or {}
    matched, unmet = [], []
    for need, (attribute, test) in NEED_TABLE.items():
        if need not in needs or attribute not in attributes:
            continue
        try:
            ok = test(attributes[attribute], needs[need])
        except TypeError:
            continue
        if ok:
            matched.append(attribute)
        else:
            unmet.append(f"{need} -> {attribute}={attributes[attribute]}")
    return matched, unmet


def suggestion(state: dict, *, category: str | None = None) -> dict | None:
    """What the catalog check says fits the customer's stated needs, as data for the model.

    The host compares the products looked up in this call with the stated needs on the
    catalog's own attributes and says what it found: the best fit and why, which products
    miss which need, a tie, or that nothing fits. The model words the advice; it is not asked
    to do the comparison, which is where it recommended a machine without the child lock to a
    family with a small child. None when there is nothing to compare (no stated need, no
    looked-up product, or no attribute the need table can test).
    """
    needs = _needs(state)
    items = _catalog_items(state)
    if category:
        items = [item for item in items if item.get("category") == category]
    if not needs or not items:
        return None
    rows = [(item, *_fit(item, needs)) for item in items]
    if not any(matched or unmet for _, matched, unmet in rows):
        return None
    budget = needs.get("budget_vnd")
    fitting = [(item, matched) for item, matched, unmet in rows if not unmet]
    not_fitting = [{"name": item.get("name"), "unmet_needs": unmet}
                   for item, _, unmet in rows if unmet]
    result: dict[str, Any] = {"best": None, "not_fitting": not_fitting[:MAX_LISTED]}

    def rank(entry):
        item, matched = entry
        price = item.get("list_price_vnd") or 0
        within = budget is None or price <= budget * BUDGET_TOLERANCE
        # Within budget first, then the most needs evidenced, then the cheaper machine.
        return (not within, -len(matched), price)

    if fitting:
        fitting.sort(key=rank)
        best, matched = fitting[0]
        tied = [entry for entry in fitting if rank(entry) == rank(fitting[0])]
        if len(tied) > 1:
            result["ties"] = [entry[0].get("name") for entry in tied]
        else:
            price = best.get("list_price_vnd") or 0
            result["best"] = {"sku": best["sku"], "name": best.get("name"),
                              "list_price_vnd": price, "matched_needs": matched}
            if budget is not None and price > budget * BUDGET_TOLERANCE:
                result["over_budget_vnd"] = int(price - budget)
    return result


def recommendation(state: dict) -> dict | None:
    """The single best-fitting product among those looked up this call, or None."""
    needs = _needs(state)
    if not needs:
        return None
    items = _catalog_items(state)
    if len(items) < 2:
        return None
    fitting = []
    for item in items:
        attributes = item.get("attributes") or {}
        reasons, fits = [], True
        for need, (attribute, test) in NEED_TABLE.items():
            if need not in needs or attribute not in attributes:
                continue
            try:
                ok = test(attributes[attribute], needs[need])
            except TypeError:
                continue
            fits &= ok
            if ok:
                reasons.append(attribute)
        if fits:
            fitting.append((item, reasons))
    if not fitting:
        return None
    budget = needs.get("budget_vnd")

    def rank(entry):
        item, reasons = entry
        price = item.get("list_price_vnd") or 0
        within = budget is None or price <= budget * BUDGET_TOLERANCE
        # Prefer: within budget, then the most needs evidenced, then the cheaper machine.
        return (not within, -len(reasons), price)

    fitting.sort(key=rank)
    best, reasons = fitting[0]
    if len(fitting) > 1 and rank(fitting[1]) == rank(fitting[0]):
        return None
    if budget is not None and (best.get("list_price_vnd") or 0) > budget * BUDGET_TOLERANCE:
        return None
    return {"sku": best["sku"], "name": best.get("name"), "matched_needs": reasons,
            "needs": {k: v for k, v in needs.items()}}
