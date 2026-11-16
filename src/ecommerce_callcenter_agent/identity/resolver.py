"""Look up CRM seed records by channel identifiers; no authentication workflow."""
from __future__ import annotations

from ecommerce_callcenter_agent.agent.contracts import IdentityResult
from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext


def _result(status, reason, identifiers, prior, matches=None):
    matches = matches or []
    ref = matches[0]["customer_id"] if status == "resolved" else None
    return IdentityResult(
        identity_status=status, customer_ref=ref, reason=reason,
        identifiers=dict(identifiers), matches=matches,
        identity_changed=bool(prior and prior.customer_ref and prior.customer_ref != ref),
    )


async def resolve_identity(identifiers: dict[str, str],
                           prior_identity: IdentityResult | None,
                           crm_client) -> IdentityResult:
    if any(k not in {"phone", "zalo_id", "fb_id"} or not isinstance(v, str) or not v.strip()
           for k, v in identifiers.items()):
        raise ValueError("Invalid CRM lookup identifiers")
    if not identifiers:
        return _result("unresolved", "no_identifier", identifiers, prior_identity)
    if crm_client is None:
        return _result("error", "lookup_failed", identifiers, prior_identity)

    # BTC combines supplied identifiers with OR, not AND. Query each separately
    # and intersect customer IDs so a shared phone can be narrowed by another ID.
    groups = []
    for kind, value in identifiers.items():
        try:
            outcome = await crm_client.call_tool(
                "crm.get_customer", {kind: value},
                trusted_context=TrustedContext("identity: CRM seed lookup"),
            )
        except Exception:
            return _result("error", "lookup_failed", identifiers, prior_identity)
        if not outcome.ok or not isinstance(outcome.data, dict):
            return _result("error", "lookup_failed", identifiers, prior_identity)
        payload = outcome.data
        if payload.get("found") is False:
            groups.append({})
            continue
        if payload.get("found") is not True:
            return _result("error", "lookup_failed", identifiers, prior_identity)
        records = payload.get("candidates") if payload.get("ambiguous") is True else [payload]
        if not isinstance(records, list) or not records:
            return _result("error", "lookup_failed", identifiers, prior_identity)
        group = {}
        for record in records:
            if not isinstance(record, dict):
                return _result("error", "lookup_failed", identifiers, prior_identity)
            ref = record.get("customer_id")
            if not isinstance(ref, str) or not ref.strip() or ref in group:
                return _result("error", "lookup_failed", identifiers, prior_identity)
            group[ref] = {key: item for key, item in record.items()
                          if key not in {"found", "ambiguous"} and not key.startswith("_")}
        groups.append(group)

    # A chat account the CRM has never seen is not evidence against the phone the customer
    # just gave: it is a channel not linked yet. Only a phone miss, or a channel that is
    # known and belongs to someone else (empty intersection below), is "not found".
    kinds = list(identifiers)
    phone_found = "phone" in kinds and bool(groups[kinds.index("phone")])
    if phone_found:
        groups = [group for kind, group in zip(kinds, groups) if group or kind == "phone"]
    if any(not group for group in groups):
        return _result("not_found", "not_found", identifiers, prior_identity)
    common = set(groups[0]).intersection(*(set(group) for group in groups[1:]))
    if not common:
        return _result("not_found", "conflicting_identifiers", identifiers, prior_identity)
    matches = []
    for ref in groups[0]:
        if ref in common:
            merged = {}
            for group in groups:
                merged.update(group[ref])
            matches.append(merged)
    if len(matches) > 1:
        return _result("ambiguous", "multiple_candidates", identifiers, prior_identity, matches)
    return _result("resolved", "resolved", identifiers, prior_identity, matches)
