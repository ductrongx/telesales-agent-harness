"""Shared MCP client: the single path from the agent to commerce tools.

B's graph and C's identity resolver both call this. Nothing else may import the BTC reference
module, so a tool result always comes from a real MCP round trip.

Three responsibilities the caller depends on:

* **Naming.** MCP publishes provider-safe names; the BTC scorer matches dotted business names.
  Every result carries ``business_name``, and that is the value a trace must record.
* **Error class.** ``validation``, ``business``, ``transport``, ``timeout`` and ``protocol`` mean
  different things to the agent. A BTC ``{"error": "unknown_sku"}`` is a *business* answer on a
  successful call, never a failure, and a timeout leaves the outcome *unknown*.
* **Trust boundary.** ``list_tools()`` hides trusted tools, so the model never sees the CRM tool.
  Calling one, or passing an argument reserved for trusted callers, requires an explicit context
  built by host code — never taken from model-produced arguments.

Results are serialised through one lock per client: the BTC module keeps mutable state, and a read
tool may read it.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

ErrorKind = Literal["validation", "business", "transport", "timeout", "protocol"]

#: Arguments only host code may supply; a model must not put a phone number in tool arguments.
TRUSTED_ARGS: frozenset[str] = frozenset({"customer_phone"})

#: Substrings that identify a server-side *input* rejection rather than a server defect.
_VALIDATION_MARKERS = (
    "invalid_argument",
    "validation error",
    "missing required argument",
    "unexpected_keyword_argument",
    "input validation error",
)

DEFAULT_TIMEOUT_SECONDS = 15.0
#: Placeholder in configs/mcp.json replaced by the interpreter running this client.
PYTHON_PLACEHOLDER = "${PYTHON}"


class TrustedContext:
    """Marker an authorised caller constructs to reach a trusted tool.

    Only host code should build one. It is deliberately not parsed from tool arguments, so a model
    cannot mint one by emitting a field.

    ``identifiers`` carries the channel identity the host resolved -- phone, zalo_id, fb_id -- and
    is how a verified identity reaches commerce authorization. It rides on this object rather than
    in tool arguments for exactly the reason above: arguments are model-writable and this is not.
    The server resolves the identifiers against CRM itself and binds only on a unique match, so
    this presents what the gateway observed rather than asserting who the customer is.
    """

    __slots__ = ("reason", "identifiers")

    def __init__(self, reason: str, identifiers: dict[str, str] | None = None) -> None:
        if not reason.strip():
            raise ValueError("TrustedContext requires a reason")
        clean = {key: value.strip()
                 for key, value in (identifiers or {}).items()
                 if key in {"phone", "zalo_id", "fb_id"}
                 and isinstance(value, str) and value.strip()}
        if identifiers and not clean:
            raise ValueError("TrustedContext identifiers must include phone, zalo_id, or fb_id")
        self.reason = reason
        self.identifiers: dict[str, str] | None = clean or None


@dataclass(frozen=True)
class ToolFailure:
    kind: ErrorKind
    code: str
    message: str

    def as_contract_error(self):
        """Translate into B's ``Error`` envelope with ``source='mcp'``."""
        from ecommerce_callcenter_agent.agent.contracts import Error

        return Error(code=self.code, message=self.message, source="mcp")


@dataclass(frozen=True)
class ToolResult:
    """One executed tool call. ``business_name`` is what a trace records."""

    business_name: str
    mcp_name: str
    arguments: dict[str, Any]
    status: Literal["ok", "error"]
    duration_ms: int
    model_safe: bool
    data: Any = None
    error: ToolFailure | None = None
    correlation_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def as_span(self) -> dict[str, Any]:
        """A PII-safe record of this call, for a latency/failure log.

        Carries argument **names** only. An argument value may be a phone number, so values never
        enter a span; the payload is excluded for the same reason. This is deliberately a plain
        dict rather than an external tracing client: `docs/technology_decisions.md` lists Langfuse
        under "Chưa cần", so the data is produced here and the sink stays the caller's decision.
        """
        return {
            "correlation_id": self.correlation_id,
            "span": "mcp.tool_call",
            "business_name": self.business_name,
            "mcp_name": self.mcp_name,
            "arg_names": sorted(self.arguments),
            "status": self.status,
            "error_kind": self.error.kind if self.error else None,
            "error_code": self.error.code if self.error else None,
            "duration_ms": self.duration_ms,
            "model_safe": self.model_safe,
        }

    def as_tool_call(self) -> dict[str, Any]:
        """Shape B records in ``AgentState.tool_calls``, per ``contracts.ToolCall``.

        ``result`` is omitted when there is none: the contract distinguishes an absent result from
        a JSON ``null``.
        """
        call: dict[str, Any] = {"name": self.business_name, "args": dict(self.arguments)}
        # A received business refusal is still the real tool result, not a fabricated transport
        # failure. Preserve it for policy/agent consumers just as successful data is preserved.
        if self.data is not None:
            call["result"] = self.data
        return call


@dataclass
class _ToolSpec:
    mcp_name: str
    business_name: str
    visibility: str
    input_schema: dict[str, Any]
    description: str | None


@dataclass
class ServerConfig:
    name: str
    command: str
    args: list[str]
    cwd: Path | None
    env: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, config_path: str | Path, server: str = "commerce") -> ServerConfig:
        path = Path(config_path).resolve()
        document = json.loads(path.read_text(encoding="utf-8"))
        servers = document.get("mcpServers") or {}
        if server not in servers:
            raise KeyError(
                f"server {server!r} is not configured in {path}; found {sorted(servers)}"
            )
        entry = servers[server]
        command = entry.get("command")
        if not command:
            raise KeyError(f"server {server!r} in {path} has no command")
        # configs/mcp.json lives beside the repository root, and cwd is relative to it.
        repo_root = path.parent.parent
        raw_cwd = entry.get("cwd")
        return cls(
            name=server,
            command=sys.executable if command == PYTHON_PLACEHOLDER else command,
            args=list(entry.get("args") or []),
            cwd=(repo_root / raw_cwd).resolve() if raw_cwd else None,
            env=dict(entry.get("env") or {}),
        )


class CommerceMCPClient:
    """Owns one stdio subprocess and one MCP session for the duration of ``async with``."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        serialize: bool = True,
        evaluation_mode: bool = False,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be positive; an unbounded call is not allowed")
        self._config = config
        self._timeout = timeout
        self._evaluation_mode = evaluation_mode
        self._client: Client | None = None
        self._tools: dict[str, _ToolSpec] = {}
        self._by_business: dict[str, str] = {}
        self._lock = asyncio.Lock() if serialize else None
        self._closed = False
        #: Identifiers the server session is currently bound to, so a verified identity costs one
        #: round-trip per call rather than one per tool call. None means nothing is bound, which
        #: is also the state the server starts and resets to.
        self._bound: dict[str, str] | None = None

    @classmethod
    def from_config(
        cls, config_path: str | Path, server: str = "commerce", **kwargs: Any
    ) -> CommerceMCPClient:
        return cls(ServerConfig.load(config_path, server), **kwargs)

    # ---------------------------------------------------------------- lifecycle

    async def __aenter__(self) -> Self:
        env = {**os.environ, **self._config.env}
        if self._evaluation_mode:
            env["COMMERCE_EVAL_FIXTURES"] = "1"
        transport = StdioTransport(
            command=self._config.command,
            args=self._config.args,
            env=env,
            cwd=str(self._config.cwd) if self._config.cwd else None,
            # Tie the subprocess to this context so exiting really terminates it.
            keep_alive=False,
        )
        self._client = Client(transport)
        self._bound = None   # a fresh subprocess has nobody bound
        try:
            await self._client.__aenter__()
        except Exception as exc:
            self._client = None
            raise ConnectionError(f"cannot start MCP server {self._config.name!r}: {exc}") from exc
        await self._discover()
        self._closed = False
        return self

    async def begin_scenario(self, scenario_id: str) -> None:
        """Reset evaluation-only CRM runtime state for a scenario."""
        self._require_evaluation_mode()
        await self._fixture_call(
            "evaluation.begin_scenario",
            {"scenario_id": scenario_id},
        )

    async def seed_history(
        self,
        *,
        scenario_id: str,
        call_ref: str,
        call_date: str,
        customer: dict[str, Any],
        entries: list[dict[str, Any]],
    ) -> None:
        """Seed historical CRM calls for one evaluation call."""
        self._require_evaluation_mode()
        await self._fixture_call(
            "evaluation.seed_history",
            {
                "scenario_id": scenario_id,
                "call_ref": call_ref,
                "call_date": call_date,
                "customer": customer,
                "entries": entries,
            },
        )

    def _require_evaluation_mode(self) -> None:
        if not self._evaluation_mode:
            raise RuntimeError("evaluation fixture APIs require evaluation_mode=True")

    async def _fixture_call(self, name: str, arguments: dict[str, Any]) -> None:
        result = await self.call_tool(
            name, arguments, trusted_context=TrustedContext("evaluation fixture setup")
        )
        if not result.ok:
            code = result.error.code if result.error else "unknown_error"
            raise RuntimeError(f"evaluation fixture tool {name!r} failed ({code})")
        if name == "evaluation.begin_scenario":
            # The server drops its verified identity when a scenario begins, so a cached binding
            # here would claim an identity the server no longer holds.
            self.forget_identity()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the session and terminate the subprocess. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        client, self._client = self._client, None
        self._tools, self._by_business = {}, {}
        if client is None:
            return
        try:
            await client.__aexit__(None, None, None)
        except Exception:
            # Teardown failures must not mask the caller's own exception.
            pass

    def _require_session(self) -> Client:
        if self._client is None:
            raise RuntimeError("client is not connected; use 'async with CommerceMCPClient(...)'")
        return self._client

    # ---------------------------------------------------------------- discovery

    async def _discover(self) -> None:
        client = self._require_session()
        try:
            discovered = await asyncio.wait_for(client.list_tools(), timeout=self._timeout)
        except asyncio.TimeoutError as exc:
            raise TimeoutError("timed out listing tools") from exc
        specs: dict[str, _ToolSpec] = {}
        for tool in discovered:
            meta = tool.meta or {}
            business = meta.get("business_name")
            # Fail safe: an unlabelled tool is treated as trusted, so it stays away from the model.
            visibility = meta.get("visibility", "trusted")
            specs[tool.name] = _ToolSpec(
                mcp_name=tool.name,
                business_name=business or tool.name,
                visibility=visibility,
                input_schema=dict(tool.input_schema or {}),
                description=tool.description,
            )
        self._tools = specs
        self._by_business = {s.business_name: s.mcp_name for s in specs.values()}

    async def list_tools(
        self, visibility: Literal["model_safe", "trusted", "all"] = "model_safe"
    ) -> list[_ToolSpec]:
        """Return discovered tools. The default omits trusted tools, so the model never sees them."""
        self._require_session()
        specs = sorted(self._tools.values(), key=lambda s: s.mcp_name)
        if visibility == "all":
            return specs
        return [s for s in specs if s.visibility == visibility]

    def business_name(self, mcp_name: str) -> str:
        spec = self._tools.get(mcp_name)
        return spec.business_name if spec else mcp_name

    def resolve(self, name: str) -> str | None:
        """Accept either a published MCP name or a dotted business name."""
        if name in self._tools:
            return name
        return self._by_business.get(name)

    # ---------------------------------------------------------------- execution

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        trusted_context: TrustedContext | None = None,
        timeout: float | None = None,
        correlation_id: str | None = None,
    ) -> ToolResult:
        """Validate, execute over MCP, and return a classified result. Never raises for tool faults.

        Only a programming error (calling without a session) raises; every tool-level problem comes
        back as ``ToolResult`` with ``status='error'`` and a typed ``error.kind``.
        """
        self._require_session()
        args = dict(arguments or {})
        started = time.perf_counter()

        def fail(kind: ErrorKind, code: str, message: str, mcp_name: str = "") -> ToolResult:
            return ToolResult(
                business_name=self.business_name(mcp_name) if mcp_name else name,
                mcp_name=mcp_name or name,
                arguments=args,
                status="error",
                duration_ms=int((time.perf_counter() - started) * 1000),
                model_safe=True,
                error=ToolFailure(kind=kind, code=code, message=message),
                correlation_id=correlation_id,
            )

        resolved = self.resolve(name)
        if resolved is None:
            return fail(
                "validation", "unknown_tool",
                f"tool {name!r} is not published by this server; available: "
                f"{sorted(self._tools)}",
            )
        spec = self._tools[resolved]

        guard = self._check_authorisation(spec, args, trusted_context)
        if guard is not None:
            return fail(*guard, mcp_name=resolved)

        schema_problem = _validate_arguments(spec.input_schema, args)
        if schema_problem is not None:
            return fail("validation", "invalid_arguments", schema_problem, mcp_name=resolved)

        deadline = self._timeout if timeout is None else timeout
        if deadline <= 0:
            return fail("validation", "invalid_timeout", "timeout must be positive",
                        mcp_name=resolved)

        if trusted_context is not None and trusted_context.identifiers:
            bind_problem = await self._bind_identity(trusted_context.identifiers, deadline)
            if bind_problem is not None:
                return fail(*bind_problem, mcp_name=resolved)

        try:
            if self._lock is not None:
                async with self._lock:
                    outcome = await self._invoke(resolved, args, deadline)
            else:
                outcome = await self._invoke(resolved, args, deadline)
        except asyncio.TimeoutError:
            return fail(
                "timeout", "tool_timeout",
                f"tool {spec.business_name} exceeded {deadline:g}s; the outcome is unknown and the "
                "call must not be assumed to have failed",
                mcp_name=resolved,
            )
        except (ConnectionError, BrokenPipeError, OSError, RuntimeError) as exc:
            return fail("transport", "transport_failure",
                        f"MCP transport failed: {type(exc).__name__}: {exc}", mcp_name=resolved)
        except Exception as exc:  # noqa: BLE001 - last resort, classified as protocol
            return fail("protocol", "protocol_failure",
                        f"unexpected MCP failure: {type(exc).__name__}: {exc}", mcp_name=resolved)

        return self._classify(spec, args, outcome, started, correlation_id)

    async def _bind_identity(
        self, identifiers: dict[str, str], deadline: float
    ) -> tuple[ErrorKind, str, str] | None:
        """Bind the server session to a verified customer, or explain why it cannot be.

        Returns None on success, including when the binding is already in place. A server with
        no ``session.bind_call`` is left alone, so this client still works against one that
        predates commerce authorization.
        """
        if self._bound == identifiers:
            return None
        if self.resolve("session.bind_call") is None:
            return None
        self._bound = None
        try:
            outcome = await self._invoke("session_bind_call", dict(identifiers), deadline)
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed failure below
            return ("transport", "identity_bind_failed",
                    f"could not bind a verified identity: {type(exc).__name__}: {exc}")
        payload = getattr(outcome, "data", None)
        if not isinstance(payload, dict) or payload.get("bound") is not True:
            reason = payload.get("reason") if isinstance(payload, dict) else "unknown"
            # Fail closed: an unverified caller is refused here rather than passed through for
            # the order tools to decide.
            return ("validation", "identity_not_verified",
                    f"no verified customer identity for this call ({reason})")
        self._bound = dict(identifiers)
        return None

    def forget_identity(self) -> None:
        """Drop the cached binding, for when the server's own binding is known to be gone."""
        self._bound = None

    async def _invoke(self, mcp_name: str, args: dict[str, Any], deadline: float):
        client = self._require_session()
        return await asyncio.wait_for(
            # raise_on_error=False keeps a tool fault as data, so classification does not depend
            # on exception types.
            client.call_tool(mcp_name, args, raise_on_error=False),
            timeout=deadline,
        )

    def _check_authorisation(
        self, spec: _ToolSpec, args: dict[str, Any], context: TrustedContext | None
    ) -> tuple[ErrorKind, str, str] | None:
        if spec.visibility != "model_safe" and context is None:
            return (
                "validation", "trusted_tool_requires_context",
                f"tool {spec.business_name} is trusted-only and needs a TrustedContext supplied by "
                "host code; it is not available to the model",
            )
        reserved = sorted(TRUSTED_ARGS & set(args))
        brief = args.get("brief")
        if spec.business_name == "handoff.transfer" and isinstance(brief, dict):
            reserved.extend(
                f"brief.{key}" for key in ("customer_phone", "customer_name") if key in brief)
        if reserved and context is None:
            return (
                "validation", "trusted_argument_requires_context",
                f"argument(s) {reserved} may only be supplied by a trusted caller, not by the model",
            )
        return None

    def _classify(
        self, spec: _ToolSpec, args: dict[str, Any], outcome: Any, started: float,
        correlation_id: str | None = None,
    ) -> ToolResult:
        elapsed = int((time.perf_counter() - started) * 1000)
        model_safe = spec.visibility == "model_safe"

        def result(status, data=None, error=None) -> ToolResult:
            return ToolResult(
                business_name=spec.business_name, mcp_name=spec.mcp_name, arguments=args,
                status=status, duration_ms=elapsed, model_safe=model_safe, data=data, error=error,
                correlation_id=correlation_id,
            )

        if getattr(outcome, "is_error", False):
            message = _text_of(outcome)
            lowered = message.lower()
            if "unauthorized" in lowered:
                # A refused call, not a broken one: this caller may not act on this object. Kept
                # out of the protocol bucket so a security denial is never read, by a person or
                # by the eval taxonomy, as a server defect.
                return result("error",
                              error=ToolFailure("validation", "unauthorized", message))
            kind: ErrorKind = (
                "validation" if any(m in lowered for m in _VALIDATION_MARKERS) else "protocol"
            )
            code = "invalid_arguments" if kind == "validation" else "tool_fault"
            return result("error", error=ToolFailure(kind=kind, code=code, message=message))

        data = getattr(outcome, "data", None)
        if data is None:
            return result(
                "error",
                error=ToolFailure("protocol", "empty_result",
                                  f"tool {spec.business_name} returned no structured content"),
            )
        # A BTC business refusal: the call succeeded, the business answer is negative.
        if isinstance(data, dict) and "error" in data:
            return result(
                "error", data=data,
                error=ToolFailure("business", str(data["error"]),
                                  f"{spec.business_name} reports {data['error']!r}"),
            )
        # Defence in depth: the server already strips internal fields from model-safe tools.
        return result("ok", data=_public(data) if model_safe else data)


def _text_of(outcome: Any) -> str:
    parts: list[str] = []
    for block in getattr(outcome, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
    return " ".join(parts) or "tool reported an error without a message"


def _public(payload: Any) -> Any:
    if isinstance(payload, dict):
        return {k: _public(v) for k, v in payload.items() if not str(k).startswith("_")}
    if isinstance(payload, list):
        return [_public(item) for item in payload]
    return payload


_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
}


def _validate_arguments(schema: dict[str, Any], args: dict[str, Any]) -> str | None:
    """Reject bad arguments before they reach the wire. Returns a message, or None when valid.

    Deliberately narrow: required keys, unknown keys when the schema forbids extras, and the
    declared scalar types. The server validates authoritatively; this exists so an obvious mistake
    never becomes a round trip.
    """
    properties = schema.get("properties") or {}
    missing = [key for key in schema.get("required") or [] if key not in args]
    if missing:
        return f"missing required argument(s): {sorted(missing)}"
    if schema.get("additionalProperties") is False:
        unknown = sorted(set(args) - set(properties))
        if unknown:
            return f"unknown argument(s): {unknown}; accepted: {sorted(properties)}"
    for key, value in args.items():
        spec = properties.get(key)
        if not isinstance(spec, dict) or value is None:
            continue
        declared = spec.get("type")
        names = [declared] if isinstance(declared, str) else []
        if not names and isinstance(spec.get("anyOf"), list):
            names = [opt.get("type") for opt in spec["anyOf"] if isinstance(opt, dict)]
            if "null" in names:
                names = [n for n in names if n and n != "null"]
        expected: tuple[type, ...] = tuple(
            t for name in names for t in _JSON_TYPES.get(name or "", ())
        )
        if not expected:
            continue
        # bool is a subclass of int; a boolean is not an acceptable integer here.
        if isinstance(value, bool) and bool not in expected:
            return f"argument {key!r} must be {names}, got boolean"
        if not isinstance(value, expected):
            return f"argument {key!r} must be {names}, got {type(value).__name__}"
    return None
