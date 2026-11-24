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

import logging
import re

import json
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator
from ecommerce_callcenter_agent.evaluation.speech_rules import bind_trace_file
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.evaluation.scenarios import (
    CallPlan, ScenarioPlan, load_scenarios,
)
from ecommerce_callcenter_agent.evaluation.trace import (
    TraceRow, TraceWriter, memory_writes_for,
)
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

FULL = "full"
BASELINE = "baseline_no_memory"

_log = logging.getLogger(__name__)

#: Qdrant collection names are restricted; anything else becomes an underscore so a
#: scenario id with a dash cannot silently land in a differently-named namespace.



@dataclass(frozen=True)
class TurnProgress:
    config: str
    scenario_id: str
    call: str
    turn: int
    status: Literal["running", "written"]
    completed: int
    total: int
    turns_failed: int


def evaluation_customer(plan: ScenarioPlan) -> dict | None:
    """Synthetic registration is opt-in; existing BTC CRM ambiguity stays intact."""
    if not plan.raw.get("synthetic_customer", plan.scenario_id.startswith("C5")):
        return None
    identities = {}
    for call in plan.calls:
        for key, value in call.identifiers.items():
            if key in {"zalo_id", "fb_id"}:
                prior = identities.setdefault(key, value)
                if prior != value:
                    raise ValueError(f"{plan.scenario_id}: conflicting synthetic {key} values")
    return {"customer_id": f"eval:{plan.scenario_id}", "phone": plan.customer_phone,
            "name": plan.customer_name or plan.scenario_id,
            "honorific": plan.honorific or "bạn", **identities}


@dataclass
class RunConfig:
    """How to build the agent for one configuration.

    ``client_factory`` is a callable rather than an instance so each scenario gets a fresh
    model: one that remembered the previous scenario's conversation would be a second,
    invisible memory, and the comparison would measure that too.

    ``crm_factory`` may share one entered connection across scenarios. With ``crm_fixtures``
    enabled, its trusted evaluation API resets commerce before each scenario and imports
    only the history declared before the current call. Fixture preparation never populates
    agent state or memory; identity resolution still reads CRM through the normal path.
    """

    name: str
    client_factory: Callable[[], Any]
    crm_factory: Callable[[], Any] | None = None
    rag_client_factory: Callable[[], Any] | None = None
    model: str = "fast"
    with_memory: bool = True
    db_dir: Path | None = None
    turn_timeout: float = 30.0
    annotator: Any | None = None
    on_progress: Callable[[TurnProgress], None] | None = None
    crm_fixtures: bool = False
    improvement_release: str = "baseline"
    improvement_service: Any | None = None
    #: Entered commerce clients, one per concurrent scenario. Commerce fixture state is
    #: reset per scenario on its server, so scenarios that run at the same time must not
    #: share one. With fewer than two clients scenarios run one after another.
    crm_pool: list | None = None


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

    def __init__(self, config: RunConfig, *, run_id: str = "local",
                 run_nonce: str = "") -> None:
        self.config = config
        self.run_id = run_id
        #: Distinguishes this attempt from an earlier one with the same run_id, so a
        #: re-run cannot read the memories a previous attempt left behind.
        self.run_nonce = run_nonce
        # Learnt from the first turn that resolves, then reused across the scenario's later
        # calls. Not derived from the phone number: the id belongs to the CRM, and guessing it
        # would read an empty profile and report a memory failure that never happened.
        self._customer_ref: str | None = None
        self._rejections = None
        self._briefs = None
        #: Every scenario's store, so the run can be inspected afterwards.
        self._stores: list[Path] = []

    async def run(self, scenarios_dir: str | Path, trace_path: str | Path) -> RunReport:
        if self.config.annotator is None:
            self.config.annotator = RuleAnnotator()
        plans = load_scenarios(scenarios_dir)
        if not plans:
            raise ValueError("No scenarios found")
        self._total_turns = sum(len(call.turns) + 1 for plan in plans for call in plan.calls)
        if self.config.crm_fixtures and self.config.crm_factory is None:
            raise ValueError("CRM fixtures require a CRM client")
        if not self.config.crm_fixtures:
            for plan in plans:
                if any(call.spec.get("seed_history") for call in plan.calls):
                    raise ValueError(
                        f"{plan.scenario_id}: seed_history requires trusted CRM fixture setup; "
                        "enable crm_fixtures with an evaluation-mode commerce client")
        trace_path = Path(trace_path)
        if trace_path.exists():
            raise FileExistsError(f"Refusing to overwrite evaluation trace: {trace_path}")
        if self.config.with_memory:
            directory = self.config.db_dir or Path("runs") / "memory"
            for plan in plans:
                path = directory / f"{plan.scenario_id}.sqlite3"
                if path.exists():
                    raise FileExistsError(f"Refusing reused evaluation memory: {path}")
        report = RunReport(trace_path=Path(trace_path))
        self._audit_path = Path(trace_path).with_suffix(".annotations.jsonl")
        with ExitStack() as stack:
            writer = stack.enter_context(TraceWriter(trace_path))
            audit = stack.enter_context(self._audit_path.open("w", encoding="utf-8"))
            raw = stack.enter_context(trace_path.with_suffix(".raw.jsonl").open("w", encoding="utf-8"))
            rejections = stack.enter_context(
                trace_path.with_suffix(".rejections.jsonl").open("w", encoding="utf-8"))
            briefs = stack.enter_context(
                trace_path.with_suffix(".brief.jsonl").open("w", encoding="utf-8"))
            self._audit = audit
            self._raw = raw
            self._rejections = rejections
            self._briefs = briefs
            if self.config.improvement_service is not None:
                self._improvement_path = trace_path.with_suffix(".improvement.jsonl")
                self._improvement = stack.enter_context(
                    self._improvement_path.open("w", encoding="utf-8"))
            pool = self.config.crm_pool or []
            if len(pool) < 2:
                for plan in plans:
                    await self._run_scenario(plan, writer, report)
                    report.scenarios += 1
            else:
                await self._run_concurrently(plans, pool, writer, report)
            report.rows = writer.rows
        # Rows are written turn by turn; which product a call is about is known only once
        # the call has ended, so claims are bound to it over the finished trace.
        bind_trace_file(trace_path)
        return report

    async def _run_concurrently(self, plans, pool, writer: TraceWriter,
                                report: RunReport) -> None:
        """Run scenarios side by side, one commerce server each.

        What a scenario owns stays its own: a fresh model client, a fresh memory store and
        its own commerce server (reset at its start), and its own resolved
        customer, held on a per-scenario copy of this runner. Shared are only the output
        files (rows are grouped by scenario and call when graded, so their interleaving
        does not matter), the stateless policy search, and the counters.
        """
        import asyncio
        import copy
        import dataclasses

        free: asyncio.Queue = asyncio.Queue()
        for client in pool:
            free.put_nowait(client)

        async def one(plan: ScenarioPlan) -> None:
            client = await free.get()
            try:
                worker = copy.copy(self)
                worker.config = dataclasses.replace(
                    self.config, crm_factory=lambda: client, crm_pool=None)
                await worker._run_scenario(plan, writer, report)
                report.scenarios += 1
            finally:
                free.put_nowait(client)

        await asyncio.gather(*(one(plan) for plan in plans))

    async def _run_scenario(self, plan: ScenarioPlan, writer: TraceWriter,
                            report: RunReport) -> None:
        # Label the trace rows this scenario produces. Without the arm, a refusal
        # recorded by the order guard cannot be attributed to full or to baseline, and
        # the two arms' counts were only ever available added together.
        capture_trace.set_context(run_id=self.run_id, config=self.config.name,
                                  scenario_id=plan.scenario_id)
        self._customer_ref = None
        crm = self.config.crm_factory() if self.config.crm_factory else None
        if self.config.crm_fixtures:
            customer = evaluation_customer(plan)
            if customer is None:
                await crm.begin_scenario(plan.scenario_id)
            else:
                await crm.begin_scenario(plan.scenario_id, customer)
        services = self._services(plan)
        runtime = AgentRuntime(
            self.config.client_factory(),
            model=self.config.model,
            crm_client=crm,
            rag_client=self.config.rag_client_factory() if self.config.rag_client_factory else None,
            memory=services, turn_timeout=self.config.turn_timeout,
            improvement_service=self.config.improvement_service)
        try:
            for call in plan.calls:
                entries = call.spec.get("seed_history")
                # Earlier sessions are the system's memory: the run without memory does not get
                # them (an order that exists in the shop is the CRM's, and every run sees it).
                to_crm = entries if services is not None else [
                    entry for entry in entries or [] if "session_id" not in entry]
                if to_crm:
                    customer = {
                        key: value for key, value in {
                            "phone": plan.customer_phone,
                            "name": plan.customer_name,
                            "honorific": plan.honorific,
                        }.items() if value is not None
                    }
                    seeded = await crm.seed_history(
                        scenario_id=plan.scenario_id, call_ref=call.call,
                        call_date=call.call_date.isoformat(), customer=customer, entries=to_crm)
                    await self._seed_memory(runtime, services, seeded.get("customer_id"), entries)
                await self._run_call(plan, call, runtime, services, writer, report)
        finally:
            if services is not None:
                services.store.close()

    async def _seed_memory(self, runtime, services: MemoryServices | None,
                           customer_id: str | None, entries: list[dict]) -> None:
        """Load a scenario's seed_history into memory as sessions that already happened."""
        if services is None or not customer_id:
            return
        from ecommerce_callcenter_agent.agent.seed_history import (
            model_summary_reader, seed_memory_from_history)
        report = await seed_memory_from_history(
            services, customer_id, entries, summary_reader=model_summary_reader(runtime))
        if report.skipped:
            logging.getLogger(__name__).warning("seed_history not fully loaded: %s", report.skipped)
        # The customer is known before the first call, so what was seeded counts as carried over.
        self._customer_ref = customer_id

    def _services(self, plan: ScenarioPlan) -> MemoryServices | None:
        """A fresh store per scenario, or none at all for the baseline."""
        if not self.config.with_memory:
            return None
        directory = self.config.db_dir or Path("runs") / "memory"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{plan.scenario_id}.sqlite3"
        if path.exists():
            raise FileExistsError(
                f"Refusing reused evaluation memory: {path}; choose a new output directory")
        store = SqliteMemoryStore(path)
        store.migrate()
        # The path, not the store: the run closes every store before the manifest is
        # assembled, and postflight reopens these to count what the queues ended up
        # holding.
        self._stores.append(path)
        return MemoryServices(store)

    async def _run_call(self, plan: ScenarioPlan, call: CallPlan, runtime: AgentRuntime,
                        services: MemoryServices | None, writer: TraceWriter,
                        report: RunReport) -> None:
        # Freeze provenance at the CALL boundary. Reading afresh every turn credits facts
        # learnt earlier in this same call as if they came from a previous session.
        prior_customer = self._customer_ref
        self._trace_vault = PIIVault()
        self._trace_vault.token(plan.customer_phone, "PHONE")
        prior_facts = self._recalled_before(plan, call, services)
        history: list[dict] = []
        brief_latency = self._brief_latency(plan, call, services)
        for index, customer_text in enumerate(call.turns, start=1):
            self._notify_turn(plan, call, index, "running", writer, report)
            row = await self._run_turn(
                plan, call, index, customer_text, runtime, services, report,
                prior_customer=prior_customer, prior_facts=prior_facts, history=history)
            if index == 1:
                row.call_brief_latency_ms = brief_latency
            writer.write(row)
            self._notify_turn(plan, call, index, "written", writer, report)
        continuation_turn = len(call.turns) + 1
        self._notify_turn(plan, call, continuation_turn, "running", writer, report)
        row = await self._run_turn(
            plan, call, continuation_turn, "", runtime, services, report,
            prior_customer=prior_customer, prior_facts=prior_facts, history=history,
            continuation=True)
        writer.write(row)
        self._notify_turn(plan, call, continuation_turn, "written", writer, report)
        await self._close(call, runtime)

    def _notify_turn(self, plan: ScenarioPlan, call: CallPlan, index: int,
                     status: Literal["running", "written"], writer: TraceWriter,
                     report: RunReport) -> None:
        if self.config.on_progress is not None:
            self.config.on_progress(TurnProgress(
                config=self.config.name, scenario_id=plan.scenario_id,
                call=call.call, turn=index, status=status,
                completed=writer.rows, total=self._total_turns,
                turns_failed=report.turns_failed))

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
                        report: RunReport, *, prior_customer: str | None,
                        prior_facts: tuple, history: list[dict],
                        continuation: bool = False) -> TraceRow:
        started = time.perf_counter_ns()
        first_token_ms = first_sentence_ms = ready_ms = None
        if continuation:
            response = await runtime.continue_session(
                call.session_id, f"{call.call}-t{index}", call.call_date.isoformat())
        else:
            request = AgentRequest(
                session_id=call.session_id, turn_id=f"{call.call}-t{index}",
                message=customer_text, channel=call.channel,
                call_date=call.call_date.isoformat(),
                identifiers=call.identifiers if index == 1 else {})
            response = None
            async for event in runtime.run_stream(request):
                now = (time.perf_counter_ns() - started) // 1_000_000
                if event["type"] == "first_token" and first_token_ms is None:
                    first_token_ms = now
                elif event["type"] == "sentence" and first_sentence_ms is None:
                    first_sentence_ms = now
                elif event["type"] == "reply_ready":
                    ready_ms = now
                elif event["type"] == "final":
                    response = event["response"]
        elapsed_ms = (time.perf_counter_ns() - started) // 1_000_000
        # Total is when the finished reply existed, not when memory finished writing it.
        total_ms = ready_ms if ready_ms is not None else elapsed_ms
        if response.status != "completed":
            report.turns_failed += 1
            report.failures.append({
                "scenario_id": plan.scenario_id, "call": call.call, "turn": index,
                "status": response.status,
                "error": response.error.code if response.error else None})
        agent_text = response.reply or ""
        # The submitted trace records what the tools really ran with (phone, address); the
        # annotator model and the operational sidecars get the masked view of the same calls.
        tool_calls = runtime.system_value_for_trace(call.session_id, response.tool_calls)
        audit_tool_calls = runtime.redact_value_for_trace(call.session_id, response.tool_calls)
        row = TraceRow(
            run_id=self.run_id, config=self.config.name, scenario_id=plan.scenario_id,
            call=call.call, turn=index,
            customer_text=self._trace_vault.render_audit(customer_text),
            agent_text=runtime.redact_for_trace(call.session_id, agent_text), tool_calls=tool_calls,
            # ttft is when the first sentence reached the customer -- the thing the latency
            # guide asks for. A turn that sent no sentence early (a host continuation, a reply
            # rewritten after a bad first sentence) has one measurement for both.
            ttft_ms=int(first_sentence_ms if first_sentence_ms is not None else total_ms),
            total_ms=int(total_ms),
            customer_input_mode=call.input_mode)
        await self._observe_identity(call, runtime)
        # A shared phone / speaker change must never inherit the preceding customer's facts.
        eligible = prior_facts if self._customer_ref == prior_customer else ()
        candidates = [
            {"key": fact.btc_export_key, "value": fact.value, "source": fact.source_ref}
            for fact in eligible if fact.is_usable
        ]
        audit_memory_writes: list = []
        if services is not None:
            writes = self._writes_for(call, index, services)
            row.memory_writes = runtime.system_value_for_trace(call.session_id, writes)
            audit_memory_writes = runtime.redact_value_for_trace(call.session_id, writes)
        await self._write_rejections(plan, call, index, runtime)
        await self._write_brief(plan, call, index, runtime)
        raw_row = {**row.to_json(), "tool_calls": audit_tool_calls,
                   "memory_writes": audit_memory_writes}
        self._raw.write(json.dumps({
            "row": raw_row, "status": response.status,
            "prior_facts": candidates, "history": list(history),
        }, ensure_ascii=False, allow_nan=False) + "\n")
        self._raw.flush()
        annotation = await self.config.annotator.annotate(
            agent_text=row.agent_text, customer_text=row.customer_text,
            history=list(history), prior_facts=candidates, tool_calls=audit_tool_calls)
        row.questions = [item.model_dump(mode="json") for item in annotation.questions]
        row.claims = [item.model_dump(mode="json", exclude_none=True) for item in annotation.claims]
        row.facts_used = list(annotation.facts_used)
        if self.config.improvement_service is not None:
            self._improvement.write(json.dumps({
                "run_id": self.run_id, "scenario_id": plan.scenario_id,
                "call": call.call, "turn": index,
                "release_id": runtime.context.improvement_release_id,
                "exemplar_ids": list(runtime.context.used_exemplar_ids),
            }, ensure_ascii=False, allow_nan=False) + "\n")
            self._improvement.flush()
        # Keep classifier evidence separate: the BTC trace schema remains unchanged.
        self._audit.write(json.dumps({
            "scenario_id": plan.scenario_id, "call": call.call, "turn": index,
            "prior_facts": candidates, "history": history,
            "customer_text": row.customer_text, "agent_text": row.agent_text,
            "tool_calls": audit_tool_calls, "annotation": annotation.model_dump(mode="json"),
            # Time to the model's first token: internal only, never part of the BTC trace row.
            "ttft_gen_ms": first_token_ms,
            # Every model and tool call of the turn, timed, with the prompt tokens the
            # provider served from its cache (agent/timeline.py).
            "timeline": runtime.turn_timeline(call.session_id),
        }, ensure_ascii=False, allow_nan=False) + "\n")
        self._audit.flush()
        if customer_text:
            history.append({"role": "user", "content": row.customer_text})
        history.append({"role": "assistant", "content": row.agent_text})
        return row


    async def _observe_identity(self, call: CallPlan, runtime: AgentRuntime) -> None:
        """Refresh identity every turn; unresolved/changed identity invalidates carry-over."""
        state = await runtime.session_state(call.session_id)
        identity = (state or {}).get("identity") or {}
        self._customer_ref = (
            identity.get("customer_ref") if identity.get("status") == "resolved" else None)

    def _recalled_before(self, plan: ScenarioPlan, call: CallPlan,
                         services: MemoryServices | None):
        """Snapshot usable facts from completed calls before the new call starts.

        Never refresh this snapshot within a call: that would admit same-call learning.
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

    async def _write_rejections(self, plan: ScenarioPlan, call: CallPlan, index: int,
                                runtime: AgentRuntime) -> None:
        """Append this turn's refused tool attempts to the sidecar.

        A sidecar rather than a trace column: the BTC grader matches ``order.create`` on
        arguments alone, so a refused attempt inside ``tool_calls`` would score as a
        created order. Nothing reads this file back -- not the prompt, not the annotator.
        """
        if self._rejections is None:
            return
        state = await runtime.session_state(call.session_id)
        turn_id = f"{call.call}-t{index}"
        refused = [item for item in (state.get("rejected_calls") or [])
                   if item.get("turn_id") == turn_id]
        if not refused:
            return
        self._rejections.write(json.dumps({
            "run_id": self.run_id, "config": self.config.name,
            "scenario_id": plan.scenario_id, "call": call.call, "turn": index,
            "rejected_calls": refused,
        }, ensure_ascii=False, allow_nan=False) + chr(10))
        self._rejections.flush()

    async def _write_brief(self, plan: ScenarioPlan, call: CallPlan, index: int,
                           runtime: AgentRuntime) -> None:
        """Record what the brief actually carried into this turn's prompt.

        A sidecar, never a trace column: the BTC schema has no field for it and inventing
        one would change the canonical artifact.

        It exists because ``facts_used`` cannot say where a fact came from: the brief is
        what memory actually put in front of the model.
        """
        if self._briefs is None:
            return
        state = await runtime.session_state(call.session_id)
        brief = state.get("call_brief") or {}
        meta = brief.get("_budget_meta") or {}
        self._briefs.write(json.dumps({
            "run_id": self.run_id, "config": self.config.name,
            "scenario_id": plan.scenario_id, "call": call.call, "turn": index,
            "available": brief.get("available"),
            "profile_facts": sorted(brief.get("profile_facts") or {}),
            "must_not_ask": brief.get("must_not_ask") or [],
            "omitted_for_budget": brief.get("omitted_for_budget") or [],
            "budget_status": brief.get("budget_status"),
            "brief_tokens": meta.get("tokens_after"),
        }, ensure_ascii=False, allow_nan=False) + chr(10))
        self._briefs.flush()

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
        writes = memory_writes_for(services.store, receipts) if receipts else []
        # The runner owns the real BTC locator; the general runtime deliberately does not.
        for entry in writes:
            entry["source"] = f"{call.call}#turn{index}"
        return writes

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
