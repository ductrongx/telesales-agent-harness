"""Wiring Mem0 into the runtime: off by default, loud when it cannot be built.

Two properties, and the first matters more than it looks.

**Off unless asked.** An evaluation arm that quietly acquired a vector store would stop
being comparable with the runs beside it, and the difference would read as a memory
effect rather than a configuration change. ``SUDO_MEM0_RUNTIME=1`` is the only way in.

**Loud when it fails.** Degrading to the null backend is correct -- the brief is complete
without semantic recall -- but doing it silently would hide a misconfigured deployment
behind an agent that merely seems forgetful. The reason is logged and kept on
``last_error``, and it carries the real cause rather than a guess at it.

The drain is tested here too, because its placement is the design: between calls, after
every turn of the previous one has committed, and never inside a turn.
"""
import logging
import os
import unittest
from datetime import date
from unittest.mock import patch

from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.semantic import NullSemanticMemory
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_s4_three_session_supersede import RecordingGateway

CUSTOMER = "C-WIRE"


class WiringTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()

    #: Everything that can steer the backend choice. Stripped by default, because a test
    #: about what the environment does must not inherit one -- these failed in a full run
    #: and passed alone, purely because an earlier test had loaded .env and a Mem0
    #: service happened to be up.
    _STEERING = ("SUDO_MEM0_RUNTIME", "SUDO_MEM0_TRANSPORT", "SUDO_MEM0_OPTIONAL",
                 "MEM0_SERVICE_TOKEN", "MEM0_SERVICE_URL", "MEM0_COLLECTION")

    @classmethod
    def _env(cls, value: str | None, **extra: str):
        env = {key: item for key, item in os.environ.items()
               if key not in cls._STEERING}
        if value is not None:
            env["SUDO_MEM0_RUNTIME"] = value
        env.update(extra)
        return patch.dict(os.environ, env, clear=True)


class DefaultOffTests(WiringTestCase):
    def test_without_the_switch_the_backend_holds_nothing(self):
        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        self.assertIsInstance(services.semantic, NullSemanticMemory)
        self.assertIsNone(services.last_error)

    def test_the_switch_must_say_exactly_one(self):
        for value in ("0", "true", "yes", ""):  # only "1" turns it on
            with self.subTest(value=value), self._env(value):
                services = MemoryServices.with_mem0(self.store)
                self.assertIsInstance(services.semantic, NullSemanticMemory)

    def test_a_backend_that_cannot_be_built_raises_when_it_was_asked_for(self):
        """Degrading quietly would hand back numbers that look like Mem0 ran.

        That is the one failure an experiment cannot afford: nothing downstream could
        tell a run with semantic memory from one without it.
        """
        from ecommerce_callcenter_agent.memory import mem0_gateway
        from ecommerce_callcenter_agent.memory.mem0_gateway import Mem0Unavailable

        # The failure is simulated, not borrowed from the machine. These two tests used
        # to rely on this host being unable to import mem0; when that stopped being true
        # they failed while asserting nothing about the code.
        def refuse(**_kwargs):
            raise Mem0Unavailable("simulated: backend cannot be built")

        with self._env("1", SUDO_MEM0_TRANSPORT="local"),                 patch.object(mem0_gateway.LocalMem0Gateway, "open", refuse),                 self.assertLogs("ecommerce_callcenter_agent.agent.memory",
                                level=logging.WARNING) as logs:
            with self.assertRaises(Mem0Unavailable):
                MemoryServices.with_mem0(self.store)
        self.assertTrue(any("semantic recall unavailable" in line for line in logs.output))

    def test_best_effort_is_available_but_must_be_asked_for(self):
        from ecommerce_callcenter_agent.memory import mem0_gateway
        from ecommerce_callcenter_agent.memory.mem0_gateway import Mem0Unavailable

        def refuse(**_kwargs):
            raise Mem0Unavailable("simulated: backend cannot be built")

        with self._env("1", SUDO_MEM0_OPTIONAL="1", SUDO_MEM0_TRANSPORT="local"),                 patch.object(mem0_gateway.LocalMem0Gateway, "open", refuse):
            services = MemoryServices.with_mem0(self.store)
        self.assertIsInstance(services.semantic, NullSemanticMemory)
        self.assertTrue(services.last_error.startswith("mem0_runtime:"))

    def test_http_without_a_token_fails_closed_instead_of_falling_back(self):
        """A silent downgrade to a different store is how two arms end up measured
        against different systems.
        """
        from ecommerce_callcenter_agent.memory.mem0_gateway import Mem0Unavailable

        with self._env("1", SUDO_MEM0_TRANSPORT="http"):
            with self.assertRaises(Mem0Unavailable) as caught:
                MemoryServices.with_mem0(self.store)
        self.assertIn("MEM0_SERVICE_TOKEN", str(caught.exception))

    def test_the_reported_reason_carries_the_real_cause(self):
        """"not installed" and "the machine blocks its native library" need different
        fixes, and flattening both into the first sends the reader to the wrong one.
        """
        from ecommerce_callcenter_agent.memory.mem0_gateway import (
            LocalMem0Gateway, Mem0Unavailable,
        )

        with patch.dict(os.environ, {"OPENAI_API_KEY": "x"}), \
                patch("builtins.__import__",
                      side_effect=ImportError("DLL load failed: blocked by policy")):
            with self.assertRaises(Mem0Unavailable) as caught:
                LocalMem0Gateway.open()
        self.assertIn("DLL load failed", str(caught.exception))
        self.assertIn("native dependencies", str(caught.exception))


class DrainBoundaryTests(WiringTestCase):
    """Where the worker runs, which is the part of the design that is a decision."""

    def _write_a_turn(self, services):
        call_date = date(2026, 10, 1)
        engine = WriteEngine(self.store, BusinessClock(call_date),
                             semantic_queue=services.semantic_queue)
        candidate = MemoryCandidate(
            candidate_id="wire-1", target="profile_fact", canonical_key="need.color",
            value="đen", proposed_confirmation=ConfirmationStatus.STATED,
            provenance=Provenance(
                source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref="sess-1",
                source_turn_ref="t1", source_text="Chị lấy màu đen nhé."),
            times=BusinessTime(occurred_at=call_date, observed_at=call_date,
                               effective_at=call_date, recorded_at=call_date),
            actor_kind="customer")
        return engine.write_turn(
            candidates=[candidate],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER),
            source=TurnSource(business_session_ref="sess-1", source_turn_ref="t1",
                              call_date=call_date, btc_call_ref="call_1"))

    def test_a_turn_queues_but_never_syncs(self):
        """The reply path must not wait on a network round trip."""
        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        result = self._write_a_turn(services)
        self.assertTrue(result.queued_semantic)
        self.assertEqual(services.semantic_queue.counts(), {"pending": 1})

    def test_the_drain_syncs_what_the_turn_queued(self):
        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        self._write_a_turn(services)
        gateway = RecordingGateway()

        BatchWorker(services.semantic_queue, gateway).drain()

        self.assertEqual(len(gateway.memories), 1)
        self.assertEqual(services.semantic_queue.counts(), {"done": 1})

    def test_without_a_backend_the_jobs_simply_wait(self):
        """Every evaluation so far ended in this state, which is why it is asserted."""
        from ecommerce_callcenter_agent.evaluation.runner import ScenarioRunner

        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        self._write_a_turn(services)

        ScenarioRunner._drain_semantic(None, services)

        self.assertEqual(services.semantic_queue.counts(), {"pending": 1})

    def test_the_runner_drains_when_a_backend_is_present(self):
        from ecommerce_callcenter_agent.evaluation.runner import ScenarioRunner
        from ecommerce_callcenter_agent.memory.mem0_gateway import GatewaySemanticMemory

        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        self._write_a_turn(services)
        gateway = RecordingGateway()
        services.semantic = GatewaySemanticMemory(gateway, services.semantic_queue)

        ScenarioRunner._drain_semantic(None, services)

        self.assertEqual(services.semantic_queue.counts(), {"done": 1})
        self.assertEqual(len(gateway.memories), 1)

    def test_a_failing_drain_never_fails_the_scenario(self):
        from ecommerce_callcenter_agent.evaluation.runner import ScenarioRunner
        from ecommerce_callcenter_agent.memory.mem0_gateway import GatewaySemanticMemory

        class Broken(RecordingGateway):
            def add_prevalidated(self, **kwargs):
                raise ConnectionError("mem0 unreachable")

        with self._env(None):
            services = MemoryServices.with_mem0(self.store)
        self._write_a_turn(services)
        services.semantic = GatewaySemanticMemory(Broken(), services.semantic_queue)

        ScenarioRunner._drain_semantic(None, services)  # must not raise

        self.assertIn(services.semantic_queue.counts().get("retry"), (1, None))


if __name__ == "__main__":
    unittest.main()
