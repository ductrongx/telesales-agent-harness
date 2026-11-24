"""Test package."""
from ecommerce_callcenter_agent import process_guard

# Servers and helpers a test starts die with the test run, even one stopped with Ctrl+C.
process_guard.install()


# unittest runs every async test with asyncio's debug mode on. Debug mode records a stack for each
# coroutine and callback, and on Windows that stack walk (a stat call per source line) took about
# two thirds of the time of the agent tests. The debug warnings (un-awaited coroutines, slow
# callbacks) are not what these tests check, so the loop runs without it, like the real server.
import asyncio as _asyncio
import unittest.async_case as _async_case


def _setup_asyncio_runner(self):
    assert self._asyncioRunner is None, "asyncio runner is already initialized"
    self._asyncioRunner = _asyncio.Runner(debug=False, loop_factory=getattr(self, "loop_factory", None))


_async_case.IsolatedAsyncioTestCase._setupAsyncioRunner = _setup_asyncio_runner
