"""Identity node — task #6, owner: PhuongThao-2005.

Interface after dependency binding:
async identity_node(state: AgentState) -> dict[str, object].
Delegate to identity.resolver using trusted identifiers/evidence and the shared
MCP client. Validate IdentityResult; return identity_status/customer_ref updates
and invalidate private context when required before the planner can read it.
Never store clients, raw CRM candidates or token maps in graph state. Message
removal must respect add_messages. This module does not yet implement a node.
"""
