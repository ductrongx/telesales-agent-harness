"""Reading BTC scenarios: call order, call dates, identifiers and turns.

Small and dull on purpose. The two things it gets right are the two things that silently
distort every downstream metric when got wrong:

* **Call dates accumulate.** ``date(call_n)`` is its own ``call_date`` if present, otherwise
  the previous call's date plus ``days_later``, with ``call_1`` defaulting to the dataset's
  reference date. Treating ``days_later`` as an offset from ``call_1`` gives the same answer
  for a two-call scenario and the wrong one for three, which is exactly the kind of bug that
  passes the samples and fails the hidden set.
* **The ASR variant wins when present.** The format says the system must take
  ``customer_turns_asr`` if a call has one. Reading the clean turns instead quietly tests a
  transcription the system will never receive.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

from ecommerce_callcenter_agent.memory.clock import REFERENCE_DATE

#: Channel identity prefixes to identifier kinds. Hotline identifies by phone; the chat
#: channels carry their own account id, and which one it is matters because resolution joins
#: them to a customer record by different columns.
_IDENTITY_KINDS: dict[str, str] = {
    "chat_fanpage": "fb_id",
    "zalo_oa": "zalo_id",
    "hotline": "phone",
    "web_chat": "fb_id",
}


#: The only values ``customer_input_mode`` accepts. Taken from the trace schema rather than
#: from the scenario field's spelling: a scenario may say ``input_mode: "asr"`` while the trace
#: wants ``asr_transcript``, and a value outside the enum fails validation on every row.
INPUT_MODES: frozenset[str] = frozenset({"clean", "asr_transcript", "chat_teencode"})

#: Spellings seen in scenarios, mapped to what the trace accepts.
_MODE_ALIASES: dict[str, str] = {
    "asr": "asr_transcript",
    "text": "clean",
    "teencode": "chat_teencode",
    "chat": "chat_teencode",
}


@dataclass(frozen=True)
class CallPlan:
    """One call of a scenario, with everything needed to drive it."""

    scenario_id: str
    call: str
    channel: str
    call_date: date
    turns: tuple[str, ...]
    input_mode: str
    identifiers: dict[str, str]
    spec: dict[str, Any]

    @property
    def session_id(self) -> str:
        """One session per call.

        A scenario's calls are separate interactions days apart, so they must not share a
        session: sharing one would carry working state across the gap and make continuity
        look like memory when it was just a conversation that never ended.
        """
        return f"{self.scenario_id}:{self.call}"


@dataclass(frozen=True)
class ScenarioPlan:
    scenario_id: str
    customer_phone: str
    customer_name: str | None
    honorific: str | None
    hard_case: str | None
    calls: tuple[CallPlan, ...]
    raw: dict[str, Any]


def load_scenarios(directory: str | Path) -> tuple[ScenarioPlan, ...]:
    """Every scenario in a directory, in file order, skipping ``_``-prefixed helpers.

    The same skip rule as the reference script, so the two never disagree about which files
    are scenarios.
    """
    plans = []
    for path in sorted(Path(directory).glob("*.json")):
        if path.name.startswith("_"):
            continue
        plans.append(plan_for(json.loads(path.read_text(encoding="utf-8"))))
    return tuple(plans)


def plan_for(scenario: dict[str, Any]) -> ScenarioPlan:
    calls: list[CallPlan] = []
    previous: date | None = None
    for name in sorted(scenario["calls"]):
        spec = scenario["calls"][name]
        call_date = _date_for(spec, previous)
        previous = call_date
        turns, input_mode = _turns_for(spec)
        calls.append(CallPlan(
            scenario_id=scenario["scenario_id"], call=name,
            channel=spec.get("channel") or "hotline", call_date=call_date,
            turns=turns, input_mode=input_mode,
            identifiers=_identifiers_for(scenario, spec), spec=spec))
    return ScenarioPlan(
        scenario_id=scenario["scenario_id"],
        customer_phone=scenario["customer_phone"],
        customer_name=scenario.get("customer_name"),
        honorific=scenario.get("honorific"),
        hard_case=scenario.get("hard_case"),
        calls=tuple(calls), raw=scenario)


def _date_for(spec: dict[str, Any], previous: date | None) -> date:
    if spec.get("call_date"):
        return date.fromisoformat(spec["call_date"])
    if previous is None:
        return REFERENCE_DATE
    return previous + timedelta(days=int(spec.get("days_later") or 0))


def _turns_for(spec: dict[str, Any]) -> tuple[tuple[str, ...], str]:
    # Presence is the contract: an explicitly supplied ASR transcript is the customer
    # input even if the clean turns are also present.
    if "customer_turns_asr" in spec:
        turns = spec["customer_turns_asr"]
        if (not isinstance(turns, list) or not turns
                or any(not isinstance(turn, str) or not turn.strip() for turn in turns)):
            raise ValueError("customer_turns_asr must contain nonblank transcript turns")
        return tuple(turns), _mode(spec.get("input_mode"), "asr_transcript")
    return tuple(spec.get("customer_turns") or ()), _mode(spec.get("input_mode"), "clean")


def _mode(declared: str | None, fallback: str) -> str:
    """Normalise the declared mode into one the trace schema accepts.

    A declared value that is neither in the enum nor a known alias is replaced by the derived
    one rather than passed through. Emitting the scenario's own spelling would be more
    faithful to the file and would invalidate every row of the trace, which helps nobody.
    """
    if declared in INPUT_MODES:
        return declared
    if declared and declared.strip().casefold() in _MODE_ALIASES:
        return _MODE_ALIASES[declared.strip().casefold()]
    return fallback


def _identifiers_for(scenario: dict[str, Any], spec: dict[str, Any]) -> dict[str, str]:
    """What the host knows about the caller before the conversation starts.

    A hotline call arrives with the number. A chat that names its channel account
    (``channel_identity``) arrives with that account only; the phone is something the customer
    may volunteer mid-conversation, and resolving the account is the cross-channel
    identification the scenario tests.

    A chat that names no account is a messaging account the scenario does not model (a real
    Zalo OA / Fanpage message always comes from one). The only identifier the scenario gives
    for that customer is ``customer_phone``, so the host receives it as the phone linked to
    that account. Without it such a chat could never place the order its ``success_if``
    asks for, whatever the agent did.
    """
    channel = spec.get("channel") or "hotline"
    kind = _IDENTITY_KINDS.get(channel, "phone")
    if kind == "phone":
        return {"phone": scenario["customer_phone"]}
    identity = spec.get("channel_identity")
    if identity:
        return {kind: identity}
    return {"phone": scenario["customer_phone"]} if scenario.get("customer_phone") else {}


def seed_history(plan: ScenarioPlan) -> Iterator[tuple[str, dict[str, Any]]]:
    """Prior sessions a call declares, which must exist before that call runs.

    Yielded rather than applied: loading them is the CRM's or the store's business, and this
    module's job is to say what the scenario asked for.
    """
    for call in plan.calls:
        for entry in call.spec.get("seed_history") or []:
            yield call.call, entry
