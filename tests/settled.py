"""A runtime whose turns return only after their memory write has landed.

The runtime writes memory in the background after each reply, so a caller reading the store
straight after ``run()`` can see the turn before last. With a person on the line the write
finishes while they speak; a test that asserts on the store right away stands in for that
pause by waiting for the write explicitly.
"""
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime


def settled(runtime: AgentRuntime) -> AgentRuntime:
    """Wrap ``run`` and ``continue_session`` so each returns after its memory write."""
    for name in ("run", "continue_session"):
        original = getattr(runtime, name)

        async def call(*args, _original=original, **kwargs):
            result = await _original(*args, **kwargs)
            await runtime.flush_memory()
            return result

        setattr(runtime, name, call)
    return runtime
