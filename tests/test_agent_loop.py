"""Behavioral boundaries for the planner/executor loop over a real commerce MCP."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import UUID, uuid4
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ServerConfig

ROOT = Path(__file__).resolve().parents[1]


def call(name, args):
    return {"role": "assistant", "tool_calls": [{"id": "provider-reused-id", "type": "function",
            "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}]}


class Model:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "product_inquiry", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = next(self.steps)
            if isinstance(step, Exception):
                raise step
            message = {"role": "assistant", "content": step} if isinstance(step, str) else step
        return ModelResponse(choices=[{"message": message}])


def request(turn="one"):
    # No product named: these cases are about the model's own tool loop, so the host's
    # prefetched reads (tests/test_prefetch.py) are kept out of it.
    return AgentRequest(session_id="loop", turn_id=turn, message="Em tra giúp chị với",
                        channel="web_chat", call_date="2026-10-15", identifiers={})


class AgentLoopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.crm.__aenter__()
        self.addAsyncCleanup(self.crm.__aexit__, None, None, None)

    def runtime(self, model, **kwargs):
        return AgentRuntime(model, crm_client=self.crm, turn_timeout=30, **kwargs)

    async def test_voice_inventory_answers_a_single_exact_sku_from_one_tool_read(self):
        model = Model()
        runtime = self.runtime(model)
        voice = request().model_copy(update={
            "channel": "hotline", "output_mode": "speech", "message": "AirPure X còn hàng không em?",
        })
        streamed = [event async for event in runtime.run_stream(voice)]
        result = next(event["response"] for event in streamed if event["type"] == "final")
        self.assertEqual(result.status, "completed")
        self.assertEqual([event["name"] for event in result.tool_calls], ["inventory.check"])
        self.assertEqual(result.tool_calls[0]["args"]["sku"], "SKU-AP-X")
        self.assertEqual(result.reply, "Dạ, AirPure X còn hàng ạ.")
        self.assertIn(result.reply, [event["reply"] for event in streamed if event["type"] == "reply_ready"])
        start = next(event for event in streamed if event["type"] == "tool_planned")
        end = next(event for event in streamed if event["type"] == "tool_finished")
        self.assertEqual(start["tool_id"], end["tool_id"])
        self.assertLess(streamed.index(start), streamed.index(end))
        self.assertEqual(model.requests, [])

    async def test_voice_inventory_leaves_a_compound_question_with_the_agent(self):
        model = Model("Dạ, em kiểm tra giá và tình trạng còn hàng cho chị ạ.")
        voice = request().model_copy(update={
            "channel": "hotline", "output_mode": "speech",
            "message": "AirPure X còn hàng không em, với lại giá bao nhiêu?",
        })
        result = await self.runtime(model).run(voice)
        self.assertEqual(result.status, "completed")
        self.assertTrue(model.requests)

    async def test_voice_inventory_clarifies_unknown_brand_and_misheard_code(self):
        for text, clarification in (
            ("Mẫu AirPure đó còn hàng không em?", "Dạ, mình muốn kiểm tra tồn kho mẫu nào ạ?"),
            ("APU-X còn hàng không em?", "Dạ, em chưa nghe rõ mã sản phẩm. Mình nhắc lại giúp em ạ?"),
        ):
            with self.subTest(text=text):
                model = Model()
                voice = request().model_copy(update={
                    "channel": "hotline", "output_mode": "speech", "message": text,
                })
                result = await self.runtime(model).run(voice)
                self.assertEqual(result.reply, clarification)
                self.assertEqual(result.tool_calls, [])
                self.assertEqual(model.requests, [])

    async def test_voice_inventory_resolves_a_single_product_from_the_previous_reply(self):
        model = Model()
        runner = self.runtime(model)
        first = request().model_copy(update={
            "channel": "hotline", "output_mode": "speech", "message": "AirPure X còn hàng không em?",
        })
        await runner.run(first)
        followup = first.model_copy(update={"turn_id": "two", "message": "Mẫu đó còn hàng không em?"})
        result = await runner.run(followup)
        self.assertEqual(result.reply, "Dạ, AirPure X còn hàng ạ.")
        self.assertEqual([event["args"]["sku"] for event in result.tool_calls], ["SKU-AP-X"])

    async def test_multi_tool_pairing_business_date_and_replay(self):
        model = Model(call("catalog_search", {"query": "SKU-AP-X"}),
                      call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}),
                      call("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2099-01-01"}),
                      "Đã tra cứu sản phẩm.")
        runtime = self.runtime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual([t["name"] for t in response.tool_calls],
                         ["catalog.search", "inventory.check", "pricing.get_quote"])
        self.assertEqual([t["args"]["on"] for t in response.tool_calls[1:]],
                         ["2026-10-15", "2026-10-15"])
        expected = await self.crm.call_tool("inventory_check", {"sku": "SKU-AP-X", "on": "2026-10-15"})
        self.assertEqual(response.tool_calls[1]["result"], expected.data)
        history = model.requests[-1]["messages"]
        ids = [c["id"] for m in history for c in m.get("tool_calls", [])]
        observations = [m["tool_call_id"] for m in history if m["role"] == "tool"]
        self.assertEqual(ids, observations)
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual(await runtime.run(request()), response)
        self.assertEqual(len(model.requests), 4)
        self.assertNotIn("crm_get_customer", [t["function"]["name"] for t in model.requests[0]["tools"]])

    async def test_numeric_call_ids_survive_repair_commerce_and_control_rounds(self):
        generated = [UUID(hex=prefix + "123456789012abe868347b1a")
                     for prefix in ("cc1455ab", "cc1455ac", "cc1455ad")]
        model = Model(call("inventory_check", "not-json"),
                      call("catalog_search", {"query": "SKU-AP-X"}),
                      call("route_identity", {"reason": "Liên hệ 0901234567"}),
                      "Đã hoàn tất kiểm tra.")
        runtime = self.runtime(model)
        with patch("ecommerce_callcenter_agent.agent.nodes.agent.uuid4", side_effect=generated):
            response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual([trace["name"] for trace in response.tool_calls], ["catalog.search"])
        history = model.requests[-1]["messages"]
        expected = [f"call_{value.hex}" for value in generated]
        self.assertEqual([item["id"] for message in history for item in message.get("tool_calls", [])], expected)
        self.assertEqual([message["tool_call_id"] for message in history if message["role"] == "tool"], expected)
        self.assertNotIn("0901234567", repr(history))
        state = (await runtime.graph.aget_state({"configurable": {"thread_id": "loop"}})).values
        self.assertNotIn("0901234567", repr(state))
        self.assertEqual(await runtime.run(request()), response)

    async def test_trusted_calls_are_rejected_without_crm_execution(self):
        model = Model(call("crm_get_customer", {"phone": "0901234567"}),
                      call("pricing_get_quote", {"sku": "SKU-AP-X", "customer_phone": "0901234567"}),
                      "Em chưa có kết quả được xác minh.")
        runtime = self.runtime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.tool_calls, [])
        snapshot = (await runtime.graph.aget_state({"configurable": {"thread_id": "loop"}})).values
        self.assertNotIn("0901234567", repr(snapshot))
        self.assertEqual(snapshot["orchestration"]["tool_rounds"], 2)

    async def test_invalid_arguments_can_be_corrected_once(self):
        model = Model(call("inventory_check", "not-json"),
                      call("inventory_check", {"sku": "SKU-AP-X"}), "Đã kiểm tra.")
        response = await self.runtime(model).run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual([t["name"] for t in response.tool_calls], ["inventory.check"])
        observation = next(m for m in model.requests[1]["messages"] if m["role"] == "tool")
        self.assertEqual(json.loads(observation["content"])["error"]["code"], "invalid_arguments")

    async def test_business_failure_is_an_observation_not_success(self):
        model = Model(call("inventory_check", {"sku": "MISSING-SKU"}), "Không tìm thấy SKU.")
        response = await self.runtime(model).run(request())
        self.assertEqual(response.stop_reason, "tool_error")
        self.assertEqual(response.tool_calls[0]["name"], "inventory.check")
        observation = next(m for m in model.requests[-1]["messages"] if m["role"] == "tool")
        payload = json.loads(observation["content"])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["kind"], "business")

    async def test_batch_failure_is_not_hidden_by_last_successful_observation(self):
        batch = call("inventory_check", {"sku": "MISSING-SKU"})
        batch["tool_calls"].extend(call("pricing_get_quote", {"sku": "SKU-AP-X"})["tool_calls"])
        model = Model(batch, "Một tra cứu thất bại.", "Lượt mới.")
        runtime = self.runtime(model)
        response = await runtime.run(request())
        self.assertEqual(response.stop_reason, "tool_error")
        self.assertEqual([t["name"] for t in response.tool_calls],
                         ["inventory.check", "pricing.get_quote"])
        observations = [json.loads(m["content"]) for m in model.requests[-1]["messages"]
                        if m["role"] == "tool"]
        self.assertEqual([o["ok"] for o in observations], [False, True])
        self.assertEqual((await runtime.run(request("two"))).stop_reason, "final")

    async def test_malformed_call_in_batch_is_paired_but_never_executed(self):
        batch = call("inventory_check", "not-json")
        batch["tool_calls"].extend(call("pricing_get_quote", {"sku": "SKU-AP-X"})["tool_calls"])
        model = Model(batch, "Không kiểm tra được tồn kho.")
        response = await self.runtime(model).run(request())
        self.assertEqual(response.stop_reason, "tool_error")
        self.assertEqual([t["name"] for t in response.tool_calls], ["pricing.get_quote"])
        history = model.requests[-1]["messages"]
        call_ids = [c["id"] for m in history for c in m.get("tool_calls", [])]
        result_ids = [m["tool_call_id"] for m in history if m["role"] == "tool"]
        self.assertEqual(call_ids, result_ids)
        self.assertEqual(len(set(call_ids)), 2)
        failure = next(json.loads(m["content"]) for m in history if m["role"] == "tool"
                       and not json.loads(m["content"])["ok"])
        self.assertEqual(failure["error"]["code"], "invalid_arguments")

    async def test_fourth_tool_round_is_not_executed(self):
        # The cap is three rounds (design 18.3); a fourth call is answered, not run.
        model = Model(*[call("inventory_check", {"sku": "SKU-AP-X"}) for _ in range(5)])
        response = await self.runtime(model).run(request())
        self.assertEqual(response.stop_reason, "loop_limit")
        self.assertEqual(len(response.tool_calls), 3)
        self.assertEqual(model.requests[-1]["tool_choice"], "none")

    async def test_failure_after_execution_keeps_trace_without_replaying(self):
        model = Model(call("inventory_check", {"sku": "SKU-AP-X"}), RuntimeError("private failure"),
                      "Lượt mới.")
        runtime = self.runtime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.tool_calls[0]["name"], "inventory.check")
        self.assertEqual(await runtime.run(request()), response)
        next_response = await runtime.run(request("two"))
        self.assertEqual(next_response.tool_calls, [])
        self.assertEqual(next_response.status, "completed")
        self.assertFalse(any(m["role"] == "tool" for m in model.requests[-1]["messages"]))

    async def test_takeover_before_tool_prevents_execution(self):
        model = Model(call("inventory_check", {"sku": "SKU-AP-X"}))
        runtime = self.runtime(model)
        original = model.acompletion

        async def takeover(**kwargs):
            result = await original(**kwargs)
            if not kwargs.get("response_format"):
                await runtime.set_owner("loop", "staff")
            return result

        model.acompletion = takeover
        response = await runtime.run(request())
        self.assertEqual(response.status, "staff_owned")
        self.assertIsNone(response.reply)
        self.assertEqual(response.tool_calls, [])
        state = (await runtime.graph.aget_state({"configurable": {"thread_id": "loop"}})).values
        self.assertIsNone(state["final_response"])

    async def test_deadline_after_execution_keeps_completed_trace(self):
        model = Model(call("inventory_check", {"sku": "SKU-AP-X"}))
        runtime = self.runtime(model)
        original = model.acompletion

        async def stall(**kwargs):
            if not kwargs.get("response_format") and model.requests:
                await asyncio.sleep(10)
            return await original(**kwargs)

        model.acompletion = stall
        runtime.turn_timeout = 2
        response = await runtime.run(request())
        self.assertEqual(response.error.code, "turn_timeout")
        self.assertEqual(response.tool_calls[0]["name"], "inventory.check")


class DynamicBindingTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_public_tool_is_bound_and_executed_without_exposing_trusted_tools(self):
        from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs

        public_name = f"stock_lookup_{uuid4().hex}"
        private_name = f"private_lookup_{uuid4().hex}"
        unlabelled_name = f"unlabelled_lookup_{uuid4().hex}"
        source = f'''
from ecommerce_callcenter_agent.mcp_servers.commerce_server import mcp, BTC

@mcp.tool(name={public_name!r}, description="Read stock for a SKU and business date.",
          meta={{"visibility": "model_safe", "business_name": "inventory.dynamic_lookup"}})
def lookup(sku: str, on: str) -> dict:
    return BTC.inventory_check(sku, on=on)

@mcp.tool(name={private_name!r}, meta={{"visibility": "trusted"}})
def private_lookup() -> dict:
    raise RuntimeError("Trusted tool must never be executed by the planner")

@mcp.tool(name={unlabelled_name!r})
def unlabelled_lookup() -> dict:
    raise RuntimeError("Unlabelled tool must never be executed by the planner")

mcp.run(transport="stdio", show_banner=False)
'''
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "dynamic_server.py"
            script.write_text(source, encoding="utf-8")
            config = ServerConfig(name="dynamic", command=sys.executable, args=[str(script)],
                                  cwd=ROOT / "src", env={})
            args = {"sku": "SKU-AP-X", "on": "2026-10-15"}
            blocked = call(private_name, {})
            blocked["tool_calls"].extend(call(unlabelled_name, {})["tool_calls"])
            blocked["tool_calls"].extend(call("not_published", {})["tool_calls"])
            model = Model(call(public_name, args), "Đã tra tồn kho.",
                          blocked, "Không được phép tra dữ liệu riêng.")
            async with CommerceMCPClient(config) as crm:
                runtime = AgentRuntime(model, crm_client=crm, turn_timeout=30)
                response = await runtime.run(request())
                self.assertEqual(response.status, "completed")
                self.assertEqual(response.tool_calls, [{
                    "name": "inventory.dynamic_lookup", "args": args,
                    "result": cs.load_btc().inventory_check(**args),
                }])
                offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
                self.assertIn(public_name, offered)
                self.assertTrue({private_name, unlabelled_name, "crm_get_customer"}.isdisjoint(offered))
                denied = await runtime.run(request("two"))
                self.assertEqual(denied.stop_reason, "tool_error")
                self.assertEqual(denied.tool_calls, [])
                observations = [json.loads(m["content"]) for m in model.requests[-1]["messages"]
                                if m["role"] == "tool"]
                self.assertEqual([o["error"]["code"] for o in observations[-3:]],
                                 ["tool_not_allowed"] * 3)


if __name__ == "__main__":
    unittest.main()
