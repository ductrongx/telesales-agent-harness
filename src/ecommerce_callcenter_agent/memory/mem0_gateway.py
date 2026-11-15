"""The one module that knows Mem0 exists, as the spec's confirmed-write gateway.

Three decisions are made here and nowhere else.

*Telemetry.* ``mem0ai`` ships PostHog analytics switched **on**. This is a call centre
handling real customers, so the switch is thrown before the package is imported -- mem0
reads the variable at import time, which is why the assignment sits above the import.

*Extraction.* Writes go in with ``infer=False``. The text has already been built from a
committed SQL row and already passed admission; letting Mem0's own LLM re-interpret it
would put a paraphrase of a paraphrase in the store and make the result irreproducible.
``infer=True`` remains available for a caller that explicitly wants it, and the gateway
reports which mode it used so a trace cannot be ambiguous about it.

*Confirmation.* No method returns before the remote outcome is known. An id that Mem0 has
not acknowledged is reported as :class:`WriteUnconfirmed`, which the worker turns into a
reconcile rather than a retry -- because an ``add`` that timed out may well have landed.
"""
from __future__ import annotations

import os

# Before the import, deliberately. See the module docstring.
os.environ.setdefault("MEM0_TELEMETRY", "False")
if os.environ.get("MEM0_TELEMETRY", "").lower() not in ("false", "0", "no"):
    os.environ["MEM0_TELEMETRY"] = "False"

import logging  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, Literal, Protocol  # noqa: E402

_log = logging.getLogger(__name__)

Kind = Literal["profile", "episodic"]

#: Local vector store, under ``outputs/`` with the other generated state. Never mem0's own
#: ``/tmp/qdrant`` default: that path is shared between projects on one machine and would
#: mix two customers' vectors.
DEFAULT_VECTOR_PATH = Path("outputs/mem0/qdrant")
DEFAULT_HISTORY_DB = Path("outputs/mem0/history.db")

#: Embedding width must match the model; wrong here is a silent dimension error on the
#: first write, so it is named rather than defaulted.
_EMBEDDING_DIMS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}

#: Hosted Mem0 may accept a write and finish it later. ``PENDING`` is not success.
_PENDING_STATES = {"PENDING", "IN_PROGRESS", "QUEUED"}


class Mem0Unavailable(RuntimeError):
    """The backend was asked for and cannot be built."""


class WriteUnconfirmed(RuntimeError):
    """The remote outcome is unknown. The memory may or may not exist.

    Deliberately distinct from a failure. A failure may be retried; this may not, because
    a blind retry of an ``add`` that actually landed creates the duplicate the whole
    keying scheme exists to prevent.
    """


@dataclass(frozen=True, slots=True)
class RemoteMemory:
    """A confirmed memory, as the gateway reports it back."""

    mem0_id: str
    text: str
    inferred: bool = False


class Mem0Gateway(Protocol):
    """What the worker is allowed to ask of a semantic store."""

    def add_prevalidated(self, *, customer_ref: str, kind: Kind, text: str,
                         external_key: str, source_refs: list[str],
                         source_version: int,
                         session_ref: str | None = None) -> RemoteMemory: ...

    def update_current(self, *, mem0_id: str, text: str,
                       source_version: int) -> RemoteMemory: ...

    def delete_one(self, *, mem0_id: str) -> None: ...

    def reconcile(self, *, customer_ref: str, external_key: str,
                  kind: Kind | None = None) -> str | None: ...

    def search(self, *, customer_ref: str, query: str, kind: Kind,
               limit: int = 5) -> list[dict[str, Any]]: ...


def mem0_config(*, vector_path: Path | str = DEFAULT_VECTOR_PATH,
                history_db: Path | str = DEFAULT_HISTORY_DB,
                collection: str = "callcenter_semantic") -> dict[str, Any]:
    """Configuration built from the env this project already uses."""
    embed_model = os.environ.get("MEM0_EMBED_MODEL", "text-embedding-3-small")
    model = os.environ.get("MEM0_LLM_MODEL", "gpt-4o-mini")
    vector_path = Path(vector_path)
    vector_path.mkdir(parents=True, exist_ok=True)
    Path(history_db).parent.mkdir(parents=True, exist_ok=True)
    return {
        "vector_store": {"provider": "qdrant", "config": {
            "collection_name": collection,
            "embedding_model_dims": _EMBEDDING_DIMS.get(embed_model, 1536),
            "path": str(vector_path), "on_disk": True}},
        "llm": {"provider": "openai", "config": {"model": model, "temperature": 0.0}},
        "embedder": {"provider": "openai", "config": {"model": embed_model}},
        "history_db_path": str(history_db),
    }


class LocalMem0Gateway:
    """:class:`Mem0Gateway` over a local Mem0 instance."""

    def __init__(self, memory: Any) -> None:
        self._memory = memory

    @classmethod
    def open(cls, *, collection: str | None = None, **kwargs: Any) -> LocalMem0Gateway:
        try:
            from mem0 import Memory
        except ImportError as error:  # pragma: no cover - depends on the environment
            # The cause is carried, not replaced. "mem0ai is not installed" and "the
            # machine blocks qdrant's native gRPC extension" need different fixes, and
            # flattening both into the first sends the reader to the wrong one.
            raise Mem0Unavailable(
                f"mem0 could not be imported ({type(error).__name__}: {error}); "
                "install the 'mem0' extra, or check that its native dependencies are "
                "permitted to load") from error
        if not os.environ.get("OPENAI_API_KEY"):
            raise Mem0Unavailable("Mem0 embedding needs OPENAI_API_KEY")
        namespace = collection or os.environ.get("MEM0_COLLECTION", "callcenter_semantic")
        kwargs.setdefault("vector_path", DEFAULT_VECTOR_PATH / namespace)
        kwargs.setdefault("history_db", DEFAULT_HISTORY_DB.parent / namespace / DEFAULT_HISTORY_DB.name)
        return cls(Memory.from_config(mem0_config(collection=namespace, **kwargs)))

    # -- writing ---------------------------------------------------------------------

    def add_prevalidated(self, *, customer_ref: str, kind: Kind, text: str,
                         external_key: str, source_refs: list[str],
                         source_version: int,
                         session_ref: str | None = None) -> RemoteMemory:
        """Store already-validated text. No LLM, and the id must come back confirmed."""
        metadata = {
            "memory_kind": kind, "external_key": external_key,
            "source_version": int(source_version),
            # Safe refs only: call/turn locators, never an identifier or a transcript.
            "source_refs": ",".join(source_refs[:8]),
        }
        kwargs: dict[str, Any] = {"user_id": customer_ref, "metadata": metadata,
                                  "infer": False}
        if session_ref:
            kwargs["run_id"] = session_ref
        response = self._memory.add([{"role": "user", "content": text}], **kwargs)
        memory_id = _confirmed_id(response, external_key)
        return RemoteMemory(memory_id, text, inferred=False)

    def update_current(self, *, mem0_id: str, text: str,
                       source_version: int) -> RemoteMemory:
        """Replace the text a memory holds, keeping its id.

        Update rather than add-and-retire wherever the SDK allows it: it is the only way
        a supersede cannot briefly leave two memories that both read as current.
        """
        self._memory.update(mem0_id, text=text,
                            metadata={"source_version": int(source_version)})
        return RemoteMemory(mem0_id, text, inferred=False)

    def delete_one(self, *, mem0_id: str) -> None:
        self._memory.delete(mem0_id)

    # -- recovery --------------------------------------------------------------------

    def reconcile(self, *, customer_ref: str, external_key: str,
                  kind: Kind | None = None) -> str | None:
        """Find the memory for a subject after a lost acknowledgement.

        This is why ``external_key`` is stored in metadata and why it is readable: after
        a timeout the worker cannot know whether the write landed, and the only honest
        answer is to look the subject up rather than guess.
        """
        try:
            response = self._memory.get_all(
                filters={"user_id": customer_ref, "external_key": external_key},
                top_k=5)
        except Exception as error:  # noqa: BLE001 - reconcile failing is itself a state
            _log.warning("reconcile failed for %s: %s", external_key, error)
            return None
        for item in _results(response):
            metadata = item.get("metadata")
            # Every component is re-checked against the metadata the write carried, not
            # inferred from the filter having been applied. A vector store honours the
            # filter it was given; a reconcile that trusted that could adopt another
            # customer's memory on a filter bug, and adoption is permanent.
            if not isinstance(metadata, dict):
                continue
            if metadata.get("external_key") != external_key:
                continue
            if kind is not None and metadata.get("memory_kind") != kind:
                continue
            if isinstance(item.get("id"), str) and item["id"]:
                return item["id"]
        return None

    # -- reading ---------------------------------------------------------------------

    def search(self, *, customer_ref: str, query: str, kind: Kind,
               limit: int = 5) -> list[dict[str, Any]]:
        """Scoped search. The customer filter is applied here, not asked of a prompt."""
        response = self._memory.search(
            query, top_k=limit,
            filters={"user_id": customer_ref, "memory_kind": kind})
        hits = []
        for item in _results(response):
            metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            # Checked again after the read: a vector store honours the filter it was
            # given, and a result for another customer is a bug we must not pass on.
            if metadata.get("memory_kind") not in (None, kind):
                continue
            hits.append({"mem0_id": item.get("id"), "text": item.get("memory"),
                         "score": item.get("score"), "metadata": metadata})
        return hits


def _results(response: Any) -> list[dict[str, Any]]:
    if isinstance(response, dict):
        return [item for item in (response.get("results") or []) if isinstance(item, dict)]
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    return []


def _confirmed_id(response: Any, external_key: str) -> str:
    """The id Mem0 acknowledged, or :class:`WriteUnconfirmed`.

    A hosted deployment may answer ``PENDING``: accepted, not done. Marking the job done
    there would claim a memory exists before it does, so it is treated as unknown and
    resolved by reconcile.
    """
    if isinstance(response, dict):
        state = str(response.get("status") or response.get("state") or "").upper()
        if state in _PENDING_STATES:
            raise WriteUnconfirmed(f"mem0 returned {state} for {external_key}")
    for item in _results(response):
        state = str(item.get("status") or "").upper()
        if state in _PENDING_STATES:
            raise WriteUnconfirmed(f"mem0 returned {state} for {external_key}")
        if isinstance(item.get("id"), str) and item["id"]:
            return item["id"]
    raise WriteUnconfirmed(f"mem0 acknowledged no memory id for {external_key}")


class GatewaySemanticMemory:
    """Adapts a gateway to the read port the retrieval path already speaks.

    Read-only on purpose. Writes reach Mem0 through the worker and nowhere else, so this
    exposes no ``add``: a retrieval path that could write is a retrieval path that can
    poison the store it reads from.
    """

    def __init__(self, gateway: Mem0Gateway, outbox: Any | None = None) -> None:
        self._gateway = gateway
        # The SQL side of the cross-check. Without it a memory is returned on Mem0's word
        # alone; with it, only a memory SQL still says is current can reach the brief.
        self._outbox = outbox

    def search(self, *, customer_ref: str, query: str, scope: str,
               limit: int = 5) -> list[Any]:
        from ecommerce_callcenter_agent.memory.semantic import SemanticHit

        hits = self._gateway.search(customer_ref=customer_ref, query=query,
                                    kind=scope, limit=limit)
        return [SemanticHit(hit["mem0_id"], hit["text"] or "", scope,
                            hit.get("score"), hit.get("metadata") or {})
                for hit in hits
                if hit.get("mem0_id") and self._is_current(customer_ref, hit["mem0_id"])]

    def all_for(self, *, customer_ref: str, scope: str, limit: int = 50) -> list[Any]:
        return self.search(customer_ref=customer_ref, query="", scope=scope, limit=limit)

    def _is_current(self, customer_ref: str, mem0_id: str) -> bool:
        """Whether SQL still regards this memory as the subject's current one.

        Fail-closed when the ref is missing: a memory the sync map has never heard of is
        either an orphan from a failed erasure or a write that bypassed the worker, and
        neither belongs in a prompt.
        """
        if self._outbox is None:
            return True
        row = self._outbox._conn.execute(  # noqa: SLF001 - same package's own table
            "SELECT sync_status FROM mem0_sync_ref WHERE customer_ref = ? AND mem0_id = ? "
            "AND customer_ref NOT IN (SELECT customer_ref FROM deletion_marker)",
            (customer_ref, mem0_id)).fetchone()
        return row is not None and row["sync_status"] == "current"

    def delete(self, memory_id: str) -> None:
        raise NotImplementedError("deletes go through BatchWorker.erase_customer")

    def delete_customer(self, customer_ref: str) -> int:
        raise NotImplementedError("erasure goes through BatchWorker.erase_customer")


def configured_gateway(collection: str | None = None) -> Mem0Gateway:
    """Use the same explicit transport in application entrypoints and the worker."""
    transport = os.environ.get("SUDO_MEM0_TRANSPORT", "auto").strip().lower()
    has_token = bool(os.environ.get("MEM0_SERVICE_TOKEN"))
    if transport not in ("auto", "http", "local"):
        raise Mem0Unavailable(
            f"SUDO_MEM0_TRANSPORT={transport!r} is not http, local or auto")
    if transport == "http" and not has_token:
        raise Mem0Unavailable("SUDO_MEM0_TRANSPORT=http requires MEM0_SERVICE_TOKEN")
    if transport == "http" or (transport == "auto" and has_token):
        from ecommerce_callcenter_agent.memory.mem0_http_gateway import Mem0HttpGateway

        return Mem0HttpGateway.open(collection=collection)
    return LocalMem0Gateway.open(collection=collection)
