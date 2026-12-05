"""A required transfer is made by the host; the model only tells the customer what happened."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.handoff_brief import (
    DEFAULT_NEXT_ACTION, REASON_MAP, build_required_brief,
)
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ToolFailure
from tests.test_turn_contracts import conversation

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "dataset" / "btc" / "schemas" / "handoff_brief.schema.json")
                    .read_text(encoding="utf-8"))
SAFETY = "bé nhà chị 6 tháng dùng máy này có an toàn không, có ảnh hưởng thuốc không"
ASK_PERSON = "cho chị gặp nhân viên"
COMPLAINT = "chị muốn khiếu nại, đơn giao trễ quá mà không ai báo gì"


class Model:
    def __init__(self, reply="Dạ em đã chuyển yêu cầu của chị cho nhân viên phụ trách ạ."):
        self.reply, self.calls = reply, 0

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "x", "entities": [], "uncertainties": [], "draft_rejections": []})}}])
        self.calls += 1
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": self.reply}}])


def ask(text, turn="t1", session="ho", phone=None):
    return AgentRequest(session_id=session, turn_id=turn, message=text, channel="hotline",
                        call_date="2026-10-15", identifiers={"phone": phone} if phone else {})


def seeded_phone():
    """A phone number that is in the CRM seed and belongs to exactly one customer."""
    seed = json.loads((ROOT / "dataset" / "btc" / "catalog" / "crm_seed.json")
                      .read_text(encoding="utf-8"))
    customers = seed if isinstance(seed, list) else next(v for v in seed.values()
                                                         if isinstance(v, list))
    counts = {}
    for customer in customers:
        counts[customer["phone"]] = counts.get(customer["phone"], 0) + 1
    return next(phone for phone, n in counts.items() if n == 1)


class FailingTransfer:
    """The real commerce server, except that the transfer itself fails."""

    def __init__(self, inner):
        self.inner = inner

    async def list_tools(self, *args, **kwargs):
        return await self.inner.list_tools(*args, **kwargs)

    async def call_tool(self, name, arguments=None, **kwargs):
        result = await self.inner.call_tool(name, arguments, **kwargs)
        if name == "handoff_transfer":
            from dataclasses import replace
            return replace(result, status="error", data=None,
                           error=ToolFailure("transport", "down", "transfer service down"))
        return result


class RealCommerce(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.crm.__aenter__()
        self.addAsyncCleanup(self.crm.__aexit__, None, None, None)

    def runtime(self, model, crm=None):
        return AgentRuntime(model, crm_client=crm or self.crm, turn_timeout=60)


class RequiredTransferTests(RealCommerce):
    def transfers(self, response):
        return [c for c in response.tool_calls if c["name"] in {"handoff.transfer", "workspace.handoff"}]

    async def test_a_safety_question_is_transferred_by_the_host_in_one_model_call(self):
        model = Model()
        response = await self.runtime(model).run(ask(SAFETY))
        self.assertEqual(response.status, "completed")
        sent = self.transfers(response)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["args"]["brief"]["escalation_reason"], "cau_hoi_y_te")
        self.assertEqual(model.calls, 1)            # the model only wrote the reply
        self.assertIn("chuyển", response.reply)
        self.assertEqual(response.tool_calls[0]["name"], "workspace.handoff")  # no callback number
        self.assertEqual(response.tool_calls[0]["result"]["status"], "queued")

    async def test_asking_for_a_person_gives_that_reason(self):
        response = await self.runtime(Model()).run(ask(ASK_PERSON))
        self.assertEqual(self.transfers(response)[0]["args"]["brief"]["escalation_reason"],
                         "khach_yeu_cau_gap_nguoi")

    async def test_the_brief_that_went_out_satisfies_the_published_schema(self):
        """For an identified caller, whose phone and name the tool node fills in."""
        for text in (SAFETY, ASK_PERSON):
            with self.subTest(text=text):
                response = await self.runtime(Model()).run(
                    ask(text, session=f"s-{len(text)}", phone=seeded_phone()))
                brief = dict(self.transfers(response)[0]["args"]["brief"])
                # The trace shows the phone as a vault token; the tool received the real one.
                self.assertRegex(brief["customer_phone"], r"^\[\[PHONE_\d+\]\]$")
                brief["customer_phone"] = "0912345678"
                errors = list(Draft202012Validator(SCHEMA).iter_errors(brief))
                self.assertEqual(errors, [], [e.message for e in errors])

    async def test_a_failed_transfer_is_never_reported_as_done(self):
        model = Model("Dạ em xin lỗi, em chưa chuyển được yêu cầu của chị, em sẽ báo lại ngay ạ.")
        response = await self.runtime(model, FailingTransfer(self.crm)).run(ask(ASK_PERSON, phone=seeded_phone()))
        self.assertEqual(response.status, "completed")
        self.assertNotIn("đã chuyển", response.reply)

    async def test_a_model_that_says_it_was_done_after_a_failure_is_corrected(self):
        model = Model("Dạ em đã chuyển yêu cầu của chị cho nhân viên rồi ạ.")
        response = await self.runtime(model, FailingTransfer(self.crm)).run(ask(ASK_PERSON, phone=seeded_phone()))
        self.assertNotIn("đã chuyển", response.reply)

    async def test_the_host_does_not_transfer_twice_in_one_call(self):
        runtime = self.runtime(Model())
        first = await runtime.run(ask(SAFETY, "t1"))
        second = await runtime.run(ask(ASK_PERSON, "t2"))
        self.assertEqual(len(self.transfers(first)), 1)
        self.assertEqual(self.transfers(second), [])

    async def test_an_allowed_verdict_is_left_to_the_model(self):
        model = Model("Dạ em xin lỗi chị về việc giao trễ ạ.")
        response = await self.runtime(model).run(ask(COMPLAINT))
        self.assertEqual(self.transfers(response), [])

    async def test_an_empty_reply_after_a_good_transfer_gets_the_fixed_line(self):
        from ecommerce_callcenter_agent.agent.nodes.agent import TRANSFERRED_LINE

        response = await self.runtime(Model(reply="")).run(ask(ASK_PERSON))
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.reply, TRANSFERRED_LINE)


class BriefTests(unittest.TestCase):
    def state(self, text, channel="hotline"):
        base = conversation(("c", text))
        base.update(channel=channel, call_date="2026-10-15", cart=[], working_slots={},
                    perception={"entities": []}, call_brief={"is_returning": False})
        return base

    def test_the_reason_comes_from_the_verdict(self):
        for code, expected in REASON_MAP.items():
            with self.subTest(code=code):
                brief = build_required_brief(self.state("Cho chị hỏi"), {"reasons": [code]})
                self.assertEqual(brief["escalation_reason"], expected)

    def test_an_unknown_or_empty_reason_is_other(self):
        for reasons in ([], ["something_new"]):
            brief = build_required_brief(self.state("Cho chị hỏi"), {"reasons": reasons})
            self.assertEqual(brief["escalation_reason"], "khac")
            self.assertEqual(brief["next_action"], DEFAULT_NEXT_ACTION)

    def test_every_field_the_tool_node_demands_is_present_and_non_empty(self):
        brief = build_required_brief(self.state("Cho chị gặp nhân viên"),
                                     {"reasons": ["customer_asked"]})
        for key in ("escalation_reason", "conversation_summary", "open_questions", "next_action"):
            self.assertTrue(brief[key], key)
        self.assertGreaterEqual(len(brief["conversation_summary"]), 20)

    def test_the_host_leaves_identity_and_the_filled_fields_to_the_tool_node(self):
        brief = build_required_brief(self.state("Cho chị gặp nhân viên"),
                                     {"reasons": ["customer_asked"]})
        for key in ("customer_phone", "customer_name", "product_advised", "price_quoted_vnd",
                    "generated_at"):
            self.assertNotIn(key, brief)

    def test_the_summary_says_why_and_the_questions_are_the_customers_questions(self):
        """Public J094: the summary and the open question were the customer's whole message."""
        text = ("Dạ, hôm trước em có nói chuyển máy anh qua nhân viên phụ trách. Anh hỏi thêm, "
                "để mức hút thấp nhất thì có an toàn khi đang bị đau không em? Chuyển giúp anh "
                "qua người chuyên môn nhé.")
        brief = build_required_brief(self.state(text), {"reasons": ["safety_PB06"]})
        self.assertTrue(brief["conversation_summary"].startswith("Khách hỏi về an toàn/y tế"))
        self.assertIn("mức hút thấp nhất", brief["conversation_summary"])
        self.assertEqual(brief["open_questions"], [
            "Anh hỏi thêm, để mức hút thấp nhất thì có an toàn khi đang bị đau không em?"])

    def test_the_customers_words_are_kept_and_bounded(self):
        brief = build_required_brief(self.state("x" * 900), {"reasons": ["customer_asked"]})
        self.assertLessEqual(len(brief["conversation_summary"]), 300)
        self.assertLessEqual(len(brief["open_questions"][0]), 300)


if __name__ == "__main__":
    unittest.main()
