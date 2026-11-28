"""Drive the real agent with a simulated customer instead of the scripted turns.

``SimulationRunner`` is the evaluation ``ScenarioRunner`` with one method replaced: how a
call's customer turns are produced. Everything else -- fresh memory per scenario, CRM
fixtures, trace rows, annotation, PII redaction -- is the same code the BTC trace comes
from, so a simulated trace can be graded by ``evals/reference_eval.py`` unchanged.

The agent receives only the customer's words. Scenario ground truth (``must_not_ask``,
``success_if``, ``expected_outcome``) stays inside ``RuleEngine``.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

from ecommerce_callcenter_agent.evaluation.runner import ScenarioRunner
from ecommerce_callcenter_agent.evaluation.scenarios import CallPlan, ScenarioPlan
from ecommerce_callcenter_agent.simulator.personas import (
    Persona,
    load_personas,
    resolve_persona,
)
from ecommerce_callcenter_agent.simulator.rules import (
    AgentTurn,
    Reaction,
    RuleEngine,
    TurnAnalysis,
    is_question_item,
)
from ecommerce_callcenter_agent.catalog.provider import active_catalog
from ecommerce_callcenter_agent.simulator.speaker import CustomerSpeaker, render_facts
from ecommerce_callcenter_agent.simulator.state import CallLog

def product_names(path: Path | None = None) -> dict[str, str]:
    """SKU -> product name, so the customer says the product name, not its "SKU-..." code."""
    names: dict[str, str] = {}
    products = active_catalog().products() if path is None else json.loads(path.read_bytes())["products"]
    for product in products:
        names[product["sku"]] = product["name"]
        for variant in product.get("variants") or []:
            if variant.get("sku"):
                names[variant["sku"]] = product["name"]
    return names


def prior_facts(plan: ScenarioPlan, call: CallPlan) -> dict[str, Any]:
    """What the customer knows when this call starts (spec §1 ``facts``).

    Facts established in every earlier call, plus orders the scenario seeds into CRM
    before this call (a customer remembers what they bought), plus who they are.
    """
    facts: dict[str, Any] = {}
    if plan.customer_name:
        facts["customer_name"] = plan.customer_name
    facts["phone"] = plan.customer_phone
    for earlier in plan.calls:
        if earlier.call >= call.call:
            break
        facts.update(earlier.spec.get("facts_established") or {})
    seeded = [entry for c in plan.calls if c.call <= call.call
              for entry in (c.spec.get("seed_history") or [])]
    if seeded:
        facts["don_da_mua"] = seeded
    return facts


def goal_for(plan: ScenarioPlan, call: CallPlan) -> str:
    """``customer_goal`` of this call; later calls often omit it and continue the first."""
    if call.spec.get("customer_goal"):
        return call.spec["customer_goal"]
    for earlier in reversed([c for c in plan.calls if c.call < call.call]):
        if earlier.spec.get("customer_goal"):
            return "tiếp tục: " + earlier.spec["customer_goal"]
    return plan.raw.get("notes") or "liên hệ shop"


class CallSimulation:
    """One simulated customer for one call: rule engine + persona speaker."""

    def __init__(self, plan: ScenarioPlan, call: CallPlan, persona: Persona,
                 speaker: CustomerSpeaker, seed: int, names: dict[str, str],
                 requested_persona: str | None = None) -> None:
        self.plan, self.call, self.persona = plan, call, persona
        self.speaker, self.seed, self.names = speaker, seed, names
        self.requested_persona = requested_persona
        self.honorific = plan.honorific or "chị"
        # The dàn ý is the clean wording: ASR noise is the speech channel's, not the
        # customer's intent, and the persona model rewords it anyway.
        outline = list(call.spec.get("customer_turns") or call.turns)
        facts = prior_facts(plan, call)
        goal = goal_for(plan, call)
        self.engine = RuleEngine(
            persona=persona, call=call.call, honorific=self.honorific, goal=goal,
            prior_facts=facts, call_facts=call.spec.get("facts_established") or {},
            outline=outline, must_not_ask=call.spec.get("must_not_ask") or [],
            expected_outcome=call.spec.get("expected_outcome"),
            success_if=call.spec.get("success_if"))
        gender = f"Bạn xưng '{self.honorific}'"
        if plan.customer_name:
            gender += f", tên {plan.customer_name}"
        # BTC's persona prompt, filled; nothing from the grading fields goes in.
        self.system_prompt = persona.render(
            goal=goal, facts=render_facts(facts, names),
            turn_outline=" | ".join(f"({i + 1}) {t}" for i, t in enumerate(outline))) + f"\n{gender}."
        self.transcript: list[tuple[str, str]] = []
        self.events: list[dict] = []
        self.result: Reaction | None = None

    async def opening(self) -> str:
        reaction = self.engine.opening()
        return await self._speak(reaction)

    async def respond(self, row: dict[str, Any], *, failed: bool = False) -> str | None:
        """The customer's next words, or None when the call is over."""
        turn = AgentTurn.from_row(row, failed=failed)
        self.transcript.append(("Nhân viên", turn.text))
        pending = {i: self.engine.outline[i] for i in self.engine.state.pending
                   if is_question_item(self.engine.outline[i])}
        analysis = (await self.speaker.analyze(
            customer_text=row.get("customer_text") or "", agent_text=turn.text,
            pending=pending, seed=self.seed) if not turn.silent else TurnAnalysis())
        reaction = self.engine.react(turn, analysis)
        self.events.append({"turn": row.get("turn"), "fired": reaction.fired,
                            "patience": self.engine.state.patience,
                            "off_topic": analysis.off_topic,
                            "skipped": sorted(analysis.already_answered)})
        if reaction.end:
            self.result = reaction
            if reaction.final_line:
                self.transcript.append(("Khách", reaction.final_line))
            return None
        return await self._speak(reaction)

    async def _speak(self, reaction: Reaction) -> str:
        text = await self.speaker.say(
            system_prompt=self.system_prompt, honorific=self.honorific,
            transcript=self.transcript, reaction=reaction, product_names=self.names,
            seed=self.seed)
        self.transcript.append(("Khách", text))
        return text

    def log(self) -> CallLog:
        st = self.engine.state
        result = self.result
        return CallLog(
            scenario_id=self.plan.scenario_id, call=self.call.call,
            persona_id=self.persona.persona_id, seed=self.seed,
            patience_trace=st.patience_trace,
            outcome=result.outcome if result else "timeout",
            n_turns=st.customer_turns,
            ended_by=result.ended_by if result else "timeout")

    def debug(self) -> dict[str, Any]:
        st = self.engine.state
        return {**self.log().to_json(), "persona_requested": self.requested_persona,
                "irritation": st.irritation, "committed": st.committed,
                "asked_slots": sorted(st.asked_slots), "events": self.events,
                "transcript": [{"speaker": w, "text": t} for w, t in self.transcript]}


class SimulationRunner(ScenarioRunner):
    """``ScenarioRunner`` whose customer is a simulator rather than a script."""

    def __init__(self, config, *, speaker: CustomerSpeaker, seed: int,
                 run_id: str = "local", run_nonce: str = "",
                 personas: dict[str, Persona] | None = None) -> None:
        super().__init__(config, run_id=run_id, run_nonce=run_nonce)
        self.speaker = speaker
        self.seed = seed
        self.personas = personas or load_personas()
        self.names = product_names()
        #: Shared by the per-scenario copies ``_run_concurrently`` makes.
        self.call_logs: list[CallLog] = []
        self.debug_logs: list[dict] = []

    async def _run_call(self, plan: ScenarioPlan, call: CallPlan, runtime, services,
                        writer, report) -> None:
        requested = plan.raw.get("persona")
        persona = resolve_persona(requested, self.personas)
        sim = CallSimulation(plan, call, persona, self.speaker, self.seed, self.names,
                             requested_persona=requested)
        # Simulated speech is clean text, except on a chat channel the scenario marks as
        # teencode, where the persona keeps writing that way.
        mode = "chat_teencode" if call.input_mode == "chat_teencode" else "clean"
        call = dataclasses.replace(call, input_mode=mode)

        prior_customer = self._customer_ref
        from ecommerce_callcenter_agent.guardrails.pii import PIIVault
        self._trace_vault = PIIVault()
        self._trace_vault.token(plan.customer_phone, "PHONE")
        prior = self._recalled_before(plan, call, services)
        history: list[dict] = []
        text = await sim.opening()
        index = 1
        while text is not None:
            self._notify_turn(plan, call, index, "running", writer, report)
            failures_before = report.turns_failed
            row = await self._run_turn(
                plan, call, index, text, runtime, services, report,
                prior_customer=prior_customer, prior_facts=prior, history=history)
            if index == 1 and services is not None and call.call != "call_1" and self._customer_ref:
                row.call_brief_latency_ms = self._brief_latency(runtime.turn_timeline(call.session_id))
            writer.write(row)
            self._notify_turn(plan, call, index, "written", writer, report)
            text = await sim.respond(row.to_json(), failed=report.turns_failed > failures_before)
            index += 1
        self.call_logs.append(sim.log())
        self.debug_logs.append(sim.debug())
        await self._close(call, runtime)
