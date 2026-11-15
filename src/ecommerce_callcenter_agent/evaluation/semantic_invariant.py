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
from contextlib import closing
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
    jobs_unverified: int = 0
    jobs_cancelled: int = 0
    #: Refs that actually name a memory. A row whose ``mem0_id`` is NULL records that a
    #: write was attempted and its outcome unknown -- counting it as a synced memory is
    #: exactly how eleven unconfirmed writes once read as eleven successes.
    links: int = 0
    links_unresolved: int = 0
    by_status: dict[str, int] = field(default_factory=dict)
    #: What the backend says it is: versions, embedder, telemetry. Reproducibility needs
    #: the stack recorded, not assumed from a requirements file that may have drifted.
    backend: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"required": self.required, "gateway_type": self.gateway_type,
                "auth_verified": self.auth_verified, "jobs_claimed": self.jobs_claimed,
                "jobs_done": self.jobs_done, "jobs_failed": self.jobs_failed,
                "jobs_pending": self.jobs_pending,
                "jobs_unverified": self.jobs_unverified,
                "jobs_cancelled": self.jobs_cancelled,
                "job_status_counts": dict(self.by_status),
                "links_created_or_updated": self.links,
                "links_unresolved": self.links_unresolved,
                "backend": self.backend,
                "errors": self.errors[:10]}

    @property
    def synced_everything(self) -> bool:
        """Only ``done`` with a resolved link counts. Everything else is unfinished.

        ``cancelled`` is excluded deliberately: a job cancelled because a newer version
        superseded it, or because the customer was erased, is a correct outcome and not
        work left undone.
        """
        return (not self.errors and self.jobs_pending == 0 and self.jobs_failed == 0
                and self.jobs_unverified == 0 and self.links_unresolved == 0)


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
    if "full" not in arms:
        raise SemanticPreconditionError("semantic runtime requires the full arm")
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
    # Pinned into the manifest so a later benchmark can be shown to have run the same
    # stack. The service answers for itself: asking the local process would report the
    # versions of a machine that does not hold the memories.
    if hasattr(gateway, "health"):
        try:
            report.backend = gateway.health()
        except Exception:  # noqa: BLE001 - recorded as unknown rather than fatal
            report.backend = {}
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
    return report


def postflight(store_paths: list[Any], report: SemanticReport) -> SemanticReport:
    """Count what the queues ended up holding, across every scenario of the run.

    Takes paths and reopens them. The run closes its stores before the manifest is
    assembled, so holding the live objects meant reading a closed database -- which is
    how the first attempt at this check crashed the run it was meant to describe.
    """
    import sqlite3

    from ecommerce_callcenter_agent.memory.outbox import SyncOutbox

    # The buckets the review set out. Three of them used to collapse into "not pending",
    # which is how a run whose every job ended in needs_reconcile still looked finished.
    unfinished = ("pending", "retry", "leased", "extracting", "validated")
    unverified = ("needs_reconcile", "syncing")

    for path in store_paths:
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
                connection.row_factory = sqlite3.Row
                counts = SyncOutbox(connection).counts()
                refs = connection.execute(
                    "SELECT mem0_id, sync_status FROM mem0_sync_ref").fetchall()
                for status, count in counts.items():
                    report.by_status[status] = report.by_status.get(status, 0) + count
                report.jobs_done += counts.get("done", 0)
                report.jobs_failed += counts.get("dead_letter", 0)
                report.jobs_cancelled += counts.get("cancelled", 0)
                report.jobs_pending += sum(counts.get(s, 0) for s in unfinished)
                report.jobs_unverified += sum(counts.get(s, 0) for s in unverified)
                report.jobs_claimed += sum(counts.values())
                for row in refs:
                    if row["mem0_id"] and row["sync_status"] == "current":
                        report.links += 1
                    else:
                        report.links_unresolved += 1
        except Exception as error:  # noqa: BLE001 - an unverified database cannot pass
            report.errors.append(f"{path}: {type(error).__name__}")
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


def freshness(store: Any, *, scenario_id: str, call: str) -> dict[str, Any] | None:
    """Whether the memories a continuity call depends on were synced before it ran.

    Checked at the boundary rather than at the end of the run, because the end answers a
    different question. A job that finishes after the call that needed it leaves the run
    looking fully synced while that call saw nothing -- and the carry-over it missed is
    then read as the agent failing to use memory it had.

    Returns ``None`` when nothing was outstanding, or a record of what was, which the run
    reports as a freshness failure rather than silently attributing to the agent.
    """
    connection = getattr(store, "connection", None)
    if connection is None:
        return None
    rows = connection.execute(
        "SELECT status, count(*) AS n FROM mem0_sync_outbox "
        "WHERE status NOT IN ('done', 'cancelled') GROUP BY status").fetchall()
    outstanding = {row["status"]: row["n"] for row in rows}
    if not outstanding:
        return None
    return {"scenario_id": scenario_id, "call": call, "outstanding": outstanding}
