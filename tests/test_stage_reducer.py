"""The stage reducer: one test per rule, the stability rules, the post-loop step, and the
worked example from design 18.5.8. The module is pure, so nothing here needs a model.
"""
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.stage import (
    INITIAL, StageDecision, StageSignals, next_stage_post, next_stage_pre, signals_from_state,
    stage_hint_line,
)
from tests.test_turn_contracts import conversation


def signals(**overrides) -> StageSignals:
    """Neutral signals: nothing happened this turn unless a test says so."""
    return StageSignals(**overrides)


def at(stage, *flags, resume=None) -> StageDecision:
    return StageDecision(stage=stage, flags=frozenset(flags), resume_stage=resume)


class RuleTableTests(unittest.TestCase):
    def test_R00_a_continuation_keeps_the_decision(self):
        result = next_stage_pre(at("S4", "hoi_nguoi_nha"), signals(continuation=True))
        self.assertEqual((result.stage, result.flags), ("S4", frozenset({"hoi_nguoi_nha"})))
        self.assertTrue(result.rule.startswith("R00"))

    def test_R01_handoff_required_goes_to_h1_and_remembers_where_it_was(self):
        result = next_stage_pre(at("S3"), signals(handoff_verdict="required"))
        self.assertEqual((result.stage, result.resume_stage), ("H1", "S3"))
        self.assertTrue(result.rule.startswith("R01"))

    def test_R01_does_not_overwrite_the_resume_stage_when_already_in_h1(self):
        result = next_stage_pre(at("H1", resume="S4"), signals(handoff_verdict="required"))
        self.assertEqual((result.stage, result.resume_stage), ("H1", "S4"))

    def test_R02_post_sale_goes_to_h1(self):
        result = next_stage_pre(at("S5"), signals(post_sale=True))
        self.assertEqual((result.stage, result.resume_stage), ("H1", "S5"))
        self.assertTrue(result.rule.startswith("R02"))

    def test_R03_closing_without_an_order_ends_the_call(self):
        result = next_stage_pre(at("S4"), signals(closing=True, turn_kind="acknowledgement"))
        self.assertEqual(result.stage, "S6")
        self.assertTrue(result.rule.startswith("R03"))

    def test_R03_does_not_fire_when_the_customer_is_ordering(self):
        result = next_stage_pre(at("S3"), signals(closing=True, order_intent=True))
        self.assertEqual(result.stage, "S5")

    def test_R04_order_intent_goes_to_s5_and_clears_the_hesitation_flags(self):
        prev = at("S4", "hoi_nguoi_nha", "can_nhac", "phan_doi_gia", "doi_thu", "khach_quay_lai")
        result = next_stage_pre(prev, signals(order_intent=True))
        self.assertEqual(result.stage, "S5")
        self.assertEqual(result.flags, frozenset({"khach_quay_lai"}))
        self.assertTrue(result.rule.startswith("R04"))

    def test_R05_a_yes_to_the_confirmation_question_stays_in_s5_ready(self):
        result = next_stage_pre(at("S5"), signals(affirms_after_confirm_prompt=True,
                                                  turn_kind="acknowledgement"))
        self.assertEqual((result.stage, result.reason), ("S5", "ready_to_create"))
        self.assertTrue(result.rule.startswith("R05"))

    def test_R06_a_deferral_goes_to_s4_with_its_flag(self):
        result = next_stage_pre(at("S3", "phan_doi_gia"), signals(deferral_kind="hoi_nguoi_nha"))
        self.assertEqual(result.stage, "S4")
        self.assertIn("hoi_nguoi_nha", result.flags)
        self.assertNotIn("phan_doi_gia", result.flags)
        self.assertTrue(result.rule.startswith("R06"))

    def test_R07_a_refusal_goes_to_s4_and_clears_objection_flags(self):
        result = next_stage_pre(at("S3", "phan_doi_gia"), signals(rejection=True))
        self.assertEqual((result.stage, result.reason), ("S4", "tu_choi"))
        self.assertNotIn("phan_doi_gia", result.flags)

    def test_R07_revoking_an_order_from_s5_goes_to_s4(self):
        result = next_stage_pre(at("S5"), signals(order_revoked=True))
        self.assertEqual(result.stage, "S4")
        self.assertTrue(result.rule.startswith("R07"))

    def test_R08_an_objection_keeps_s3_or_s4_and_adds_its_flag(self):
        for prev in ("S3", "S4"):
            with self.subTest(prev=prev):
                result = next_stage_pre(at(prev), signals(objection_kind="phan_doi_gia",
                                                          turn_kind="objection"))
                self.assertEqual(result.stage, prev)
                self.assertIn("phan_doi_gia", result.flags)

    def test_R08_an_objection_from_s2_lands_in_s3(self):
        result = next_stage_pre(at("S2"), signals(objection_kind="doi_thu"))
        self.assertEqual(result.stage, "S3")
        self.assertIn("doi_thu", result.flags)

    def test_R09_a_changed_need_goes_back_to_s2(self):
        result = next_stage_pre(at("S4"), signals(need_changed=True))
        self.assertEqual(result.stage, "S2")
        self.assertIn("doi_nhu_cau", result.flags)
        self.assertTrue(result.rule.startswith("R09"))

    def test_R10_enough_to_advise_moves_s2_to_s3(self):
        result = next_stage_pre(at("S2"), signals(has_min_slots=True))
        self.assertEqual(result.stage, "S3")
        self.assertTrue(result.rule.startswith("R10"))

    def test_R10_a_product_or_price_question_moves_s1_to_s3(self):
        result = next_stage_pre(INITIAL, signals(first_turn=True, product_or_price_asked=True))
        self.assertEqual(result.stage, "S3")

    def test_R11_a_returning_caller_stays_in_s1_with_a_resume_stage(self):
        result = next_stage_pre(INITIAL, signals(first_turn=True, returning_with_journey=True,
                                                 resume_hint="S4", has_min_slots=True))
        self.assertEqual((result.stage, result.resume_stage), ("S1", "S4"))
        self.assertIn("khach_quay_lai", result.flags)
        self.assertTrue(result.rule.startswith("R11"))

    def test_R11b_the_second_turn_resumes_the_stage_from_the_last_call(self):
        result = next_stage_pre(at("S1", resume="S4"), signals())
        self.assertEqual((result.stage, result.resume_stage), ("S4", None))
        self.assertEqual(result.rule, "R11b_resume")

    def test_R12_a_new_customer_starts_in_s2(self):
        result = next_stage_pre(INITIAL, signals(first_turn=True))
        self.assertEqual(result.stage, "S2")
        self.assertTrue(result.rule.startswith("R12"))

    def test_R13_otherwise_the_stage_is_kept(self):
        result = next_stage_pre(at("S3", "phan_doi_gia"), signals())
        self.assertEqual((result.stage, result.flags), ("S3", frozenset({"phan_doi_gia"})))
        self.assertTrue(result.rule.startswith("R13"))

    def test_an_impatient_customer_sets_a_flag_that_stays(self):
        first = next_stage_pre(at("S3"), signals(impatient=True))
        self.assertIn("het_kien_nhan", first.flags)
        later = next_stage_pre(first, signals())
        self.assertIn("het_kien_nhan", later.flags)


class StabilityTests(unittest.TestCase):
    def test_a_question_in_s5_does_not_leave_s5(self):
        result = next_stage_pre(at("S5"), signals(turn_kind="question",
                                                  product_or_price_asked=True))
        self.assertEqual(result.stage, "S5")

    def test_a_question_does_not_make_s2_jump_to_s3(self):
        result = next_stage_pre(at("S2"), signals(turn_kind="question", has_min_slots=True))
        self.assertEqual((result.stage, result.rule), ("S2", "STABLE_question"))

    def test_an_objection_while_ordering_does_not_pull_back_to_s3(self):
        result = next_stage_pre(at("S5"), signals(objection_kind="phan_doi_gia"))
        self.assertEqual(result.stage, "S5")

    def test_leaving_h1_returns_to_where_the_call_was(self):
        result = next_stage_pre(at("H1", resume="S4"), signals(turn_kind="statement"))
        self.assertEqual((result.stage, result.resume_stage), ("S4", None))

    def test_h1_stays_while_the_post_sale_matter_goes_on(self):
        result = next_stage_pre(at("H1", resume="S4"), signals(post_sale=True))
        self.assertEqual((result.stage, result.resume_stage), ("H1", "S4"))

    def test_an_acknowledgement_keeps_the_stage(self):
        self.assertEqual(next_stage_pre(at("S3"), signals(turn_kind="acknowledgement")).stage, "S3")

    def test_the_resume_stage_is_dropped_once_the_call_is_back_on_track(self):
        result = next_stage_pre(at("S4", resume="S3"), signals())
        self.assertIsNone(result.resume_stage)


class PostLoopTests(unittest.TestCase):
    def test_a_created_order_ends_in_s6(self):
        result = next_stage_post(at("S5"), [{"name": "order_create", "ok": True}])
        self.assertEqual((result.stage, result.reason), ("S6", "order_created"))

    def test_a_failed_create_goes_to_h1_with_an_unclear_order(self):
        result = next_stage_post(at("S5"), [{"name": "order_create", "ok": False}])
        self.assertEqual((result.stage, result.resume_stage), ("H1", "S5"))
        self.assertIn("don_chua_ro", result.flags)

    def test_a_booked_callback_in_s4_keeps_s4(self):
        result = next_stage_post(at("S4"), [{"name": "schedule_callback", "ok": True}])
        self.assertEqual((result.stage, result.reason), ("S4", "callback_scheduled"))

    def test_a_sent_handoff_goes_to_h1(self):
        result = next_stage_post(at("S3"), [{"name": "handoff_transfer", "ok": True}])
        self.assertEqual((result.stage, result.reason), ("H1", "handed_off"))

    def test_anything_else_changes_nothing(self):
        current = at("S3", "phan_doi_gia")
        self.assertEqual(next_stage_post(current, [{"name": "inventory_check", "ok": True}]),
                         current)
        self.assertEqual(next_stage_post(current, []), current)

    def test_dotted_business_names_are_understood(self):
        result = next_stage_post(at("S5"), [{"name": "order.create", "ok": True}])
        self.assertEqual(result.stage, "S6")


class WorkedExampleTests(unittest.TestCase):
    """Design 18.5.8: chị Hoa, across two calls."""

    def run_calls(self, start, steps):
        decision, trail = start, []
        for step in steps:
            decision = next_stage_pre(decision, signals(**step))
            trail.append(decision)
        return trail

    def test_first_call(self):
        trail = self.run_calls(INITIAL, [
            {"first_turn": True},                                                # 1 -> S2
            {"has_min_slots": True},                                             # 2 -> S3
            {"turn_kind": "question"},                                           # 3 stays
            {"turn_kind": "objection", "objection_kind": "phan_doi_gia"},        # 4 + flag
            {"turn_kind": "deferral", "deferral_kind": "hoi_nguoi_nha"},         # 5 -> S4
            {},                                                                  # 6 stays
            {"closing": True, "turn_kind": "acknowledgement"},                   # 7 -> S6
        ])
        self.assertEqual([d.stage for d in trail], ["S2", "S3", "S3", "S3", "S4", "S4", "S6"])
        self.assertIn("phan_doi_gia", trail[3].flags)
        self.assertIn("hoi_nguoi_nha", trail[4].flags)
        self.assertIn("hoi_nguoi_nha", trail[5].flags)

    def test_second_call(self):
        # The journey of the first call arrives as the opening decision: open flag included.
        start = StageDecision(stage="S1", flags=frozenset({"hoi_nguoi_nha"}))
        trail = self.run_calls(start, [
            {"first_turn": True, "returning_with_journey": True, "resume_hint": "S4"},
            {"order_intent": True, "turn_kind": "decision"},
            {"turn_kind": "question"},
            {"affirms_after_confirm_prompt": True, "turn_kind": "acknowledgement"},
        ])
        self.assertEqual([d.stage for d in trail], ["S1", "S5", "S5", "S5"])
        self.assertEqual(trail[0].resume_stage, "S4")
        self.assertNotIn("hoi_nguoi_nha", trail[1].flags)
        self.assertEqual(trail[3].reason, "ready_to_create")
        done = next_stage_post(trail[3], [{"name": "order_create", "ok": True}])
        self.assertEqual(done.stage, "S6")


class SignalsFromStateTests(unittest.TestCase):
    def test_asking_the_family_is_a_hoi_nguoi_nha_deferral(self):
        state = conversation(("a", "Dạ em chào chị."), ("c", "để chị hỏi ông xã đã"))
        self.assertEqual(signals_from_state(state).deferral_kind, "hoi_nguoi_nha")

    def test_thinking_it_over_is_a_plain_deferral(self):
        state = conversation(("a", "Dạ em chào chị."), ("c", "để chị suy nghĩ thêm nhé"))
        self.assertEqual(signals_from_state(state).deferral_kind, "can_nhac")

    def test_a_thank_you_is_closing_even_though_it_reads_as_an_acknowledgement(self):
        state = conversation(("a", "Dạ em ghi lại rồi ạ."), ("c", "ok cảm ơn em nhé"))
        found = signals_from_state(state)
        self.assertEqual(found.turn_kind, "acknowledgement")
        self.assertTrue(found.closing)

    def test_asking_about_an_earlier_order_is_post_sale(self):
        state = conversation(("a", "Dạ em chào chị."), ("c", "đơn hôm trước giao chưa em"))
        self.assertTrue(signals_from_state(state).post_sale)

    def test_a_product_question_about_duration_is_not_post_sale(self):
        state = conversation(("a", "Dạ em chào chị."), ("c", "máy chạy được bao lâu vậy em"))
        self.assertFalse(signals_from_state(state).post_sale)

    def test_walking_away_from_an_order_is_not_post_sale(self):
        state = conversation(("a", "Dạ em chào chị."), ("c", "thôi chị không mua đơn này nữa"))
        found = signals_from_state(state)
        self.assertFalse(found.post_sale)
        self.assertTrue(found.rejection)

    def test_price_objection_and_competitor_objection_are_told_apart(self):
        dear = signals_from_state(conversation(("a", "Dạ."), ("c", "đắt quá em ơi")))
        rival = signals_from_state(conversation(("a", "Dạ."), ("c", "bên kia rẻ hơn em ạ")))
        self.assertEqual((dear.objection_kind, rival.objection_kind), ("phan_doi_gia", "doi_thu"))

    def test_an_impatient_customer_is_noticed(self):
        state = conversation(("a", "Dạ chị cho em hỏi diện tích?"), ("c", "chị nói rồi mà"))
        self.assertTrue(signals_from_state(state).impatient)

    def test_a_category_with_a_minimum_slot_needs_that_slot(self):
        state = conversation(("a", "Dạ."), ("c", "chị muốn hỏi máy lọc không khí"))
        state["perception"] = {"entities": [{"name": "category", "value": "may-loc-khong-khi",
                                             "source_turn_id": state["turn_id"]}]}
        self.assertFalse(signals_from_state(state).has_min_slots)
        state["working_slots"] = {"session:self/room_area_m2": {"name": "room_area_m2",
                                                               "value": 25, "status": "stated"}}
        self.assertTrue(signals_from_state(state).has_min_slots)

    def test_a_returning_brief_with_a_family_blocker_resumes_in_s4(self):
        state = conversation(("c", "Alo em, chị hỏi tiếp cái máy hôm trước."))
        state["call_brief"] = {"is_returning": True, "open_blockers": ["product:SKU-AP-X: hỏi chồng"]}
        found = signals_from_state(state)
        self.assertTrue(found.returning_with_journey)
        self.assertEqual(found.resume_hint, "S4")

    def test_a_returning_brief_with_only_a_product_resumes_in_s3(self):
        state = conversation(("c", "Alo em, chị hỏi tiếp cái máy hôm trước."))
        state["call_brief"] = {"is_returning": True, "current_interest": ["SKU-AP-X"]}
        self.assertEqual(signals_from_state(state).resume_hint, "S3")
        state["messages"][0].content = "Alo em ơi"
        self.assertIsNone(signals_from_state(state).resume_hint)

    def test_a_broken_state_never_raises(self):
        for broken in ({}, {"messages": None}, {"turn_id": "t1", "messages": [object()]},
                       {"turn_id": "t1", "messages": [HumanMessage(content=[{"type": "text", "text": "x"}])],
                        "perception": "not a dict", "call_brief": 3}):
            with self.subTest(state=repr(broken)[:40]):
                self.assertIsInstance(signals_from_state(broken), StageSignals)

    def test_a_continuation_reads_neutral_signals(self):
        state = conversation(("c", "xin chào"))
        self.assertTrue(signals_from_state(state, continuation=True).continuation)


class HintLineTests(unittest.TestCase):
    def test_the_hint_names_the_stage_and_its_flags(self):
        line = stage_hint_line(at("S4", "hoi_nguoi_nha"))
        self.assertEqual(line, "Giai đoạn: S4 — khách đang cân nhắc (hỏi người nhà).")

    def test_a_stage_without_flags_has_no_parentheses(self):
        self.assertNotIn("(", stage_hint_line(at("S3")))


class IsolationTests(unittest.TestCase):
    def test_the_module_does_not_reach_into_nodes_runtime_or_llm(self):
        import re
        from pathlib import Path

        import ecommerce_callcenter_agent.agent.stage as module

        source = Path(module.__file__).read_text(encoding="utf-8")
        for forbidden in (r"agent\.nodes", r"agent\.runtime", r"ecommerce_callcenter_agent\.llm"):
            self.assertIsNone(re.search(rf"^\s*(?:from|import)\s+.*{forbidden}", source, re.M),
                              forbidden)


if __name__ == "__main__":
    unittest.main()
