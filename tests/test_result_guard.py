"""Protocol metadata stays stable while business payloads remain PII-filtered."""
from copy import deepcopy
import unittest

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.agent.context import LLMContext, SessionTrust
from ecommerce_callcenter_agent.guardrails.result import check_result


class ResultGuardTests(unittest.TestCase):
    def test_correlation_ids_are_not_masked_but_identical_payload_values_are(self):
        call_id = "call_cc1455ab123456789012abe868347b1a"
        name = "probe_123456789012"
        context = LLMContext(client=None, trust=SessionTrust())
        update = {
            "orchestration": {
                "task": {"action": name, "call_id": call_id,
                         "arguments": {"id": call_id, "phone": "0901234567", "_internal": "secret"}},
                "tool_outcomes": [{"id": call_id, "name": name, "payload": {
                    "ok": True, "data": {"id": call_id, "phone": "0901234567", "_internal": "secret"}}}],
            },
            "messages": [AIMessage(content="", tool_calls=[{
                "id": call_id, "name": name, "args": {"phone": "0901234567"}}]),
                ToolMessage(content="0901234567", tool_call_id=call_id, name=name)],
        }
        original = deepcopy(update)
        result = check_result(update, context)
        task = result["orchestration"]["task"]
        outcome = result["orchestration"]["tool_outcomes"][0]
        self.assertEqual(task["call_id"], call_id)
        self.assertEqual(task["action"], name)
        self.assertEqual(outcome["id"], call_id)
        self.assertEqual(outcome["name"], name)
        self.assertEqual(result["messages"][0].tool_calls[0]["id"], call_id)
        self.assertEqual(result["messages"][1].tool_call_id, call_id)
        self.assertEqual(result["messages"][1].name, name)
        for payload in (task["arguments"], outcome["payload"]["data"]):
            self.assertNotEqual(payload["id"], call_id)
            self.assertNotIn("0901234567", repr(payload))
            self.assertNotIn("_internal", payload)
        self.assertNotIn("0901234567", repr(result["messages"]))
        self.assertEqual(update, original)

    def test_trace_keeps_registry_name_without_exempting_business_arguments(self):
        name = "probe_123456789012"
        trace = {"name": name, "args": {"id": "123456789012"},
                 "result": {"phone": "0901234567", "_internal": "secret"}}
        update = {"tool_calls": [trace], "orchestration": {"tool_outcomes": [{
            "id": "call_123456789012", "name": name, "payload": {"ok": True}, "trace": trace}]}}
        context = LLMContext(client=None, trust=SessionTrust())
        result = check_result(update, context)
        for sanitized in (result["tool_calls"][0], result["orchestration"]["tool_outcomes"][0]["trace"]):
            self.assertEqual(sanitized["name"], name)
            self.assertNotIn("123456789012", repr(sanitized["args"]))
            self.assertNotIn("0901234567", repr(sanitized["result"]))
            self.assertNotIn("_internal", sanitized["result"])


    def test_quote_source_ids_survive_numeric_runs_without_exempting_quote_data(self):
        call_id = "call_cc1455ab123456789012abe868347b1a"
        context = LLMContext(client=None, trust=SessionTrust())
        result = check_result({"quote_snapshot": {
            "source_tool_call_ids": [call_id],
            "quotes": [{"sku": "SKU-AP-X", "final_price_vnd": 4890000,
                        "customer_phone": "0901234567", "id": call_id}],
        }}, context)["quote_snapshot"]
        self.assertEqual(result["source_tool_call_ids"], [call_id])
        self.assertNotIn("0901234567", repr(result["quotes"]))
        self.assertNotEqual(result["quotes"][0]["id"], call_id)
if __name__ == "__main__":
    unittest.main()
