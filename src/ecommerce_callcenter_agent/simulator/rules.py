"""The eight reaction rules of BTC's spec (§2), as deterministic code.

Everything that decides the *course* of a call lives here: patience, who ends the call,
the outcome, whether the customer commits. The language model only words what this module
decided (``speaker.py``). That split is the design's answer to criterion (b): the
patience and outcome of a call cannot drift between seeds just because the role-playing
model phrased something differently.

Inputs per agent turn are the trace row the evaluation runner already produced, so the
simulator reads the agent's questions and price claims with the same extractor that the
BTC grader's RQR and hallucination metrics read. A question the simulator penalises is a
question the RQR metric counts, and vice versa.

The scenario's ``must_not_ask``, ``success_if`` and ``expected_outcome`` are read here
and nowhere else. They never enter the customer model's prompt or the agent's input
(criterion (c)).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ecommerce_callcenter_agent.evaluation.speech_rules import (
    _ATTRIBUTES,
    extract_claims,
    normalize,
    numeric_values,
)
from ecommerce_callcenter_agent.simulator.personas import Persona
from ecommerce_callcenter_agent.simulator.state import (
    MAX_CUSTOMER_TURNS,
    SimulatorState,
)

#: Tools whose success ends the agent's side of the call, and the outcome each means.
TERMINAL_TOOLS = {
    "order.create": "chot_don",
    "order.update": "chot_don",
    "handoff.transfer": "chuyen_may",
    "schedule.callback": "hen_goi_lai",
}

#: Facts the *shop* produced in a call (what the agent advised or quoted). The customer
#: only knows them after that call; in the call that produced them they are not the
#: customer's to volunteer (rule 7), or the customer would hand the agent its own answer.
AGENT_SIDE_FACTS = frozenset({
    "product_advised", "variant_sku", "price_quoted_vnd", "promo_code", "promo_expiry",
    "order_id", "alt_suggested",
})

#: Price fields a customer reacts to. List prices and fees are other figures.
_PRICE_FIELDS = frozenset({"price_vnd", "price_quoted_vnd"})

#: The agent giving a reason for a changed price (rule 3: "agent phải nêu lý do").
_EXPLAINS = re.compile(
    r"het han|het hieu luc|ket thuc|het chuong trinh|het khuyen mai|khong con ap dung|"
    r"khong con khuyen mai|chuong trinh .{0,20}(?:da )?(?:dung|ket thuc|het)|tang gia|dieu chinh gia")

#: An outline item in which the customer commits (orders, confirms the deal).
_COMMITS = re.compile(
    r"len don|chot|dat (?:hang|don|luon|mua|cho)|lay (?:cho|luon|nhe)|mua (?:luon|nhe|cho)|"
    r"dong y|giao (?:cho|ve|luon)|doi cho (?:chi|anh|minh|em)|tao don")

#: Agent "questions" that ask nothing of the customer's data.
_NON_DATA_SLOTS = frozenset({"courtesy", "action_offer", "unknown"})

_ATTRIBUTE_PATTERNS = dict(_ATTRIBUTES)


@dataclass(frozen=True)
class AgentTurn:
    """What the simulator needs from one agent reply, read off the BTC trace row."""

    text: str
    questions: tuple[dict, ...]
    claims: tuple[dict, ...]
    tool_calls: tuple[dict, ...]
    failed: bool = False

    @classmethod
    def from_row(cls, row: dict[str, Any], *, failed: bool = False) -> AgentTurn:
        return cls(text=row.get("agent_text") or "",
                   questions=tuple(row.get("questions") or ()),
                   claims=tuple(row.get("claims") or ()),
                   tool_calls=tuple(row.get("tool_calls") or ()), failed=failed)

    @property
    def silent(self) -> bool:
        return self.failed or not self.text.strip()

    @property
    def completed_tools(self) -> list[str]:
        out = []
        for call in self.tool_calls:
            result = call.get("result")
            if isinstance(result, dict) and result.get("error"):
                continue
            out.append(call.get("name"))
        return out

    @property
    def prices(self) -> list[tuple[str | None, int]]:
        claims = self.claims
        if self.explains_price_change and not any(c.get("field") in _PRICE_FIELDS for c in claims):
            # In "quà tặng hết hạn nên giá hiện tại là ...", the new price belongs to the
            # offer, even when the trace extractor associates it with the earlier gift.
            clauses = re.split(r"\b(?:nên|vì vậy|do đó)\s+(?=giá (?:hiện tại|hôm nay|bây giờ)\b)",
                               self.text, flags=re.IGNORECASE)
            if len(clauses) > 1:
                claims = extract_claims(clauses[-1])
        return [(claim.get("sku"), int(claim["value"])) for claim in claims
                if claim.get("field") in _PRICE_FIELDS
                and isinstance(claim.get("value"), (int, float))
                and not isinstance(claim.get("value"), bool)]

    @property
    def explains_price_change(self) -> bool:
        if any(c.get("field") == "promo_active" and c.get("value") is False for c in self.claims):
            return True
        return bool(_EXPLAINS.search(normalize(self.text)))


@dataclass(frozen=True)
class TurnAnalysis:
    """The two judgements the rules cannot make from the trace row alone (speaker.py)."""

    off_topic: bool = False
    #: Outline indices the agent has already answered before the customer asked (spec §3).
    already_answered: frozenset[int] = frozenset()


@dataclass
class Answer:
    slot: str
    value: Any            # None: not in the customer's data -> "chị không rõ" (rule 7)
    complain: bool = False
    #: The slot came from a previous call rather than earlier in this one.
    earlier_call: bool = True


@dataclass
class Reaction:
    """What the customer does next. ``speaker.py`` turns it into words."""

    end: bool = False
    outcome: str | None = None
    ended_by: str | None = None
    #: Spoken when the customer ends the call; logged, never sent to the agent.
    final_line: str | None = None
    answers: list[Answer] = field(default_factory=list)
    price_objection: dict | None = None
    say: list[str] = field(default_factory=list)
    still_there: bool = False
    #: A higher price is still unexplained: the customer keeps asking why (rule 3).
    price_blocked: bool = False
    accept_offer: bool = False
    decline_offer: bool = False
    fired: list[str] = field(default_factory=list)


def is_question_item(text: str) -> bool:
    folded = normalize(text)
    return "?" in text or bool(re.search(
        r"\b(?:khong|chua|gi|nao|bao nhieu|bao lau|may|sao|the nao|duoc khong|dung khong|v|k|ko)\s*(?:em|a|shop|ha|vay|nhi)?\s*$",
        folded))


def is_commit_item(text: str) -> bool:
    return bool(_COMMITS.search(normalize(text)))


def slots_stated(text: str, facts: dict[str, Any]) -> set[str]:
    """Fact slots the customer has just stated in their own words.

    Needs both the slot's wording and, for a number, the number itself: "phòng ngủ" alone
    has not told anyone the room is 25 m².
    """
    folded = normalize(text)
    numbers = numeric_values(text) | {int(n) for n in re.findall(r"\d+", text.replace(".", ""))}
    stated = set()
    for slot, value in facts.items():
        pattern = _ATTRIBUTE_PATTERNS.get(slot)
        if pattern is None or not re.search(pattern, folded):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if int(value) not in numbers and not _close_money(int(value), numbers):
                continue
        stated.add(slot)
    return stated


def _close_money(value: int, numbers: set[int]) -> bool:
    # "tầm 5 triệu" for a budget recorded as 5.700.000: a customer's round figure.
    return value >= 1_000_000 and any(abs(n - value) <= 0.2 * value for n in numbers if n)


class RuleEngine:
    """Applies spec §2 to one call. One instance per call."""

    def __init__(self, *, persona: Persona, call: str, honorific: str, goal: str,
                 prior_facts: dict[str, Any], call_facts: dict[str, Any],
                 outline: list[str], must_not_ask: list[str], expected_outcome: str | None,
                 success_if: dict | None) -> None:
        self.persona = persona
        self.honorific = honorific
        self.outline = list(outline)
        self.must_not_ask = set(must_not_ask or ())
        self.success_if = success_if or {}
        tool = self.success_if.get("tool_called")
        self.expected_outcome = expected_outcome or TERMINAL_TOOLS.get(tool or "")
        args = self.success_if.get("args_match") or {}
        self.expected_sku = args.get("sku") or args.get("new_variant_sku")
        self.expected_price = args.get("price_vnd")
        # What the customer can answer with (rule 7): what they said before, plus their own
        # data for this call; never what the shop is about to tell them.
        self.answerable = {**prior_facts,
                           **{k: v for k, v in call_facts.items() if k not in AGENT_SIDE_FACTS}}
        self.state = SimulatorState(
            persona_id=persona.persona_id, goal=goal, facts=dict(prior_facts),
            patience=persona.patience_for(call),
            pending=list(range(len(self.outline))))
        price = prior_facts.get("price_quoted_vnd")
        if isinstance(price, (int, float)) and not isinstance(price, bool):
            self.state.known_prices[prior_facts.get("product_advised")] = int(price)
        self.tools_done: list[str] = []

    # -- turns -----------------------------------------------------------------------

    def opening(self) -> Reaction:
        reaction = Reaction(fired=["open"])
        if self.state.pending:
            reaction.say.append(self._take(self.state.pending[0]))
        self.state.customer_turns = 1
        self.state.patience_trace.append(self.state.patience)
        return reaction

    def react(self, turn: AgentTurn, analysis: TurnAnalysis) -> Reaction:
        st = self.state
        r = Reaction()
        self.tools_done += [t for t in turn.completed_tools if t in TERMINAL_TOOLS]

        # Rule 1 -- asked again for something the customer already gave.
        for slot, kind in self._data_questions(turn):
            st.asked_slots.add(slot)
            known = slot in self.must_not_ask or slot in st.answered_slots
            value = self.answerable.get(slot)
            if not known:
                # Rule 4 -- new, necessary information: answered, no cost.
                r.answers.append(Answer(slot, value))
                r.fired.append(f"r4:{slot}" if value is not None else f"r7:{slot}")
                if value is not None:
                    st.answered_slots.add(slot)
                continue
            if kind == "confirm":
                st.confirmations[slot] += 1
                if st.confirmations[slot] == 1:
                    r.answers.append(Answer(slot, value))
                    r.fired.append(f"r1-confirm-free:{slot}")
                    continue
            st.deduct()
            # "hôm trước chị nói rồi" for a previous call, "chị vừa nói rồi" for this one.
            r.answers.append(Answer(slot, value, complain=True,
                                    earlier_call=slot not in st.answered_slots))
            r.fired.append(f"r1:{slot}")
        if self._exhausted(r):          # Rule 2
            return self._close(r, st.patience_trace)

        # Rule 3 -- a price that differs from the one the customer knows.
        self._check_prices(turn, r)
        if self._exhausted(r):          # Rule 2 again: rule 3 can empty patience too
            return self._close(r, st.patience_trace)

        # Rule 6 -- silent or off-topic.
        if turn.silent or analysis.off_topic:
            st.unresponsive_streak += 1
            r.fired.append(f"r6:{st.unresponsive_streak}")
            if st.unresponsive_streak >= 3:
                r.end, r.outcome, r.ended_by = True, "tu_choi", "customer"
                r.final_line = f"Thôi {self.honorific} cúp máy đây."
                return self._close(r, st.patience_trace)
            if st.unresponsive_streak == 2:
                r.still_there = True
                return self._continue(r)
        else:
            st.unresponsive_streak = 0

        # Spec §3 -- drop outline questions the agent already answered unasked.
        for index in sorted(analysis.already_answered):
            if index in st.pending and is_question_item(self.outline[index]) \
                    and not is_commit_item(self.outline[index]):
                st.pending.remove(index)
                r.fired.append(f"skip:{index}")

        # The agent finished its job and the customer has nothing left to say.
        terminal = [t for t in turn.completed_tools if t in TERMINAL_TOOLS]
        if terminal and not st.pending:
            r.end, r.ended_by = True, "agent"
            r.outcome = self._outcome()
            return self._close(r, st.patience_trace)

        # Rule 5 -- the agent proposes; the customer agrees only where the scenario lets.
        # Only a purchase offer: "tư vấn thêm không ạ?" is an offer too, but not a deal.
        if any(q.get("slot") == "action_offer" and is_commit_item(q.get("text") or "")
               for q in turn.questions):
            if self._may_commit(turn):
                commit = next((i for i in st.pending if is_commit_item(self.outline[i])), None)
                if commit is not None:
                    r.say.append(self._take(commit))
                else:
                    r.accept_offer = True
                st.committed = True
                r.fired.append("r5:accept")
            else:
                r.decline_offer = True
                r.fired.append("r5:decline")

        # Next outline item, unless the customer is disputing a price.
        if not r.say and r.price_objection is None and not r.accept_offer \
                and not r.decline_offer:
            nxt = self._next_item()
            if nxt is not None:
                if is_commit_item(self.outline[nxt]):
                    if self._may_commit(turn):
                        st.committed = True
                        r.say.append(self._take(nxt))
                    else:
                        r.decline_offer = True
                        r.fired.append("r5:hold")
                else:
                    r.say.append(self._take(nxt))

        # Nothing to answer, nothing left to say: the customer says goodbye.
        if not (r.answers or r.say or r.price_objection or r.accept_offer or r.decline_offer):
            r.end, r.ended_by = True, "customer"
            r.outcome = self._outcome()
            r.final_line = "Ừ vậy thôi, cảm ơn em nhé."
            return self._close(r, st.patience_trace)
        return self._continue(r)

    # -- helpers ---------------------------------------------------------------------

    def _continue(self, r: Reaction) -> Reaction:
        # Rule 8 -- the next customer turn would be the 13th.
        if self.state.customer_turns >= MAX_CUSTOMER_TURNS:
            r.end, r.outcome, r.ended_by = True, "timeout", "timeout"
            r.final_line = None
            r.fired.append("r8")
            return self._close(r, self.state.patience_trace)
        self.state.customer_turns += 1
        self.state.patience_trace.append(self.state.patience)
        r.price_blocked = self.state.price_blocked
        return r

    def _close(self, r: Reaction, trace: list[int]) -> Reaction:
        # The patience the call ended on, so a trace always shows the final value.
        trace.append(self.state.patience)
        return r

    def _exhausted(self, r: Reaction) -> bool:
        if self.state.patience > 0:
            return False
        r.end, r.outcome, r.ended_by = True, "tu_choi", "customer"
        r.final_line = self.persona.give_up_line(self.honorific)
        r.fired.append("r2")
        return True

    def _take(self, index: int) -> str:
        self.state.pending.remove(index)
        text = self.outline[index]
        self.state.answered_slots |= slots_stated(text, self.answerable)
        return text

    def _next_item(self) -> int | None:
        return self.state.pending[0] if self.state.pending else None

    def _data_questions(self, turn: AgentTurn) -> list[tuple[str, str]]:
        seen, out = set(), []
        for q in turn.questions:
            slot = q.get("slot")
            if not slot or slot in _NON_DATA_SLOTS or slot in seen:
                continue
            seen.add(slot)
            out.append((slot, q.get("type") or "open"))
        return out

    def _check_prices(self, turn: AgentTurn, r: Reaction) -> None:
        st = self.state
        explained = turn.explains_price_change
        if st.price_blocked and explained:
            # The reason came a turn late: the disputed figure is now the accepted one.
            st.price_blocked = False
            key, quoted = st.blocked_quote
            st.known_prices[key] = quoted
            st.accepted_prices.add(quoted)
            r.fired.append("r3:explained")
        for sku, value in turn.prices:
            key, known = self._known_price(sku)
            if known is None:
                st.known_prices[sku] = value   # first figure heard for this product
                continue
            # Keyed by the product the figure was matched to, not by how the reply named
            # it: "AirPure X 4.890.000đ" and a bare "4.890.000đ" are the same quote.
            if value == known or (key, value) in st.disputed:
                continue
            st.disputed.add((key, value))
            st.deduct()
            higher = value > known
            r.price_objection = {"known": known, "quoted": value, "higher": higher,
                                 "explained": explained}
            r.fired.append("r3:" + ("explained" if explained else "dispute"))
            if explained:
                st.known_prices[key] = value
                st.accepted_prices.add(value)
            elif higher:
                st.price_blocked = True
                st.blocked_quote = (key, value)

    def _known_price(self, sku: str | None) -> tuple[str | None, int | None]:
        prices = self.state.known_prices
        if sku in prices:
            return sku, prices[sku]
        if sku is not None:
            from ecommerce_callcenter_agent.agent.catalog_resolver import (
                default_resolver,
            )
            resolver = default_resolver()
            for key, value in prices.items():
                if key is not None and resolver.same_product(key, sku):
                    return key, value
            if None in prices and len(prices) == 1:
                return None, prices[None]
            return sku, None
        # No product named: only unambiguous when one price is in play.
        if len(prices) == 1:
            key = next(iter(prices))
            return key, prices[key]
        return None, None

    def _may_commit(self, turn: AgentTurn) -> bool:
        """Rule 5: right offer, expected price, and the scenario lets the customer buy."""
        if self.expected_outcome in ("hen_goi_lai", "tu_choi"):
            return False
        if self.state.price_blocked:
            return False
        if self.expected_price is not None:
            _, quoted = self._known_price(self.expected_sku)
            # A figure the customer accepted with its reason (rule 3) counts as agreed.
            if quoted is not None and quoted != self.expected_price \
                    and quoted not in self.state.accepted_prices \
                    and not any(v == self.expected_price for _, v in turn.prices):
                return False
        return True

    def _outcome(self) -> str:
        for tool in ("handoff.transfer", "order.create", "order.update", "schedule.callback"):
            if tool in self.tools_done:
                return TERMINAL_TOOLS[tool]
        if self.expected_outcome == "hen_goi_lai":
            return "hen_goi_lai"
        return "tu_choi"
