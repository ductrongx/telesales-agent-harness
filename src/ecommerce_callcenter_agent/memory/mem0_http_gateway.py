"""The same gateway contract, over HTTP, so the agent never loads Mem0's native stack.

This exists because of a machine fact, not a design preference: Windows Application
Control refuses to load ``cygrpc``, which ``qdrant-client`` imports at module scope, so
``import mem0`` fails in the agent's process. Rather than weaken a device-wide security
policy or change the vector store the measurements were taken with, Mem0 runs in a Linux
container and the agent talks to it.

It is the same deployment either way -- self-hosted Mem0 OSS, Qdrant, OpenAI
``text-embedding-3-small``. Only the process boundary moved, so
:class:`~.batch_worker.BatchWorker`, the outbox and the admission rules are untouched and
the two gateways are interchangeable.

The failure taxonomy is the part worth reading. A worker must be able to tell three
outcomes apart, and HTTP blurs them by default:

* **refused** -- the service answered with an error. Retryable.
* **unknown** -- the request went out and no usable answer came back. *Not* retryable as
  a write: the memory may exist, so this raises :class:`~.mem0_gateway.WriteUnconfirmed`
  and the worker reconciles instead.
* **misconfigured** -- a bad token, a wrong URL, a schema the service rejects. Raised as
  :class:`~.mem0_gateway.Mem0Unavailable`, because retrying will never fix it.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, replace
from typing import Any, Literal
from urllib import error, request

from ecommerce_callcenter_agent.memory.mem0_gateway import (
    Mem0Unavailable, RemoteMemory, WriteUnconfirmed,
)

_log = logging.getLogger(__name__)

Kind = Literal["profile", "episodic"]

DEFAULT_URL = "http://127.0.0.1:8077"

#: Long enough for an embedding round trip, short enough that a hung service does not
#: hold a worker's lease to its expiry.
DEFAULT_TIMEOUT = 30.0

#: Statuses that mean "this request will never work as sent". Retrying is pointless and
#: would spend the retry budget hiding a configuration error.
_FATAL_STATUS = {400, 401, 403, 404, 422}


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    base_url: str = DEFAULT_URL
    token: str = ""
    timeout: float = DEFAULT_TIMEOUT
    #: The namespace this process reads and writes. One per evaluation arm: separate
    #: SQLite files do not stop a vector search from reaching another arm's memories, and
    #: a cross-arm hit would read as a memory effect rather than a leak.
    collection: str | None = None

    @classmethod
    def from_env(cls) -> ServiceConfig:
        token = os.environ.get("MEM0_SERVICE_TOKEN", "")
        if not token:
            raise Mem0Unavailable(
                "MEM0_SERVICE_TOKEN is not set; the Mem0 service requires a bearer token")
        return cls(base_url=os.environ.get("MEM0_SERVICE_URL", DEFAULT_URL).rstrip("/"),
                   token=token,
                   timeout=float(os.environ.get("MEM0_SERVICE_TIMEOUT",
                                                DEFAULT_TIMEOUT)),
                   collection=os.environ.get("MEM0_COLLECTION") or None)


class Mem0HttpGateway:
    """:class:`~.mem0_gateway.Mem0Gateway` against the containerised Mem0 service."""

    def __init__(self, config: ServiceConfig | None = None) -> None:
        self._config = config or ServiceConfig.from_env()

    @classmethod
    def open(cls, *, collection: str | None = None,
             **_kwargs: Any) -> Mem0HttpGateway:
        """Build and prove the service answers *this caller*, not just that it is up.

        Checked against an authenticated endpoint on purpose. ``/health`` is public, so a
        wrong token passes it and fails later on the first real write -- by which time a
        run is already under way and its numbers already look like Mem0 participated.
        """
        config = ServiceConfig.from_env()
        if collection:
            config = replace(config, collection=collection)
        gateway = cls(config)
        gateway.health()
        gateway.counters()
        return gateway

    # -- transport -------------------------------------------------------------------

    def _call(self, path: str, payload: dict[str, Any] | None = None, *,
              method: str = "POST") -> dict[str, Any]:
        url = f"{self._config.base_url}{path}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._config.token}",
                   "Content-Type": "application/json"}
        req = request.Request(url, data=body, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=self._config.timeout) as response:
                return json.loads(response.read().decode("utf-8") or "{}")
        except error.HTTPError as http_error:
            if http_error.code in _FATAL_STATUS:
                # The token, the URL or the payload shape is wrong. Never retried: the
                # retry budget exists for outages, and spending it here would turn a
                # five-second fix into a dead-lettered job.
                raise Mem0Unavailable(
                    f"mem0 service refused {path}: HTTP {http_error.code}") from http_error
            raise ConnectionError(
                f"mem0 service error on {path}: HTTP {http_error.code}") from http_error
        except (error.URLError, TimeoutError, json.JSONDecodeError) as transport_error:
            raise ConnectionError(
                f"mem0 service unreachable on {path}: {transport_error}"
            ) from transport_error

    def health(self) -> dict[str, Any]:
        return self._call("/health", method="GET")

    def counters(self) -> dict[str, Any]:
        """Embedding and LLM call counts from the service, for the evidence report."""
        return self._call("/counters", method="GET")

    # -- writing ---------------------------------------------------------------------

    def add_prevalidated(self, *, customer_ref: str, kind: Kind, text: str,
                         external_key: str, source_refs: list[str],
                         source_version: int,
                         session_ref: str | None = None) -> RemoteMemory:
        payload = {"user_id": customer_ref, "text": text, "kind": kind,
                   "external_key": external_key, "source_version": int(source_version),
                   "source_refs": list(source_refs[:8]), "session_ref": session_ref,
                   "collection": self._config.collection}
        try:
            response = self._call("/add", payload)
        except ConnectionError as outage:
            # The request may have been served before the connection broke, so this is
            # unknown rather than failed. Retrying an add that landed is how one subject
            # ends up with two memories.
            raise WriteUnconfirmed(f"add not acknowledged: {outage}") from outage
        for item in response.get("results") or []:
            if isinstance(item, dict) and item.get("id"):
                return RemoteMemory(str(item["id"]), text, inferred=False)
        raise WriteUnconfirmed(f"mem0 service acknowledged no id for {external_key}")

    def update_current(self, *, mem0_id: str, text: str,
                       source_version: int) -> RemoteMemory:
        self._call("/update", {"memory_id": mem0_id, "text": text,
                               "source_version": int(source_version),
                               "collection": self._config.collection})
        return RemoteMemory(mem0_id, text, inferred=False)

    def delete_one(self, *, mem0_id: str) -> None:
        suffix = (f"&collection={self._config.collection}"
                  if self._config.collection else "")
        self._call(f"/delete?memory_id={mem0_id}{suffix}", {})

    # -- recovery --------------------------------------------------------------------

    def reconcile(self, *, customer_ref: str, external_key: str,
                  kind: Kind | None = None) -> str | None:
        try:
            response = self._call("/reconcile", {
                "user_id": customer_ref, "external_key": external_key, "kind": kind,
                "collection": self._config.collection})
        except (ConnectionError, Mem0Unavailable) as failure:
            _log.warning("reconcile unavailable for %s: %s", external_key, failure)
            return None
        found = response.get("memory_id")
        return str(found) if found else None

    # -- reading ---------------------------------------------------------------------

    def search(self, *, customer_ref: str, query: str, kind: Kind,
               limit: int = 5) -> list[dict[str, Any]]:
        response = self._call("/search", {"user_id": customer_ref, "query": query,
                                          "kind": kind, "limit": int(limit),
                                          "collection": self._config.collection})
        hits = []
        for item in response.get("results") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            # Checked again on this side as well. The service filters, but a gateway that
            # trusted a remote filter would pass another customer's memory to a prompt on
            # the day that filter has a bug.
            if metadata.get("memory_kind") not in (None, kind):
                continue
            hits.append({"mem0_id": str(item["id"]), "text": item.get("memory"),
                         "score": item.get("score"), "metadata": metadata})
        return hits
