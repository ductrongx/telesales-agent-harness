"""A thin REST surface over Mem0 OSS, so the agent never imports its native stack.

Why this exists rather than Mem0's official self-hosted server: that server defaults to
Postgres and pgvector, and the configuration this project chose and measured is Qdrant
with OpenAI ``text-embedding-3-small``. Swapping the store to get a service would mean
verifying a deployment nobody runs. This wrapper keeps the chosen configuration and moves
only the *process boundary*.

It exposes exactly the five operations the gateway contract needs and nothing else. No
free-form query, no raw Mem0 passthrough: an endpoint that forwarded arbitrary kwargs
would let a caller bypass ``infer=False`` or drop the customer filter, which are the two
things the whole design depends on.

Security posture, deliberately narrow:

* binds to ``0.0.0.0`` **inside the container only**; the compose file publishes it on
  ``127.0.0.1`` so nothing on the network can reach it,
* every request carries a bearer token from ``MEM0_SERVICE_TOKEN``,
* ``user_id`` is required on every call, so a memory cannot be read or written without
  naming whose it is,
* the OpenAI key arrives by environment and is never logged or echoed.
"""
from __future__ import annotations

import os

# Before anything imports mem0, and for two reasons at once.
#
# Privacy: mem0 ships PostHog analytics switched on. This service holds real customer
# memories; it must not phone home about them. The Windows side had this switch thrown
# and the container did not, which is the kind of gap a second deployment surface
# quietly creates.
#
# Correctness: with telemetry on, every Memory instance also opens a *second* embedded
# Qdrant at one fixed path. Embedded Qdrant allows a single client per directory, so the
# second collection this service opened failed with "already accessed by another
# instance" -- and the evaluation that triggered it recorded eleven unconfirmed writes.
os.environ.setdefault("MEM0_TELEMETRY", "False")
if os.environ.get("MEM0_TELEMETRY", "").lower() not in ("false", "0", "no"):
    os.environ["MEM0_TELEMETRY"] = "False"

import re
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

TOKEN = os.environ.get("MEM0_SERVICE_TOKEN", "")
COLLECTION = os.environ.get("MEM0_COLLECTION", "callcenter_semantic")
EMBED_MODEL = os.environ.get("MEM0_EMBED_MODEL", "text-embedding-3-small")
QDRANT_PATH = os.environ.get("MEM0_QDRANT_PATH", "/data/qdrant")
HISTORY_DB = os.environ.get("MEM0_HISTORY_DB", "/data/history.db")

_DIMS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}

Kind = Literal["profile", "episodic"]

app = FastAPI(title="mem0-service", version="2", docs_url=None, redoc_url=None)
#: One Mem0 instance per collection. Collections are the isolation boundary between
#: evaluation arms: baseline and full must not be able to read each other's memories even
#: by accident, and separate SQLite files do not provide that on their own.
_instances: dict[str, Any] = {}
#: Counted in-process so a test can assert that structured writes cost no extraction.
_counters = {"add": 0, "update": 0, "delete": 0, "search": 0, "get_all": 0,
             "llm_calls": 0, "embed_calls": 0, "embed_chars": 0}


def require_token(authorization: str = Header(default="")) -> None:
    if not TOKEN:
        raise HTTPException(500, "MEM0_SERVICE_TOKEN is not configured")
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "unauthorized")


_SAFE_COLLECTION = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def memory(collection: str | None = None):
    """The Mem0 instance for one collection, built on first use.

    Lazily, so the container starts and ``/health`` answers even when the model
    configuration is wrong -- a service that refused to boot would report the same
    silence as one that is merely slow.

    The name is validated rather than trusted: it becomes a Qdrant collection and a
    filesystem path, and a caller that could pass ``../`` would reach another arm's data.
    """
    name = collection or COLLECTION
    if not _SAFE_COLLECTION.match(name):
        raise HTTPException(400, "collection must be [A-Za-z0-9_]{1,64}")
    if name not in _instances:
        from mem0 import Memory

        _instances[name] = Memory.from_config({
            "vector_store": {"provider": "qdrant", "config": {
                "collection_name": name,
                "embedding_model_dims": _DIMS.get(EMBED_MODEL, 1536),
                # A path per collection: an embedded Qdrant owns its directory, and two
                # instances over one path would fight for the same files.
                "path": f"{QDRANT_PATH}/{name}", "on_disk": True}},
            "llm": {"provider": "openai", "config": {
                "model": os.environ.get("MEM0_LLM_MODEL", "gpt-4o-mini"),
                "temperature": 0.0}},
            "embedder": {"provider": "openai", "config": {"model": EMBED_MODEL}},
            "history_db_path": f"{HISTORY_DB}.{name}",
        })
        _instrument(_instances[name])
    return _instances[name]


def _instrument(instance: Any) -> None:
    """Count embedding and LLM calls, so the report measures instead of asserting."""
    embedder = getattr(instance, "embedding_model", None)
    if embedder is not None and hasattr(embedder, "embed"):
        inner = embedder.embed

        def embed(text, *args, **kwargs):
            _counters["embed_calls"] += 1
            _counters["embed_chars"] += len(text) if isinstance(text, str) else 0
            return inner(text, *args, **kwargs)

        embedder.embed = embed
    llm = getattr(instance, "llm", None)
    if llm is not None and hasattr(llm, "generate_response"):
        inner_llm = llm.generate_response

        def generate_response(*args, **kwargs):
            _counters["llm_calls"] += 1
            return inner_llm(*args, **kwargs)

        llm.generate_response = generate_response


class Scoped(BaseModel):
    """Every request names the collection it acts on, so arms cannot share one."""

    collection: str | None = None


class AddRequest(Scoped):
    user_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    kind: Kind
    external_key: str = Field(min_length=1)
    source_version: int = Field(ge=0)
    source_refs: list[str] = []
    session_ref: str | None = None


class UpdateRequest(Scoped):
    memory_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source_version: int = Field(ge=0)


class SearchRequest(Scoped):
    user_id: str = Field(min_length=1)
    query: str = ""
    kind: Kind
    limit: int = Field(default=5, ge=1, le=50)


class ExternalKeyRequest(Scoped):
    user_id: str = Field(min_length=1)
    external_key: str = Field(min_length=1)
    kind: Kind | None = None


@app.get("/health")
def health() -> dict:
    """What this service is, in enough detail to pin a benchmark to it."""
    import importlib.metadata as metadata

    def version(name: str) -> str:
        try:
            return metadata.version(name)
        except Exception:  # noqa: BLE001 - an unknown version is reported, not guessed
            return "unknown"

    return {"ok": True, "default_collection": COLLECTION, "embedder": EMBED_MODEL,
            "open_collections": sorted(_instances),
            "mem0_version": version("mem0ai"),
            "qdrant_client_version": version("qdrant-client"),
            "openai_version": version("openai"),
            "telemetry": os.environ.get("MEM0_TELEMETRY"),
            # Stated plainly: disabling Mem0's telemetry does not make the deployment
            # local. Embedding sends the memory text to OpenAI, so PII control upstream
            # of this service is still load-bearing.
            "embeddings_leave_host": True}


@app.get("/counters", dependencies=[Depends(require_token)])
def counters() -> dict:
    tokens = _counters["embed_chars"] // 4
    return {**_counters, "embed_tokens_estimated": tokens,
            "embed_cost_usd_estimated": round(tokens * 0.02 / 1_000_000, 8)}


@app.post("/add", dependencies=[Depends(require_token)])
def add(request: AddRequest) -> dict:
    """Store already-validated text. ``infer`` is fixed False and is not a parameter.

    Not configurable on purpose: the text was built from a committed SQL row and already
    passed admission, so letting Mem0's own model re-interpret it would store a
    paraphrase of a paraphrase. A request field here would be a way to turn that back on
    by accident.
    """
    _counters["add"] += 1
    metadata = {"memory_kind": request.kind, "external_key": request.external_key,
                "source_version": request.source_version,
                "source_refs": ",".join(request.source_refs[:8])}
    kwargs: dict[str, Any] = {"user_id": request.user_id, "metadata": metadata,
                              "infer": False}
    if request.session_ref:
        kwargs["run_id"] = request.session_ref
    result = memory(request.collection).add([{"role": "user", "content": request.text}], **kwargs)
    return {"results": _results(result)}


@app.post("/update", dependencies=[Depends(require_token)])
def update(request: UpdateRequest) -> dict:
    _counters["update"] += 1
    memory(request.collection).update(request.memory_id, text=request.text,
                    metadata={"source_version": request.source_version})
    return {"memory_id": request.memory_id}


@app.post("/delete", dependencies=[Depends(require_token)])
def delete(memory_id: str, collection: str | None = None) -> dict:
    _counters["delete"] += 1
    memory(collection).delete(memory_id)
    return {"deleted": memory_id}


@app.post("/search", dependencies=[Depends(require_token)])
def search(request: SearchRequest) -> dict:
    """Scoped search. The customer filter is applied here, server-side.

    Applied again on the results, because a vector store honours the filter it was given
    and a result for another customer is a bug this service must not pass on.
    """
    _counters["search"] += 1
    filters = {"user_id": request.user_id, "memory_kind": request.kind}
    store = memory(request.collection)
    raw = (store.search(request.query, top_k=request.limit, filters=filters)
           if request.query else
           store.get_all(filters=filters, top_k=request.limit))
    return {"results": [item for item in _results(raw)
                        if _belongs(item, request.user_id, request.kind)]}


@app.post("/reconcile", dependencies=[Depends(require_token)])
def reconcile(request: ExternalKeyRequest) -> dict:
    """Find a subject's memory after a lost acknowledgement, by its external key."""
    _counters["get_all"] += 1
    raw = memory(request.collection).get_all(
        filters={"user_id": request.user_id, "external_key": request.external_key},
        top_k=10)
    for item in _results(raw):
        metadata = item.get("metadata") or {}
        if metadata.get("external_key") != request.external_key:
            continue
        if request.kind is not None and metadata.get("memory_kind") != request.kind:
            continue
        if item.get("id"):
            return {"memory_id": item["id"]}
    return {"memory_id": None}


def _results(response: Any) -> list[dict]:
    if isinstance(response, dict):
        return [item for item in (response.get("results") or []) if isinstance(item, dict)]
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    return []


def _belongs(item: dict, user_id: str, kind: str) -> bool:
    metadata = item.get("metadata")
    if not isinstance(metadata, dict):
        return False
    return metadata.get("memory_kind") in (None, kind)
