"""Drive scenarios through the real agent and write a trace per configuration.

The comparison is the point. ``full`` runs with a memory store; ``baseline_no_memory`` runs
with the same agent, the same model and the same scenarios and no store at all — not a store
that is ignored, but none, because the baseline has to be the condition the metrics are
defined against rather than a feature flag whose other branch might leak.

Each configuration gets its own database file and its own runtime, so one run cannot read what
the other wrote. Each call gets its own session, because a scenario's calls are days apart and
sharing a session would carry working state across the gap — continuity that came from a
conversation that never ended is not memory, and crediting it would measure nothing.

The store is **not** reset between calls of one scenario, which is the entire experiment: call
two must find what call one wrote. It is reset between scenarios, so one customer's history
cannot answer another's questions.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices, close_session
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.evaluation.scenarios import (
    CallPlan, ScenarioPlan, load_scenarios,
)
from ecommerce_callcenter_agent.evaluation.trace import (
    TraceRow, TraceWriter, facts_used_for, memory_writes_for,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

FULL = "full"
BASELINE = "baseline_no_memory"


@dataclass
class RunConfig:
    """How to build the agent for one configuration.

    ``client_factory`` is a callable rather than an instance so each scenario gets a fresh
    model: one that remembered the previous scenario's conversation would be a second,
    invisible memory, and the comparison would measure that too.

    ``crm_factory`` may return the same client every time. A commerce client holds a
    connection, not conversation state, and the live one has to be entered as a context
    manager once for the whole run; handing out a fresh unentered one per scenario would fail
    on the first tool call.
    """

    name: str
    client_factory: Callable[[], Any]
    crm_factory: Callable[[], Any] | None = None
    rag_client_factory: Callable[[], Any] | None = None
    model: str = "fast"
    with_memory: bool = True
    db_dir: Path | None = None
    turn_timeout: float = 30.0


@dataclass
class RunReport:
    """What the run produced, including what it could not."""

    trace_path: Path
    rows: int = 0
    scenarios: int = 0
    turns_failed: int = 0
    failures: list[dict] = field(default_factory=list)


class ScenarioRunner:
    """Runs one configuration over a scenario directory."""

    def __init__(self, config: RunConfig, *, run_id: str = "local") -> None:
        self.config = config
        self.run_id = run_id
        # Learnt from the first turn that resolves, then reused across the scenario's later
        # calls. Not derived from the phone number: the id belongs to the CRM, and guessing it
        # would read an empty profile and report a memory failure that never happened.
        self._customer_ref: str | None = None

    async def run(self, scenarios_dir: str | Path, trace_path: str | Path) -> RunReport:
        plans = load_scenarios(scenarios_dir)
        report = RunReport(trace_path=Path(trace_path))
        with TraceWriter(trace_path) as writer:
            for plan in plans:
                await self._run_scenario(plan, writer, report)
                report.scenarios += 1
            report.rows = writer.rows
        return report

    async def _run_scenario(self, plan: ScenarioPlan, writer: TraceWriter,
                            report: RunReport) -> None:
        self._customer_ref = None
        services = self._services(plan)
        runtime = AgentRuntime(
            self.config.client_factory(),
            model=self.config.model,
            crm_client=self.config.crm_factory() if self.config.crm_factory else None,
            rag_client=self.config.rag_client_factory() if self.config.rag_client_factory else None,
            memory=services, turn_timeout=self.config.turn_timeout)
        try:
            for call in plan.calls:
                await self._run_call(plan, call, runtime, services, writer, report)
        finally:
            if services is not None:
                services.store.close()

    def _services(self, plan: ScenarioPlan) -> MemoryServices | None:
        """A fresh store per scenario, or none at all for the baseline."""
        if not self.config.with_memory:
            return None
        directory = self.config.db_dir or Path("runs") / "memory"
        directory.mkdir(parents=True, exist_ok=True)
        store = SqliteMemoryStore(directory / f"{plan.scenario_id}.sqlite3")
        store.migrate()
        return MemoryServices(store=store)

    async def _run_call(self, plan: ScenarioPlan, call: CallPlan, runtime: AgentRuntime,
                        services: MemoryServices | None, writer: TraceWriter,
                        report: RunReport) -> None:
        brief_latency = self._brief_latency(plan, call, services)
        for index, customer_text in enumerate(call.turns, start=1):
            row = await self._run_turn(plan, call, index, customer_text, runtime,
                                        services, report)
            if index == 1:
                row.call_brief_latency_ms = brief_latency
            writer.write(row)
        await self._close(call, runtime)

    def _brief_latency(self, plan: ScenarioPlan, call: CallPlan,
                       services: MemoryServices | None) -> int | None:
        """Build the brief and time it, for a returning caller only.

        Measured from before the first database read, which is the closest this harness gets
        to "from the identification event": the phone arrives with the request, so recognition
        is the moment the call starts. ``None`` for the baseline and for a first call, because
        the schema's field is about a brief that was actually produced.
        """
        if services is None or call.call == "call_1" or self._customer_ref is None:
            return None
        started = time.perf_counter_ns()
        recall = services.recall_engine(call.call_date)
        if recall.profile_view(self._customer_ref).facts:
            brief = recall.call_brief(
                customer_ref=self._customer_ref, customer_phone=plan.customer_phone,
                customer_name=plan.customer_name, started_at_ns=started)
            return brief["latency_ms"]
        return None

    async def _run_turn(self, plan: ScenarioPlan, call: CallPlan, index: int,
                        customer_text: str, runtime: AgentRuntime,
                        services: MemoryServices | None,
                        report: RunReport) -> TraceRow:
        recalled = self._recalled_before(plan, call, services)
        request = AgentRequest(
            session_id=call.session_id, turn_id=f"{call.call}-t{index}",
            message=customer_text, channel=call.channel,
            call_date=call.call_date.isoformat(),
            identifiers=call.identifiers if index == 1 else {})
        started = time.perf_counter_ns()
        response = await runtime.run(request)
        total_ms = (time.perf_counter_ns() - started) // 1_000_000
        if response.status != "completed":
            report.turns_failed += 1
            report.failures.append({
                "scenario_id": plan.scenario_id, "call": call.call, "turn": index,
                "status": response.status,
                "error": response.error.code if response.error else None})
        agent_text = response.reply or ""
        tool_calls = [dict(item) for item in response.tool_calls]
        row = TraceRow(
            run_id=self.run_id, config=self.config.name, scenario_id=plan.scenario_id,
            call=call.call, turn=index, customer_text=customer_text,
            agent_text=agent_text, tool_calls=tool_calls,
            # One measurement, reported in both fields. The harness has no streaming, so
            # there is no first token distinct from the finished reply, and inventing a
            # smaller ttft would understate the metric the latency guide asks for.
            ttft_ms=int(total_ms), total_ms=int(total_ms),
            customer_input_mode=call.input_mode)
        row.facts_used = facts_used_for(recalled, agent_text=agent_text,
                                        tool_calls=tool_calls)
        if services is not None:
            row.memory_writes = self._writes_for(call, index, services)
        await self._observe_identity(call, runtime)
        return row

    async def _observe_identity(self, call: CallPlan, runtime: AgentRuntime) -> None:
        """Note the customer id the agent resolved, once it has one."""
        if self._customer_ref is not None:
            return
        state = await runtime.session_state(call.session_id)
        identity = (state or {}).get("identity") or {}
        if identity.get("status") == "resolved" and identity.get("customer_ref"):
            self._customer_ref = identity["customer_ref"]

    def _recalled_before(self, plan: ScenarioPlan, call: CallPlan,
                         services: MemoryServices | None):
        """The facts available to this turn, read before it runs.

        Read before rather than after, because a fact the turn itself wrote was not carried
        over — it was just learnt, and counting it would credit carry-over for a value the
        customer had only now said.
        """
        if services is None or self._customer_ref is None:
            return ()
        recall = services.recall_engine(call.call_date)
        # Quote history as well as the profile. Three graded carry-over slots are prices and
        # promotions, which are not facts about a person and so are not in ``profile_view``;
        # reading only that group made them unreachable by ``facts_used`` no matter how
        # faithfully the agent repeated them.
        return (*recall.profile_view(self._customer_ref).facts,
                *recall.quoted_facts(self._customer_ref))

    def _writes_for(self, call: CallPlan, index: int,
                    services: MemoryServices) -> list[dict]:
        """Writes this turn committed, found by the operation ids the bridge derives.

        Looked up from the ledger rather than returned through the runtime, because a write
        happens after the response is built and the response is what a caller gets back. The
        ids are derivable, which is what makes this possible without widening the agent's
        public contract.
        """
        prefix = f"{call.session_id}|{call.call}-t{index}|"
        receipts = [_Receipt(operation_id)
                    for operation_id in services.store.find_operations(prefix)]
        return memory_writes_for(services.store, receipts) if receipts else []

    async def _close(self, call: CallPlan, runtime: AgentRuntime) -> None:
        """Close the call's session so the next call sees a finished episode.

        A scenario's call really did end — the turns ran out — so this is the one place in the
        system where an automatic close is honest. A live session has no such signal, which is
        why the runtime leaves it to the host.
        """
        state = await runtime.session_state(call.session_id)
        if state:
            runtime.close_session(state)


@dataclass(frozen=True)
class _Receipt:
    """Just enough of a receipt to look one up: the projection reads the ledger itself."""

    operation_id: str
