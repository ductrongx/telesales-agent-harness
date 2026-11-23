"""Which skill a stage, its flags and the customer's words call for, and which wins a tie."""
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.skills import registry, runtime
from ecommerce_callcenter_agent.skills.render import SKILL_BUDGET_TOKENS, render
from ecommerce_callcenter_agent.skills.selector import (
    CREATE, DOMAIN, MODIFY, STAGE_SKILL_ORDER, select_for_stage,
)
from tests.test_turn_contracts import conversation


def state(text="Chạy có ồn không em", *, stage="S3", flags=()):
    base = conversation(("c", text))
    base.update(stage=stage, stage_flags=list(flags), call_brief={"is_returning": False},
                cart=[], working_slots={}, perception={"entities": []})
    return base


def chosen(text="Chạy có ồn không em", *, stage="S3", flags=(), handoff="forbidden",
           callback=False):
    turn = {"kind": "statement", "order_intent": False, "returning": False,
            "callback_intent": callback, "handoff": {"verdict": handoff}}
    with patch("ecommerce_callcenter_agent.agent.turn_kind.classify_turn", return_value=turn):
        return select_for_stage(state(text, stage=stage, flags=flags))


class ConditionTests(unittest.TestCase):
    def test_each_row_of_the_table_picks_its_skill(self):
        cases = (
            ("handoff", chosen(handoff="required")),
            ("handoff", chosen(stage="H1", handoff="allowed")),
            ("price-change", chosen(flags=("gia_km_doi",))),
            ("order-completion", chosen("Lên đơn cho chị nhé", stage="S5")),
            ("after-sales-support", chosen("Cho chị hỏi chút", stage="H1")),
            ("callback-scheduling", chosen("Để chị hỏi chồng đã nhé", stage="S4",
                                           flags=("hoi_nguoi_nha",))),
            ("callback-scheduling", chosen("Chị cân nhắc thêm đã nhé", stage="S4",
                                           flags=("can_nhac",))),
            ("callback-scheduling", chosen("Em gọi lại cho chị lúc 3 giờ chiều mai nhé", stage="S3")),
            ("objection-handling", chosen("Đắt quá em ơi", flags=("phan_doi_gia",))),
            ("objection-handling", chosen("Bên kia rẻ hơn em ạ", flags=("doi_thu",))),
            ("returning-opening", chosen(stage="S1", flags=("khach_quay_lai",))),
            ("needs-discovery", chosen(stage="S2")),
            ("product-advice", chosen(stage="S3")),
        )
        for expected, selection in cases:
            with self.subTest(expected=expected, reason=selection.selection_reason):
                self.assertEqual(selection.skill_id, expected)

    def test_a_stage_with_nothing_to_say_selects_no_skill(self):
        for stage in ("S1", "S6"):
            selection = chosen(stage=stage)
            self.assertIsNone(selection.skill_id, stage)
            self.assertIsNone(selection.workflow)

    def test_domain_skills_use_the_domain_workflow_and_order_skills_keep_theirs(self):
        self.assertEqual(chosen(stage="S3").workflow, DOMAIN)
        self.assertEqual(chosen("Lên đơn cho chị nhé", stage="S5").workflow, CREATE)
        self.assertEqual(chosen("Đổi size đơn hôm trước giúp chị", stage="H1").workflow, MODIFY)

    def test_the_reason_names_the_stage_and_the_skill(self):
        self.assertEqual(chosen(stage="S2").selection_reason, "stage:S2:needs-discovery")


class PriorityTests(unittest.TestCase):
    def test_a_required_transfer_beats_everything(self):
        selection = chosen("Lên đơn cho chị nhé", stage="S5",
                           flags=("gia_km_doi", "phan_doi_gia"), handoff="required")
        self.assertEqual(selection.skill_id, "handoff")

    def test_a_changed_price_beats_an_order_and_an_order_beats_after_sales(self):
        self.assertEqual(chosen("Lên đơn cho chị nhé", stage="S5",
                                flags=("gia_km_doi",)).skill_id, "price-change")
        self.assertEqual(chosen("Đổi size đơn hôm trước giúp chị", stage="H1").skill_id,
                         "order-completion")

    def test_a_callback_beats_an_objection_and_an_objection_beats_advice(self):
        both = chosen("Để chị hỏi chồng đã, mà đắt quá em ơi", stage="S4",
                      flags=("hoi_nguoi_nha", "phan_doi_gia"))
        self.assertEqual(both.skill_id, "callback-scheduling")
        self.assertEqual(chosen("Đắt quá em ơi", stage="S3", flags=("phan_doi_gia",)).skill_id,
                         "objection-handling")

    def test_a_flag_raised_turns_ago_does_not_pull_its_procedure_back_in(self):
        """The objection was answered; this turn asks about something else."""
        self.assertEqual(chosen("Chạy có ồn không em", stage="S3", flags=("phan_doi_gia",)).skill_id,
                         "product-advice")
        self.assertEqual(chosen("Chạy có ồn không em", stage="S4", flags=("hoi_nguoi_nha",)).skill_id,
                         None)

    def test_the_order_is_the_documented_one(self):
        self.assertEqual(STAGE_SKILL_ORDER[0], "handoff")
        self.assertEqual(STAGE_SKILL_ORDER[-1], "product-advice")
        self.assertEqual(len(set(STAGE_SKILL_ORDER)), 9)

    def test_the_same_state_always_names_the_same_skill(self):
        first = chosen(stage="S4", flags=("hoi_nguoi_nha", "phan_doi_gia", "gia_km_doi"))
        for _ in range(5):
            self.assertEqual(chosen(stage="S4", flags=("phan_doi_gia", "gia_km_doi",
                                                      "hoi_nguoi_nha")).skill_id, first.skill_id)


class RenderingTests(unittest.TestCase):
    def test_every_domain_skill_fits_its_budget(self):
        skills = registry.load()
        for name in STAGE_SKILL_ORDER:
            if name == "order-completion":
                continue
            with self.subTest(skill=name):
                text = render(skills[name], DOMAIN)
                self.assertIsNotNone(text, f"{name} does not fit {SKILL_BUDGET_TOKENS} tokens")
                self.assertIn("## Steps", text)
                self.assertIn("## Stop when", text)
                self.assertIn("not authorisation", text)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        runtime._cache = None
        self.addCleanup(setattr, runtime, "_cache", None)

    def test_the_runtime_injects_the_skill_the_stage_names(self):
        text = runtime.turn_context(state(stage="S2", flags=()))
        self.assertIsNotNone(text)
        self.assertIn("## Steps", text)


if __name__ == "__main__":
    unittest.main()
