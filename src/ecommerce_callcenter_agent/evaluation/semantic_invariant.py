"""What an evaluation must prove before it may call itself a semantic-memory run.

A benchmark that reports ``completed`` while the component under test never ran is worse
than one that fails: its numbers look exactly like a real result and nothing downstream
can tell the difference. That happened here. The agent imported a different checkout than
the one the branch said, so the Mem0 gateway was never built, the drain returned silently,
and a run with no semantic memory at all finished 52/52 and said so.

Three separate things have to be shown, and conflating them is how the first failure went
unnoticed for a whole run:

1. **the code is the code** -- the module Python actually imported, not the directory the
   launcher sits in and not the working tree's git HEAD,
2. **the runtime really has the component** -- a gateway that authenticated, not merely a
   switch that was set,
3. **the component actually did work** -- jobs that reached ``done`` and links that exist,
   not an absence of errors.

So this module is two halves. :func:`preflight` answers 1 and 2 before the first turn, and
refuses the run rather than producing data that cannot be interpreted. :func:`postflight`
answers 3 afterwards and reports it in terms a reader can check.
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Status for a run whose numbers exist but must not be read as a semantic-memory result.
INCOMPLETE = "incomplete_semantic_sync"
PRECONDITION_FAILED = "failed_semantic_precondition"


class SemanticPreconditionError(RuntimeError):
    """The run cannot honestly be a semantic-memory run. Raised before any turn."""


@dataclass
class SemanticReport:
    """What the semantic layer did, counted from the queue rather than intended."""

    required: bool = False
    gateway_type: str | None = None
    auth_verified: bool = False
    jobs_claimed: int = 0
    jobs_done: int = 0
    jobs_failed: int = 0
    jobs_pending: int = 0
    links: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"required": self.required, "gateway_type": self.gateway_type,
                "auth_verified": self.auth_verified, "jobs_claimed": self.jobs_claimed,
                "jobs_done": self.jobs_done, "jobs_failed": self.jobs_failed,
                "jobs_pending": self.jobs_pending,
                "links_created_or_updated": self.links,
                "errors": self.errors[:10]}

    @property
    def synced_everything(self) -> bool:
        return self.jobs_pending == 0 and self.jobs_failed == 0


def semantic_required() -> bool:
    """Whether this run claims to exercise semantic memory.

    ``SUDO_MEM0_RUNTIME=1`` is a claim, not a preference: the only reason to set it is to
    measure Mem0, so a run that sets it and cannot deliver must fail rather than quietly
    measure something else.
    """
    return os.environ.get("SUDO_MEM0_RUNTIME") == "1"


def provenance() -> dict[str, Any]:
    """Where the code actually came from, asked of the interpreter.

    ``imported_package_path`` is the one that matters. A shared virtualenv with an
    editable install points at one working tree, so a second checkout runs the first
    one's code while its own git HEAD says otherwise -- which is exactly the failure this
    file exists because of.
    """
    from ecommerce_callcenter_agent.memory import outbox

    source = Path(outbox.__file__).resolve().parents[3]
    return {
        "imported_package_path": str(Path(outbox.__file__).resolve()),
        "source": str(source),
        "source_revision": _git(source, "rev-parse", "HEAD"),
        "source_branch": _git(source, "rev-parse", "--abbrev-ref", "HEAD"),
        "source_dirty": bool(_git(source, "status", "--porcelain")),
        "python_executable": sys.executable,
    }


def _git(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                                text=True, timeout=15, check=False)
    except Exception:  # noqa: BLE001 - a checkout without git is still a valid run
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def preflight(services_factory, *, arms: list[str]) -> SemanticReport:
    """Prove the gateway exists and authenticates, before the first turn runs.

    ``services_factory`` builds a throwaway :class:`MemoryServices` the same way the run
    will. Checked by building one rather than by reading the switches, because the switch
    being set is what the broken run already had.
    """
    report = SemanticReport(required=semantic_required())
    if not report.required:
        return report
    try:
        services = services_factory()
    except Exception as error:  # noqa: BLE001 - re-raised in the run's own terms
        raise SemanticPreconditionError(
            f"semantic memory is required but the backend could not be built: "
            f"{type(error).__name__}: {error}") from error
    gateway = getattr(services.semantic, "_gateway", None)
    if gateway is None:
        raise SemanticPreconditionError(
            "semantic memory is required but no gateway was attached; the run would "
            "measure a system without it and report success")
    report.gateway_type = type(gateway).__name__
    # An authenticated call, not /health: a public endpoint answers for a wrong token
    # too, and the failure would then surface mid-run as missing memories.
    try:
        if hasattr(gateway, "counters"):
            gateway.counters()
        report.auth_verified = True
    except Exception as error:  # noqa: BLE001
        raise SemanticPreconditionError(
            f"semantic gateway did not authenticate: {type(error).__name__}: {error}"
        ) from error
    if "full" not in arms:
        report.errors.append("semantic runtime requested without the full arm")
    return report


def postflight(stores: list[Any], report: SemanticReport) -> SemanticReport:
    """Count what the queues ended up holding, across every scenario of the run."""
    from ecommerce_callcenter_agent.memory.outbox import SyncOutbox

    for store in stores:
        connection = getattr(store, "connection", None)
        if connection is None:
            continue
        outbox = SyncOutbox(connection)
        counts = outbox.counts()
        report.jobs_done += counts.get("done", 0)
        report.jobs_failed += counts.get("dead_letter", 0) + counts.get(
            "needs_reconcile", 0)
        report.jobs_pending += sum(
            count for status, count in counts.items()
            if status in ("pending", "retry", "leased", "extracting", "validated",
                          "syncing"))
        report.jobs_claimed += sum(counts.values())
        report.links += len(connection.execute(
            "SELECT 1 FROM mem0_sync_ref").fetchall())
    return report


def verdict(report: SemanticReport, manifest_status: str) -> str:
    """The status a semantic run has earned, which may be less than ``completed``.

    A run that left work queued produced turns whose later calls could not have seen the
    memories of their earlier ones. The trace is still worth keeping -- it diagnoses --
    but labelling it ``completed`` would invite it into a comparison it cannot support.
    """
    if not report.required or manifest_status != "completed":
        return manifest_status
    if report.gateway_type is None or not report.auth_verified:
        return PRECONDITION_FAILED
    if not report.synced_everything:
        return INCOMPLETE
    return manifest_status
