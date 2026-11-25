"""Gate for the voice work: chat requests to the model must not change by a single character.

Voice adds request fields and runtime paths (output mode, tool-planned events, read-only turns,
call opening). Each of them is meant to be inert for chat. This test runs a few scripted chat
conversations through the real runtime with a client that records every request, and compares the
recording with a golden file written *before* any voice change to the core.

If a change to the chat prompt is intended (by anyone, not just voice), regenerate the golden:

    $env:UPDATE_CHAT_PROMPT_SNAPSHOT = "1"; python -m unittest tests.test_chat_prompt_snapshot

and review the diff. The static system prompt is replaced by a placeholder so that editing its
wording does not churn the golden; everything around it (history, turn note, data block, style
reminder) is compared exactly.
"""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from litellm import ModelResponse

from ecommerce_callcenter_agent.evaluation.runner import RunConfig, ScenarioRunner
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT
from tests.memory.e2e.test_evaluation_adapter import PHONE, ResolvingCRM, SCENARIO

GOLDEN = Path(__file__).parent / "golden" / "chat_prompt_snapshot.json"
UPDATE = os.environ.get("UPDATE_CHAT_PROMPT_SNAPSHOT") == "1"
PLACEHOLDER = "<CHAT_SYSTEM_PROMPT>"


def _scenario(scenario_id: str, channel: str, turns_1: list[str], turns_2: list[str]) -> dict:
    scenario = copy.deepcopy(SCENARIO)
    scenario["scenario_id"] = scenario_id
    scenario["calls"]["call_1"]["channel"] = channel
    scenario["calls"]["call_1"]["customer_turns"] = turns_1
    scenario["calls"]["call_2"]["channel"] = channel
    scenario["calls"]["call_2"]["customer_turns"] = turns_2
    return scenario


SCENARIOS = [
    # Spoken transcript on the hotline: the BTC scenarios run this way.
    _scenario("SNAP-HOTLINE", "hotline",
              ["phòng em 22 mét vuông, tư vấn giúp em", "giá khoảng năm triệu thôi nhé"],
              ["chị gọi lại về cái hôm trước", "để chị hỏi chồng đã rồi gọi lại"]),
    # Typed chat on the two chat channels.
    _scenario("SNAP-FANPAGE", "chat_fanpage",
              ["sp nay co ship cod k a", "phong 22m2 dung dc k shop"],
              ["shop oi hom truoc minh hoi may loc", "dat dc roi do"]),
    _scenario("SNAP-ZALO", "zalo_oa",
              ["Cho mình hỏi máy lọc không khí cho phòng ngủ", "ngân sách khoảng 5tr"],
              ["mình muốn đổi ý lấy màu trắng", "cảm ơn shop nhé"]),
]


class RecordingClient:
    """Answers like the scripted model of the e2e tests and records every request."""

    def __init__(self, log: list) -> None:
        self.log = log

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            self.log.append({"kind": "perception", "messages": _normalized(messages)})
            content = json.dumps({"intent": "tu_van", "entities": [], "uncertainties": []})
        else:
            self.log.append({"kind": "agent", "messages": _normalized(messages),
                             "options": sorted(k for k in kwargs if k != "stream")})
            content = "Dạ em ghi nhận rồi ạ, chị cho em xin thêm một chút thông tin nhé."
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


def _normalized(messages: list) -> list:
    out = copy.deepcopy(messages)
    for message in out:
        if message.get("content") == CHAT_SYSTEM_PROMPT:
            message["content"] = PLACEHOLDER
    return out


async def record_all() -> dict[str, list]:
    recorded: dict[str, list] = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for scenario in SCENARIOS:
            log: list = []
            config = RunConfig(
                name=scenario["scenario_id"], client_factory=lambda log=log: RecordingClient(log),
                crm_factory=ResolvingCRM, with_memory=True, db_dir=root / f"db-{scenario['scenario_id']}")
            single = root / scenario["scenario_id"]
            single.mkdir()
            (single / f"{scenario['scenario_id']}.json").write_text(
                json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
            report = await ScenarioRunner(config, run_id="snapshot").run(
                single, root / f"{scenario['scenario_id']}.jsonl")
            assert report.turns_failed == 0, report.failures
            recorded[scenario["scenario_id"]] = log
    return recorded


class ChatPromptSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_recording_is_deterministic(self):
        first, second = await record_all(), await record_all()
        self.assertEqual(first, second, "the snapshot would be flaky: a request depends on time or randomness")

    async def test_chat_requests_match_the_golden(self):
        recorded = await record_all()
        for scenario_id, log in recorded.items():
            self.assertTrue(any(row["kind"] == "agent" for row in log), scenario_id)
        text = json.dumps(recorded, ensure_ascii=False, indent=1, sort_keys=True)
        if UPDATE or not GOLDEN.exists():
            GOLDEN.parent.mkdir(exist_ok=True)
            GOLDEN.write_text(text + "\n", encoding="utf-8")
            if not UPDATE:
                self.fail(f"{GOLDEN.name} did not exist and was just written; review it and rerun")
            return
        expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(sorted(expected), sorted(recorded))
        for scenario_id in expected:
            self.assertEqual(len(expected[scenario_id]), len(recorded[scenario_id]),
                             f"{scenario_id}: number of model calls changed")
            for index, (want, got) in enumerate(zip(expected[scenario_id], recorded[scenario_id])):
                self.assertEqual(want, got, f"{scenario_id}: model call #{index} changed")


if __name__ == "__main__":
    unittest.main()
