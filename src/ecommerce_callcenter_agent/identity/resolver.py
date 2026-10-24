"""Resolve identity using CRM MCP; lookup hints never establish verification."""
from __future__ import annotations

from collections.abc import Sequence

from ecommerce_callcenter_agent.agent.contracts import IdentityResult, PerceptionResult
from ecommerce_callcenter_agent.identity.evidence import IdentityEvidence
from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext


def unresolved(reason: str, prior: IdentityResult | None = None, *, ambiguous=False,
               changed=False) -> IdentityResult:
    return IdentityResult(
        identity_status="ambiguous" if ambiguous else "unverified", customer_ref=None,
        reason=reason, pending_checks=["Cần xác minh người đang liên hệ"] if reason not in (
            "no_identifier", "not_found") else [],
        identity_changed=changed or bool(prior and prior.customer_ref),
    )


async def resolve_identity(identifiers: dict[str, str], perception: PerceptionResult,
                           prior_identity: IdentityResult | None,
                           verification_evidence: Sequence[IdentityEvidence],
                           crm_client) -> IdentityResult:
    PerceptionResult.model_validate(perception)
    if any(k not in {"phone", "zalo_id", "fb_id"} or not isinstance(v, str) or not v.strip()
           for k, v in identifiers.items()):
        raise ValueError("Invalid trusted identifiers")
    if not identifiers:
        return unresolved("no_identifier", prior_identity)
    if crm_client is None:
        return unresolved("lookup_failed", prior_identity)
    try:
        outcome = await crm_client.call_tool(
            "crm.get_customer", identifiers,
            trusted_context=TrustedContext("identity resolver: host-owned lookup"),
        )
    except Exception:
        return unresolved("lookup_failed", prior_identity)
    if not outcome.ok or not isinstance(outcome.data, dict):
        return unresolved("lookup_failed", prior_identity)
    candidate = outcome.data
    if candidate.get("ambiguous") is True:
        return unresolved("multiple_candidates", prior_identity, ambiguous=True)
    if candidate.get("found") is False:
        return unresolved("not_found", prior_identity)
    ref = candidate.get("customer_id")
    if not isinstance(ref, str) or not ref.strip():
        return unresolved("lookup_failed", prior_identity)
    # Conflicting hints must not accidentally resolve to whichever lookup won first.
    channels = candidate.get("identities") or {}
    if any((candidate.get(key) if key == "phone" else channels.get(key)) != value
           for key, value in identifiers.items()):
        return unresolved("verification_required", prior_identity)
    verified = any(isinstance(e, IdentityEvidence) and e.valid() and e.customer_ref == ref
                   for e in verification_evidence)
    if not verified:
        return unresolved("verification_required", prior_identity)
    return IdentityResult(
        identity_status="verified", customer_ref=ref, reason="verified", pending_checks=[],
        identity_changed=bool(prior_identity and prior_identity.customer_ref
                              and prior_identity.customer_ref != ref),
    )
