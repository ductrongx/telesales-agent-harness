"""The stage reducer wired into the graph: off, shadow and active, and the worked example."""
import json
import unittest
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes.respond import _stage_after_loop
from ecommerce_callcenter_agent.agent.request import DATA_BLOCK_HEADER
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.agent.stage import StageDecision, stage_mode, with_resume
from tests.test_episode_summary import human, state as chat_state, tool


class Model:
    def __init__(self):
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "x", "entities": [], "uncertainties": [], "draft_rejections": []})}}])
        self.requests.append(kwargs)
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": "Dạ vâng ạ."}}])

    def data_block(self, index=-1):
        for message in reversed(self.requests[index]["messages"]):
            content = message.get("content")
            if isinstance(content, str) and content.startswith(DATA_BLOCK_HEADER):
                return json.loads(content[len(DATA_BLOCK_HEADER):])
        raise AssertionError("no data block")


def ask(text, turn, session="stage"):
    return AgentRequest(session_id=session, turn_id=turn, message=text, channel="hotline",
                        call_date="2026-10-12", identifiers={})


CALL_ONE = (
    "Chị muốn hỏi máy lọc không khí",
    "Phòng chị khoảng 25 mét vuông, nhà có bé nhỏ",
    "Chạy có ồn không em",
    "Hơi đắt, ngân sách chị tầm 5 triệu",
    "Để chị hỏi ông xã đã",
    "Tối thứ sáu tầm tám giờ nhé",
    "Ok cảm ơn em",
)


class ModeTests(unittest.IsolatedAsyncioTestCase):
    async def run_one(self, mode):
        with patch.dict("os.environ", {"SUDO_STAGE": mode}):
            model = Model()
            runtime = AgentRuntime(model, turn_timeout=60)
            await runtime.run(ask("Chị muốn hỏi máy lọc không khí", "t1"))
            return model, await runtime.session_state("stage")

    def test_the_mode_reads_the_environment_and_an_unknown_value_is_off(self):
        for value, expected in (("", "off"), ("shadow", "shadow"), ("active", "active"),
                                ("ACTIVE", "active"), ("turbo", "off")):
            with patch.dict("os.environ", {"SUDO_STAGE": value}):
                self.assertEqual(stage_mode(), expected, value)

    async def test_off_computes_nothing_and_adds_nothing_to_the_prompt(self):
        model, state = await self.run_one("off")
        self.assertNotIn("stage_history", state)
        self.assertNotIn("stage", model.data_block())

    async def test_shadow_records_the_stage_but_leaves_the_prompt_alone(self):
        model, state = await self.run_one("shadow")
        self.assertTrue(state["stage_history"])
        self.assertEqual(state["stage"], "S2")
        self.assertNotIn("stage", model.data_block())

    async def test_active_puts_the_stage_and_its_checklist_in_the_data_block(self):
        model, _ = await self.run_one("active")
        block = model.data_block()["stage"]
        self.assertEqual(block["current"], "S2")
        self.assertIn("Giai đoạn: S2", block["hint"])
        self.assertTrue(block["checklist"]["do"] and block["checklist"]["dont"])

    async def test_the_graph_runs_the_stage_node_between_working_and_the_orchestrator(self):
        runtime = AgentRuntime(Model(), turn_timeout=60)
        nodes = set(runtime.graph.get_graph().nodes)
        self.assertIn("stage", nodes)

    async def test_a_broken_stage_never_fails_the_turn(self):
        with patch.dict("os.environ", {"SUDO_STAGE": "active"}), patch(
                "ecommerce_callcenter_agent.agent.nodes.stage.signals_from_state",
                side_effect=RuntimeError("boom")):
            runtime = AgentRuntime(Model(), turn_timeout=60)
            response = await runtime.run(ask("Chị muốn hỏi máy lọc không khí", "t1"))
        self.assertEqual(response.status, "completed")


class WorkedExampleTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_first_call_of_design_18_5_8(self):
        with patch.dict("os.environ", {"SUDO_STAGE": "shadow"}):
            runtime = AgentRuntime(Model(), turn_timeout=60)
            trail = []
            for index, text in enumerate(CALL_ONE, start=1):
                response = await runtime.run(ask(text, f"t{index}"))
                self.assertEqual(response.status, "completed")
                state = await runtime.session_state("stage")
                trail.append((state["stage"], tuple(state["stage_flags"])))
        self.assertEqual([stage for stage, _ in trail],
                         ["S2", "S3", "S3", "S3", "S4", "S4", "S6"])
        self.assertIn("phan_doi_gia", trail[3][1])
        self.assertIn("hoi_nguoi_nha", trail[4][1])
        self.assertNotIn("phan_doi_gia", trail[4][1])


def decision(stage, *flags):
    return StageDecision(stage=stage, flags=frozenset(flags))


class AfterTheLoopTests(unittest.TestCase):
    def patch_for(self, current, *events):
        base = chat_state(human("lên đơn cho chị"), *events)
        base.update(stage=current.stage, stage_flags=sorted(current.flags),
                    resume_stage=current.resume_stage, stage_history=[])
        return base

    def test_a_created_order_moves_the_stage_to_s6(self):
        base = self.patch_for(decision("S5"), tool("o1", "order_create", {}, {"order_id": "OD1"}))
        with patch.dict("os.environ", {"SUDO_STAGE": "shadow"}):
            patch_ = _stage_after_loop(base)
        self.assertEqual(patch_["stage"], "S6")
        self.assertEqual(patch_["stage_history"][-1]["phase"], "post")

    def test_a_failed_create_goes_to_h1_with_an_unclear_order(self):
        base = self.patch_for(decision("S5"),
                              tool("o1", "order_create", {}, None, ok=False))
        with patch.dict("os.environ", {"SUDO_STAGE": "shadow"}):
            patch_ = _stage_after_loop(base)
        self.assertEqual((patch_["stage"], patch_["resume_stage"]), ("H1", "S5"))
        self.assertIn("don_chua_ro", patch_["stage_flags"])

    def test_nothing_changes_when_the_stage_is_off_or_no_tool_moved_it(self):
        base = self.patch_for(decision("S3"), tool("q1", "pricing_get_quote", {"sku": "x"},
                                                   {"final_price_vnd": 1}))
        with patch.dict("os.environ", {"SUDO_STAGE": "off"}):
            self.assertEqual(_stage_after_loop(base), {})
        with patch.dict("os.environ", {"SUDO_STAGE": "shadow"}):
            self.assertEqual(_stage_after_loop(base), {})


class ResumeTests(unittest.TestCase):
    def test_once_the_brief_is_known_a_returning_caller_gets_the_stage_to_resume(self):
        base = chat_state(human("alo em ơi"))
        base["call_brief"] = {"is_returning": True,
                              "open_blockers": ["product:SKU-AP-X: hỏi chồng"]}
        resumed = with_resume(decision("S1"), base)
        self.assertEqual((resumed.stage, resumed.resume_stage), ("S1", "S4"))
        self.assertIn("khach_quay_lai", resumed.flags)

    def test_nothing_is_added_without_a_journey_or_outside_s1(self):
        base = chat_state(human("alo em ơi"))
        self.assertEqual(with_resume(decision("S1"), base), decision("S1"))
        base["call_brief"] = {"is_returning": True, "current_interest": ["SKU-AP-X"]}
        self.assertEqual(with_resume(decision("S3"), base), decision("S3"))


if __name__ == "__main__":
    unittest.main()
