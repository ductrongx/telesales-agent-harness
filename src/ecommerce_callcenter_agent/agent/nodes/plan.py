"""Planning node — task #7, owner: ductrongx.

Build authorized model context after Perceive/Identity and use the shared LLM
adapter to propose the next action. Validate PlanDecision; a proposed tool call
is not execution evidence. Intent is open text, not an enum or permission grant.
Never serialize the whole state or raw CRM into the prompt. The plan transport
and routing updates must be agreed with the harness without silently extending
AgentState. This module does not yet implement a node.
"""
