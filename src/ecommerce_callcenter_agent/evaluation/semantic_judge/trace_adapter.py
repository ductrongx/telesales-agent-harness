"""From a run directory on disk to journey units the judge can read.

Two shapes of run dir exist in this repo and both are read here, because both are traces of
the same agent written by the same code:

* a **simulator run** (``run_simulator.py``): ``seed_<n>/<variant>.jsonl`` per seed, plus
  ``simulator_log.jsonl`` and ``simulator_debug.jsonl`` for the whole run, plus the
  ``scenarios/`` copy the run made of the scenarios it used;
* an **evaluation run** (``run_eval.py``): ``<variant>.jsonl`` at the top level, with the
  scenario directory recorded in ``run.json``.

Nothing is re-run to judge: a journey is assembled from files that already exist. The
per-call grouping, the prior-call rows, the annotation and Call Brief sidecars all come from
``judge_context.load_call_units`` -- the loader the BTC harness uses -- so the two judges
cannot disagree about what the trace says.

**Ground truth is kept apart from what the agent could know.** A journey carries the
scenario spec (``success_if``, ``expected_outcome``, ``must_not_ask``, ``seed_history``)
only so the judge can compare; :mod:`.evidence` labels it as organiser ground truth that was
never shown to the agent, and a finding that blames the agent for not knowing it is a
finding about the dataset, not about the agent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ecommerce_callcenter_agent.evaluation.judge_context import (
    CallUnit, canonical_json, load_call_units, load_scenario_map, read_jsonl, sha256_text,
)

FULL = "full"
BASELINE = "baseline_no_memory"
_SEED_DIR = re.compile(r"^seed_(\d+)$")


@dataclass(frozen=True)
class JourneyUnit:
    """One customer journey: every call of one scenario, in order, for one variant/seed.

    Journey level is the default unit because the questions worth asking of this system --
    did memory carry across calls, did the story stay consistent, did the agent hand off at
    the right moment -- are not answerable inside a single call.
    """

    run_id: str
    variant: str
    scenario_id: str
    calls: tuple[CallUnit, ...]
    seed: int | None = None
    trace_path: Path | None = None
    sim_logs: tuple[dict, ...] = ()
    sim_debug: tuple[dict, ...] = ()
    source: str = "evaluation"

    @property
    def journey_id(self) -> str:
        suffix = f"#seed{self.seed}" if self.seed is not None else ""
        return f"{self.scenario_id}@{self.variant}{suffix}"

    @property
    def scenario(self) -> dict[str, Any]:
        return self.calls[0].scenario if self.calls else {}

    @property
    def rows(self) -> tuple[dict, ...]:
        return tuple(row for call in self.calls for row in call.rows)

    @property
    def trace_hash(self) -> str:
        """Identity of the material judged. Any change re-judges rather than reusing."""
        return sha256_text(canonical_json([list(self.rows), list(self.sim_logs)]))

    def call(self, name: str) -> CallUnit | None:
        for unit in self.calls:
            if unit.call == name:
                return unit
        return None

    def sim_log_for(self, call: str) -> dict | None:
        for entry in self.sim_logs:
            if entry.get("call") == call:
                return entry
        return None

    def sim_debug_for(self, call: str) -> dict | None:
        for entry in self.sim_debug:
            if entry.get("call") == call:
                return entry
        return None

    @property
    def is_simulated(self) -> bool:
        return self.source == "simulator"


@dataclass(frozen=True)
class RunLayout:
    """Where a run dir keeps the things the judge reads."""

    run_dir: Path
    source: str
    scenarios_dir: Path
    traces: tuple[tuple[int | None, Path], ...]
    simulator_log: Path | None = None
    simulator_debug: Path | None = None
    extras: dict[str, Any] = field(default_factory=dict)


def _scenarios_dir(run_dir: Path, override: str | Path | None) -> Path:
    if override:
        path = Path(override)
        if not path.exists():
            raise FileNotFoundError(f"{path}: scenario directory does not exist")
        return path
    local = run_dir / "scenarios"
    if local.is_dir() and any(local.glob("*.json")):
        return local
    from ecommerce_callcenter_agent.evaluation.judge import scenarios_dir_for
    return scenarios_dir_for(run_dir)


def describe_run(run_dir: str | Path, *, variant: str = FULL,
                 scenarios: str | Path | None = None) -> RunLayout:
    """Work out what kind of run dir this is and which files belong to the judge."""
    base = Path(run_dir)
    if not base.is_dir():
        raise FileNotFoundError(f"{base}: not a run directory")
    seed_dirs = sorted(
        ((int(_SEED_DIR.match(path.name).group(1)), path) for path in base.iterdir()
         if path.is_dir() and _SEED_DIR.match(path.name)),
        key=lambda item: item[0])
    scenarios_dir = _scenarios_dir(base, scenarios)
    if seed_dirs:
        traces = []
        for seed, path in seed_dirs:
            trace = path / f"{variant}.jsonl"
            if trace.exists():
                traces.append((seed, trace))
        if not traces:
            raise FileNotFoundError(
                f"{base}: no seed_*/{variant}.jsonl; seeds found: "
                + ", ".join(str(seed) for seed, _ in seed_dirs))
        log = base / "simulator_log.jsonl"
        debug = base / "simulator_debug.jsonl"
        report = base / "simulator_report.json"
        return RunLayout(
            run_dir=base, source="simulator", scenarios_dir=scenarios_dir,
            traces=tuple(traces), simulator_log=log if log.exists() else None,
            simulator_debug=debug if debug.exists() else None,
            extras={"report": str(report)} if report.exists() else {})
    trace = base / f"{variant}.jsonl"
    if not trace.exists():
        available = ", ".join(path.name for path in sorted(base.glob("*.jsonl")))
        raise FileNotFoundError(
            f"{trace} does not exist; run dir holds: {available or 'no trace'}")
    return RunLayout(run_dir=base, source="evaluation", scenarios_dir=scenarios_dir,
                     traces=((None, trace),))


def _sidecars(trace: Path) -> tuple[Path | None, Path | None]:
    stem = trace.name.removesuffix(".jsonl")
    annotations = trace.with_name(f"{stem}.annotations.jsonl")
    briefs = trace.with_name(f"{stem}.brief.jsonl")
    return (annotations if annotations.exists() else None,
            briefs if briefs.exists() else None)


def journeys_from_trace(trace: Path, scenarios: dict[str, dict[str, Any]], *,
                        seed: int | None = None, source: str = "evaluation",
                        sim_logs: Iterable[dict] = (),
                        sim_debug: Iterable[dict] = ()) -> list[JourneyUnit]:
    """Group one trace file into journeys, one per scenario, calls in scenario order."""
    annotations, briefs = _sidecars(trace)
    units = load_call_units(trace, scenarios, annotations_path=annotations,
                            briefs_path=briefs)
    logs = [entry for entry in sim_logs
            if seed is None or int(entry.get("seed", seed)) == seed]
    debug = [entry for entry in sim_debug
             if seed is None or int(entry.get("seed", seed)) == seed]
    grouped: dict[str, list[CallUnit]] = {}
    for unit in units:
        grouped.setdefault(unit.scenario_id, []).append(unit)
    journeys: list[JourneyUnit] = []
    for scenario_id, calls in sorted(grouped.items()):
        calls.sort(key=lambda unit: (unit.call_index, unit.call))
        journeys.append(JourneyUnit(
            run_id=calls[0].run_id, variant=calls[0].variant, scenario_id=scenario_id,
            calls=tuple(calls), seed=seed, trace_path=trace, source=source,
            sim_logs=tuple(entry for entry in logs
                           if entry.get("scenario_id") == scenario_id),
            sim_debug=tuple(entry for entry in debug
                            if entry.get("scenario_id") == scenario_id)))
    return journeys


def load_journeys(run_dir: str | Path, *, variant: str = FULL,
                  scenarios: str | Path | None = None,
                  scenario_ids: Iterable[str] | None = None,
                  seeds: Iterable[int] | None = None) -> list[JourneyUnit]:
    """Every journey in a run dir, simulator or evaluation, ready to judge."""
    layout = describe_run(run_dir, variant=variant, scenarios=scenarios)
    scenario_map = load_scenario_map(layout.scenarios_dir)
    sim_logs = read_jsonl(layout.simulator_log) if layout.simulator_log else []
    sim_debug = read_jsonl(layout.simulator_debug) if layout.simulator_debug else []
    wanted_seeds = {int(seed) for seed in seeds} if seeds is not None else None
    wanted_ids = {str(item) for item in scenario_ids} if scenario_ids is not None else None
    journeys: list[JourneyUnit] = []
    for seed, trace in layout.traces:
        if wanted_seeds is not None and seed is not None and seed not in wanted_seeds:
            continue
        journeys.extend(journeys_from_trace(
            trace, scenario_map, seed=seed, source=layout.source,
            sim_logs=sim_logs, sim_debug=sim_debug))
    if wanted_ids is not None:
        journeys = [journey for journey in journeys if journey.scenario_id in wanted_ids]
    return journeys


def load_single_trace(trace: str | Path, *, scenarios: str | Path,
                      seed: int | None = None) -> list[JourneyUnit]:
    """Judge one trace file directly (``--trace``), with the scenario dir given."""
    path = Path(trace)
    scenario_map = load_scenario_map(scenarios)
    seed_from_dir = _SEED_DIR.match(path.parent.name)
    source = "simulator" if seed_from_dir else "evaluation"
    if seed is None and seed_from_dir:
        seed = int(seed_from_dir.group(1))
    sim_logs: list[dict] = []
    sim_debug: list[dict] = []
    if source == "simulator":
        for candidate, target in ((path.parent.parent / "simulator_log.jsonl", sim_logs),
                                  (path.parent.parent / "simulator_debug.jsonl", sim_debug)):
            if candidate.exists():
                target.extend(read_jsonl(candidate))
    return journeys_from_trace(path, scenario_map, seed=seed, source=source,
                               sim_logs=sim_logs, sim_debug=sim_debug)


def journey_summary(journey: JourneyUnit) -> dict[str, Any]:
    """A compact description for a plan or a dry run: no transcript, no PII."""
    return {
        "journey_id": journey.journey_id, "run_id": journey.run_id,
        "variant": journey.variant, "seed": journey.seed, "source": journey.source,
        "scenario_id": journey.scenario_id,
        "calls": [unit.call for unit in journey.calls],
        "turns": len(journey.rows),
        "tool_calls": sum(len(row.get("tool_calls") or []) for row in journey.rows),
        "memory_writes": sum(len(row.get("memory_writes") or []) for row in journey.rows),
        "has_simulator_log": bool(journey.sim_logs),
        "trace_hash": journey.trace_hash,
    }


def run_manifest(layout: RunLayout) -> dict[str, Any]:
    return {
        "run_dir": str(layout.run_dir), "source": layout.source,
        "scenarios_dir": str(layout.scenarios_dir),
        "traces": [{"seed": seed, "path": str(path)} for seed, path in layout.traces],
        "simulator_log": str(layout.simulator_log) if layout.simulator_log else None,
        "simulator_debug": str(layout.simulator_debug) if layout.simulator_debug else None,
        **({"extras": layout.extras} if layout.extras else {}),
    }
