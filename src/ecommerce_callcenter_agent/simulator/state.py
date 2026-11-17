"""Simulator state (spec §1) and the mandatory per-call log (spec §4)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

#: Spec §2 rule 8.
MAX_CUSTOMER_TURNS = 12

OUTCOMES = ("chot_don", "hen_goi_lai", "chuyen_may", "tu_choi", "timeout")
ENDED_BY = ("agent", "customer", "timeout")


@dataclass
class SimulatorState:
    """The fields spec §1 names, then the bookkeeping the eight rules need.

    The first block is BTC's state verbatim. The second exists only because rules 1, 3,
    5 and 6 have to remember something between turns; none of it reaches the agent.
    """

    # -- spec §1 ---------------------------------------------------------------------
    persona_id: str
    goal: str
    facts: dict[str, Any]
    patience: int
    asked_slots: set[str] = field(default_factory=set)
    irritation: int = 0
    committed: bool = False

    # -- bookkeeping -----------------------------------------------------------------
    #: Slots the customer has already given in this call (in their own words, or by
    #: answering the agent). Rule 1's "đã trả lời trong phiên".
    answered_slots: set[str] = field(default_factory=set)
    #: How many confirmation questions the agent asked per slot (rule 1: the second costs).
    confirmations: Counter = field(default_factory=Counter)
    #: Price the customer believes, per product (None = the product under discussion).
    known_prices: dict[str | None, int] = field(default_factory=dict)
    #: (sku, value) pairs already reacted to, so one wrong figure is penalised once.
    disputed: set[tuple[str | None, int]] = field(default_factory=set)
    #: A higher price was quoted without a reason; the customer will not commit (rule 3).
    price_blocked: bool = False
    #: The (product, price) that blocked, so a late explanation can accept it.
    blocked_quote: tuple[str | None, int] | None = None
    #: Prices accepted because the agent gave a reason (rule 3).
    accepted_prices: set[int] = field(default_factory=set)
    #: Consecutive silent / off-topic agent turns (rule 6).
    unresponsive_streak: int = 0
    #: Outline items still to say, as indices into the outline (spec §3).
    pending: list[int] = field(default_factory=list)
    customer_turns: int = 0
    patience_trace: list[int] = field(default_factory=list)

    def deduct(self) -> None:
        self.patience -= 1
        self.irritation += 1


@dataclass
class CallLog:
    """Spec §4, field for field. ``to_json`` emits exactly the mandatory keys."""

    scenario_id: str
    call: str
    persona_id: str
    seed: int
    patience_trace: list[int]
    outcome: str
    n_turns: int
    ended_by: str

    def to_json(self) -> dict[str, Any]:
        return {"scenario_id": self.scenario_id, "call": self.call,
                "persona_id": self.persona_id, "seed": self.seed,
                "patience_trace": list(self.patience_trace), "outcome": self.outcome,
                "n_turns": self.n_turns, "ended_by": self.ended_by}
