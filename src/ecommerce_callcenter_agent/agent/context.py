"""Turn-local services passed through LangGraph Runtime, not checkpointed state."""
from dataclasses import dataclass, field
from collections.abc import Callable

from ecommerce_callcenter_agent.agent.contracts import IdentityResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault

@dataclass
class SessionTrust:
    vault: PIIVault = field(default_factory=PIIVault, repr=False)
    identifiers: dict[str, str] = field(default_factory=dict, repr=False)
    identity: IdentityResult | None = None
    lookup_key: tuple | None = field(default=None, repr=False)
    created_orders: dict[str, set[str]] = field(default_factory=dict, repr=False)


@dataclass
class LLMContext:
    client: object
    model: str = "fast"
    crm_client: object | None = field(default=None, repr=False)
    rag_client: object | None = field(default=None, repr=False)
    # A store with a live connection: carried here rather than in graph state, which a
    # checkpointer would try to serialise. None means no memory is wired up, which is a
    # different answer from an empty memory and is reported as such.
    memory: object | None = field(default=None, repr=False)
    # Optional adapter for the public RAG search API. None selects the shipped linked search.
    policy_search: object | None = field(default=None, repr=False)
    trust: SessionTrust | None = field(default=None, repr=False)
    owner_guard: Callable[[], bool] | None = field(default=None, repr=False)
    deadline: float | None = None
    final_continuation: bool = False
    approved_quote_snapshot: dict | None = field(default=None, repr=False)
    executed_calls: list[dict] = field(default_factory=list, repr=False)
