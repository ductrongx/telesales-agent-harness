"""The eight rules of BTC's simulator spec, one test each, without a model."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ecommerce_callcenter_agent.evaluation.scenarios import plan_for
from ecommerce_callcenter_agent.evaluation.speech_rules import (
    extract_claims,
    extract_questions,
)
from ecommerce_callcenter_agent.simulator.personas import load_personas, resolve_persona
from ecommerce_callcenter_agent.simulator.rules import (
    AgentTurn,
    RuleEngine,
    TurnAnalysis,
)
from ecommerce_callcenter_agent.simulator.runner import CallSimulation, prior_facts
from ecommerce_callcenter_agent.simulator.speaker import directives

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_01 = json.loads((ROOT / "dataset/btc/test_set/public_sample/SAMPLE-01.json").read_text("utf-8"))
PERSONAS = load_personas()


def engine(call="call_2", persona="khach_do_du_hoi_nguoi_nha", **over):
    plan = plan_for(SAMPLE_01)
    spec = next(c for c in plan.calls if c.call == call)
    kwargs = dict(
        persona=PERSONAS[persona], call=call, honorific="chị", goal="mua máy lọc",
        prior_facts=prior_facts(plan, spec), call_facts=spec.spec.get("facts_established") or {},
        outline=list(spec.spec["customer_turns"]), must_not_ask=spec.spec.get("must_not_ask") or [],
        expected_outcome=spec.spec.get("expected_outcome"), success_if=spec.spec.get("success_if"))
    kwargs.update(over)
    e = RuleEngine(**kwargs)
    e.opening()
    return e


def agent(text, tools=()):
    return AgentTurn(text=text, questions=tuple(extract_questions(text)),
                     claims=tuple(extract_claims(text)), tool_calls=tuple(tools))


def test_rule1_open_repeat_costs_patience_and_complains():
    e = engine()
    p0 = e.state.patience
    r = e.react(agent("Dạ phòng của chị rộng bao nhiêu mét vuông ạ?"), TurnAnalysis())
    assert e.state.patience == p0 - 1 and e.state.irritation == 1
    assert r.answers[0].slot == "room_area_m2" and r.answers[0].complain
    assert r.answers[0].value == 25          # still answers (rule 1)


def test_rule1_first_confirmation_is_free_second_costs():
    e = engine()
    p0 = e.state.patience
    q = "Ngân sách của chị vẫn khoảng 5 triệu đúng không ạ?"
    e.react(agent(q), TurnAnalysis())
    assert e.state.patience == p0
    e.react(agent(q), TurnAnalysis())
    assert e.state.patience == p0 - 1


def test_rule2_patience_zero_ends_call_tu_choi():
    e = engine(call="call_2", persona="khach_goi_lan_3_het_kien_nhan")  # P0 = 2 at call_2
    e.react(agent("Phòng chị rộng bao nhiêu mét vuông ạ?"), TurnAnalysis())
    r = e.react(agent("Ngân sách chị khoảng bao nhiêu ạ?"), TurnAnalysis())
    assert r.end and r.outcome == "tu_choi" and r.ended_by == "customer"
    assert r.final_line == "Thôi khỏi."
    assert e.state.patience_trace[-1] == 0


def test_rule3_higher_unexplained_price_is_disputed_and_blocks_commit():
    e = engine()
    p0 = e.state.patience
    r = e.react(agent("Dạ máy lọc AirPure Y hiện giá 5.490.000đ ạ."), TurnAnalysis())
    assert e.state.patience == p0 - 1
    assert r.price_objection["higher"] and not r.price_objection["explained"]
    assert e.state.price_blocked
    r = e.react(agent("Dạ em lên đơn cho chị luôn nhé?"), TurnAnalysis())
    assert not e.state.committed and r.decline_offer


def test_rule3_explained_price_is_accepted():
    e = engine()
    r = e.react(agent("Dạ chương trình tặng lõi lọc đã hết hạn nên giá hiện tại là 5.490.000đ ạ."),
                TurnAnalysis())
    assert r.price_objection["explained"] and not e.state.price_blocked


def test_rule4_new_information_costs_nothing():
    e = engine()
    p0 = e.state.patience
    r = e.react(agent("Chị thanh toán COD hay chuyển khoản ạ?"), TurnAnalysis())
    assert e.state.patience == p0 and r.answers[0].slot == "payment"


def test_rule5_hen_goi_lai_never_commits():
    e = engine(call="call_1")
    r = e.react(agent("Dạ em lên đơn cho chị luôn nhé?"), TurnAnalysis())
    assert r.decline_offer and not e.state.committed


def test_rule5_ignores_offers_that_are_not_a_purchase():
    e = engine(call="call_1")
    r = e.react(agent("Chị muốn em tư vấn thêm về máy này không ạ?"), TurnAnalysis())
    assert not r.decline_offer and r.say == [e.outline[1]]


def test_rule5_right_offer_commits_when_scenario_buys():
    e = engine()
    r = e.react(agent("Dạ giá vẫn 5.200.000đ như hôm trước, em lên đơn cho chị luôn nhé?"), TurnAnalysis())
    assert e.state.committed and r.fired.count("r5:accept") == 1


def test_rule6_two_silent_turns_ask_three_hang_up():
    e = engine()
    assert not e.react(agent(""), TurnAnalysis()).still_there
    assert e.react(agent("Hôm nay trời đẹp quá."), TurnAnalysis(off_topic=True)).still_there
    r = e.react(agent(""), TurnAnalysis())
    assert r.end and r.ended_by == "customer"


def test_rule7_unknown_slot_is_not_invented():
    e = engine()
    r = e.react(agent("Chị muốn lấy màu gì ạ?"), TurnAnalysis())
    assert [(a.slot, a.value) for a in r.answers] == [("color", None)]
    assert any("không rõ" in line for line in directives(r, honorific="chị", product_names={}))


def test_rule8_thirteenth_customer_turn_is_timeout():
    e = engine(outline=["Alo em ơi?"] * 20, persona="khach_hoi_nhieu_khong_mua")
    r = None
    for _ in range(30):
        r = e.react(agent("Dạ em nghe ạ."), TurnAnalysis())
        if r.end:
            break
    assert r.end and r.outcome == "timeout" and r.ended_by == "timeout"
    assert e.state.customer_turns == 12


def test_agent_tool_with_outline_done_ends_by_agent():
    e = engine()
    while e.state.pending:
        e.state.pending.pop()
    order = {"name": "order.create", "args": {"sku": "SKU-AP-Y", "price_vnd": 5200000},
             "result": {"order_id": "OD1"}}
    r = e.react(agent("Dạ em đã lên đơn cho chị.", tools=[order]), TurnAnalysis())
    assert r.end and r.ended_by == "agent" and r.outcome == "chot_don"


def test_skip_outline_question_already_answered():
    e = engine(outline=["Alo em.", "Máy này bảo hành bao lâu em?", "Ừ em lên đơn nhé."])
    r = e.react(agent("Dạ máy bảo hành 24 tháng ạ."), TurnAnalysis(already_answered=frozenset({1})))
    assert r.say == ["Ừ em lên đơn nhé."]


class FakeSpeaker:
    def __init__(self):
        self.prompts = []

    async def say(self, *, system_prompt, **_):
        self.prompts.append(system_prompt)
        return "câu của khách"

    async def analyze(self, **_):
        return TurnAnalysis()


def test_ground_truth_never_reaches_the_customer_prompt():
    """Criterion (c): grading fields stay inside the rule engine."""
    plan = plan_for(SAMPLE_01)
    call = plan.calls[1]
    speaker = FakeSpeaker()
    sim = CallSimulation(plan, call, resolve_persona(plan.raw["persona"], PERSONAS), speaker,
                         seed=1, names={})
    asyncio.run(sim.opening())
    prompt = speaker.prompts[0]
    for leaked in ("must_not_ask", "success_if", "expected_outcome", "order.create", "args_match"):
        assert leaked not in prompt


def test_call_log_has_exactly_the_mandatory_fields():
    plan = plan_for(SAMPLE_01)
    sim = CallSimulation(plan, plan.calls[0], PERSONAS["khach_do_du_hoi_nguoi_nha"], FakeSpeaker(),
                         seed=7, names={})
    asyncio.run(sim.opening())
    assert set(sim.log().to_json()) == {"scenario_id", "call", "persona_id", "seed",
                                         "patience_trace", "outcome", "n_turns", "ended_by"}


def test_unknown_persona_falls_back_and_alias_resolves():
    assert resolve_persona("khach_doi_size", PERSONAS).persona_id == "khach_da_mua_doi_size"
    assert resolve_persona("khong_co", PERSONAS).persona_id == "khach_do_du_hoi_nguoi_nha"


def test_rule3_same_quote_is_penalised_once_however_the_product_is_named():
    e = engine()
    p0 = e.state.patience
    e.react(agent("Dạ máy lọc AirPure Y hôm nay giá 5.490.000đ ạ."), TurnAnalysis())
    e.react(agent("Dạ giá hôm nay là 5.490.000đ ạ."), TurnAnalysis())
    assert e.state.patience == p0 - 1


def test_rule1_repeat_within_the_call_is_not_called_a_previous_call():
    e = engine(call="call_1")      # outline turn 2 states the budget in this call
    e.react(agent("Dạ chị cần tư vấn gì thêm ạ?"), TurnAnalysis())
    r = e.react(agent("Ngân sách của chị khoảng bao nhiêu ạ?"), TurnAnalysis())
    answer = next(a for a in r.answers if a.slot == "budget_vnd")
    assert answer.complain and not answer.earlier_call
    assert any("vừa nói" in line for line in directives(r, honorific="chị", product_names={}))
