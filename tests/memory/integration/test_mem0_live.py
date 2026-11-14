"""The six things only the real SDK can answer, against local Mem0 OSS.

Every other Mem0 test in this tree uses a fake, deliberately: a real call runs an
embedding model over the network and would make assertions depend on a model version.
But a fake cannot tell us whether ``infer=False`` actually skips extraction in mem0 2.2,
whether ``update`` keeps the id, whether a filtered ``search`` really is scoped, or
whether anything survives closing the process. Those need the SDK.

So this file is opt-in and costs money. It runs only when ``SUDO_MEM0_INTEGRATION=1`` is
set, writes to its own directory under ``outputs/mem0/integration_s4/``, and keeps its
request count small and counted. Nothing here touches the benchmark's vector store.

The six checks, in the order the write path performs them:

1. **add** -- a structured event reaches Mem0 with ``infer=False`` and no LLM call,
2. **update** -- a changed value keeps the same ``memory_id``,
3. **retrieve** -- a search returns only this customer's memories, in the right kind,
4. **delete** -- a removed memory is gone from a later search,
5. **reconcile** -- a lost acknowledgement finds the existing memory by external key
   rather than writing a second one,
6. **restart** -- a new gateway over the same path still finds what the old one wrote.

What is counted and reported: embedding requests, characters sent, and LLM calls, which
must be zero. The evidence is written to ``outputs/mem0/integration_s4/evidence.json`` so
a reviewer reads measurements rather than a claim about them.
"""
from __future__ import annotations

import json
import os
import shutil
import unittest
from pathlib import Path

RUN = os.environ.get("SUDO_MEM0_INTEGRATION") == "1"
ROOT = Path(__file__).resolve().parents[3]
AREA = ROOT / "outputs" / "mem0" / "integration_s4"

CUSTOMER = "C-LIVE-01"
OTHER = "C-LIVE-02"
KEY = "profile:C-LIVE-01:product:SKU-1:need.color"


def _reason() -> str | None:
    """Why this cannot run, in the caller's terms. ``None`` when it can."""
    if not RUN:
        return "set SUDO_MEM0_INTEGRATION=1 to run (costs embedding requests)"
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if not os.environ.get("OPENAI_API_KEY"):
        return "OPENAI_API_KEY is not set"
    # Two ways to reach the same self-hosted Mem0 OSS. The HTTP one is preferred because
    # Windows Application Control refuses to load qdrant's native gRPC extension in this
    # process; the service runs the identical configuration in a Linux container.
    if os.environ.get("MEM0_SERVICE_TOKEN"):
        from ecommerce_callcenter_agent.memory.mem0_http_gateway import Mem0HttpGateway

        try:
            Mem0HttpGateway.open()
        except Exception as error:  # noqa: BLE001 - the reason is the point
            return f"mem0 service unreachable: {type(error).__name__}: {error}"
        return None
    try:
        import mem0  # noqa: F401
    except Exception as error:  # noqa: BLE001 - the reason is the point
        # A blocked native extension reads as an ImportError here. Reported as-is rather
        # than worked around: switching store or model to make this green would test a
        # configuration nobody deploys.
        return (f"mem0 is not importable in this process ({type(error).__name__}: "
                f"{error}); set MEM0_SERVICE_TOKEN to use the containerised service")
    return None


class Counter:
    """Wraps the live embedder and LLM so the report counts rather than claims.

    The LLM counter is the one that matters: ``infer=False`` is supposed to mean no
    extraction, and the only honest way to show that is to make a call impossible to
    miss.
    """

    def __init__(self, memory):
        self.embed_calls = 0
        self.embed_chars = 0
        self.llm_calls = 0
        self._memory = memory
        self._wrap()

    def _wrap(self):
        embedder = getattr(self._memory, "embedding_model", None)
        if embedder is not None and hasattr(embedder, "embed"):
            inner = embedder.embed

            def embed(text, *args, **kwargs):
                self.embed_calls += 1
                self.embed_chars += len(text) if isinstance(text, str) else 0
                return inner(text, *args, **kwargs)

            embedder.embed = embed
        llm = getattr(self._memory, "llm", None)
        if llm is not None and hasattr(llm, "generate_response"):
            inner_llm = llm.generate_response

            def generate_response(*args, **kwargs):
                self.llm_calls += 1
                return inner_llm(*args, **kwargs)

            llm.generate_response = generate_response

    def as_dict(self) -> dict:
        # ~4 characters per token for Vietnamese in cl100k; an estimate, and labelled one.
        tokens = self.embed_chars // 4
        return {"embedding_requests": self.embed_calls,
                "embedding_chars": self.embed_chars,
                "embedding_tokens_estimated": tokens,
                # text-embedding-3-small: $0.02 per 1M tokens.
                "embedding_cost_usd_estimated": round(tokens * 0.02 / 1_000_000, 8),
                "llm_calls": self.llm_calls}


@unittest.skipIf(_reason() is not None, _reason() or "")
class LiveMem0Tests(unittest.TestCase):
    """One Mem0 instance for the whole class: each test builds on the last."""

    evidence: dict = {}

    @classmethod
    def setUpClass(cls):
        AREA.mkdir(parents=True, exist_ok=True)
        if os.environ.get("MEM0_SERVICE_TOKEN"):
            cls._setup_http()
        else:
            cls._setup_local()

    @classmethod
    def _setup_http(cls):
        """Mem0 OSS in a container, reached over HTTP. Same SDK, different process."""
        from ecommerce_callcenter_agent.memory.mem0_http_gateway import Mem0HttpGateway

        cls.gateway = Mem0HttpGateway.open()
        cls.counter = None
        health = cls.gateway.health()
        cls.evidence = {"transport": "http", "service_health": health,
                        "embedder": {"provider": "openai",
                                     "config": {"model": health.get("embedder")}},
                        "vector_store": "qdrant",
                        "collection": health.get("collection"), "steps": {}}

    @classmethod
    def _setup_local(cls):
        from ecommerce_callcenter_agent.memory.mem0_gateway import (
            LocalMem0Gateway, mem0_config,
        )
        import mem0 as mem0_pkg
        from mem0 import Memory

        cls.config = mem0_config(vector_path=AREA / "qdrant",
                                 history_db=AREA / "history.db",
                                 collection="s4_integration")
        cls.memory = Memory.from_config(cls.config)
        cls.counter = Counter(cls.memory)
        cls.gateway = LocalMem0Gateway(cls.memory)
        cls.evidence = {
            "transport": "in_process",
            "mem0_version": getattr(mem0_pkg, "__version__", "unknown"),
            "embedder": cls.config["embedder"],
            "vector_store": cls.config["vector_store"]["provider"],
            "collection": cls.config["vector_store"]["config"]["collection_name"],
            "steps": {},
        }

    @classmethod
    def tearDownClass(cls):
        if cls.counter is not None:
            cls.evidence["usage"] = cls.counter.as_dict()
        elif hasattr(cls.gateway, "counters"):
            # The service counts in its own process, which is where the calls happen.
            cls.evidence["usage"] = cls.gateway.counters()
        (AREA / "evidence.json").write_text(
            json.dumps(cls.evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        # Only this directory, and only after the evidence is written. The benchmark's
        # own store lives elsewhere and is never touched.
        if os.environ.get("SUDO_MEM0_KEEP") != "1":
            for child in AREA.iterdir():
                if child.name != "evidence.json":
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() \
                        else child.unlink(missing_ok=True)

    def _llm_calls(self) -> int:
        if self.counter is not None:
            return self._llm_calls()
        return int(self.gateway.counters().get("llm_calls", 0))

    def test_1_add_is_structured_and_calls_no_model(self):
        before = self._llm_calls()
        remote = self.gateway.add_prevalidated(
            customer_ref=CUSTOMER, kind="profile", text="Khách thích màu đen.",
            external_key=KEY, source_refs=["call_1#turn2"], source_version=1,
            session_ref="sess-1")
        self.assertTrue(remote.mem0_id)
        self.assertFalse(remote.inferred)
        self.assertEqual(self._llm_calls(), before,
                         "infer=False must not run an extraction model")
        type(self).memory_id = remote.mem0_id
        self.evidence["steps"]["add"] = {"mem0_id": remote.mem0_id,
                                         "external_key": KEY, "source_version": 1,
                                         "llm_calls": self._llm_calls()}

    def test_2_update_keeps_the_same_memory_id(self):
        remote = self.gateway.update_current(
            mem0_id=self.memory_id, text="Khách đổi sang màu trắng.", source_version=2)
        self.assertEqual(remote.mem0_id, self.memory_id)
        held = self.gateway.search(customer_ref=CUSTOMER, query="màu", kind="profile")
        ids = {hit["mem0_id"] for hit in held}
        self.assertEqual(ids, {self.memory_id}, "a change of mind must not add a memory")
        self.evidence["steps"]["update"] = {"mem0_id": remote.mem0_id,
                                            "source_version": 2,
                                            "memories_for_subject": len(ids)}

    def test_3_retrieve_is_scoped_to_the_customer_and_kind(self):
        self.gateway.add_prevalidated(
            customer_ref=OTHER, kind="profile", text="Khách khác thích màu xám.",
            external_key="profile:C-LIVE-02:product:SKU-1:need.color",
            source_refs=["call_1#turn1"], source_version=1)
        mine = self.gateway.search(customer_ref=CUSTOMER, query="màu", kind="profile")
        theirs = self.gateway.search(customer_ref=OTHER, query="màu", kind="profile")
        self.assertTrue(mine and theirs)
        self.assertNotIn(self.memory_id, {hit["mem0_id"] for hit in theirs})
        self.assertNotIn("xám", " ".join(hit["text"] or "" for hit in mine))
        episodic = self.gateway.search(customer_ref=CUSTOMER, query="màu",
                                       kind="episodic")
        self.assertEqual(episodic, [], "a profile memory is not an episodic one")
        self.evidence["steps"]["retrieve"] = {"mine": len(mine), "theirs": len(theirs),
                                              "cross_customer_leak": False}

    def test_4_reconcile_finds_the_existing_memory_by_external_key(self):
        found = self.gateway.reconcile(customer_ref=CUSTOMER, external_key=KEY,
                                       kind="profile")
        self.assertEqual(found, self.memory_id,
                         "a lost acknowledgement must find this, not write a second")
        self.assertIsNone(self.gateway.reconcile(
            customer_ref=CUSTOMER, external_key=KEY, kind="episodic"),
            "the kind is checked, not assumed from the filter")
        self.evidence["steps"]["reconcile"] = {"found": found}

    def test_5_restart_still_finds_what_was_written(self):
        """A second client over the same store. Proves persistence, not caching."""
        if self.counter is None:
            from ecommerce_callcenter_agent.memory.mem0_http_gateway import (
                Mem0HttpGateway,
            )

            reopened = Mem0HttpGateway.open()
        else:
            from mem0 import Memory

            from ecommerce_callcenter_agent.memory.mem0_gateway import LocalMem0Gateway

            reopened = LocalMem0Gateway(Memory.from_config(self.config))
        hits = reopened.search(customer_ref=CUSTOMER, query="màu", kind="profile")
        self.assertIn(self.memory_id, {hit["mem0_id"] for hit in hits})
        self.evidence["steps"]["restart"] = {"found_after_reopen": True}

    def test_6_delete_removes_it_from_every_later_read(self):
        self.gateway.delete_one(mem0_id=self.memory_id)
        hits = self.gateway.search(customer_ref=CUSTOMER, query="màu", kind="profile")
        self.assertNotIn(self.memory_id, {hit["mem0_id"] for hit in hits})
        self.assertIsNone(self.gateway.reconcile(
            customer_ref=CUSTOMER, external_key=KEY, kind="profile"),
            "a deleted memory must not be adoptable by a later job")
        self.evidence["steps"]["delete"] = {"gone_from_search": True,
                                            "gone_from_reconcile": True}


class SkipReasonTests(unittest.TestCase):
    """The skip must say why, so a silent no-op is never mistaken for a pass."""

    def test_the_reason_is_reported_rather_than_swallowed(self):
        reason = _reason()
        if reason is None:
            self.skipTest("the live tests are running; nothing to report here")
        self.assertTrue(reason)
        self.assertNotIn("OPENAI_API_KEY=sk", reason, "a reason never carries the key")


if __name__ == "__main__":
    unittest.main()
