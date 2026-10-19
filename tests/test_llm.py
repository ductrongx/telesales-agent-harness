"""Named routing, fallback boundaries and structured/tool output behavior."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import litellm
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.llm.client import LLMClient, LLMOutputError
from ecommerce_callcenter_agent.llm.config import LLMConfig, LLMConfigurationError, load_config
from ecommerce_callcenter_agent.llm.router import LLMRequestError, LLMRoutingError, ModelRouter


def config(**backup_overrides):
    return LLMConfig.model_validate({"timeout_seconds": 2, "models": {
        "fast": {"primary": {"model": "openai/primary"},
                 "fallbacks": [{"model": "openai/backup", **backup_overrides}]},
    }})


def response(content=None, calls=None):
    return litellm.ModelResponse(choices=[{"finish_reason": "tool_calls" if calls else "stop",
        "message": {"role": "assistant", "content": content, "tool_calls": calls}}])


class LLMTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_selects_next_model_and_reports_attempts(self):
        rate_limit = litellm.RateLimitError("private-provider-detail", "openai", "primary")
        with patch("litellm.acompletion", new=AsyncMock(side_effect=[rate_limit, response("Đã trả lời")])) as api:
            result = await LLMClient(config()).generate(model="fast", messages=[HumanMessage(content="Chào")])
        self.assertEqual(result.message.content, "Đã trả lời")
        self.assertEqual(result.model, "openai/backup")
        self.assertEqual([x.outcome for x in result.attempts], ["transient_error", "success"])
        self.assertEqual([call.kwargs["model"] for call in api.await_args_list],
                         ["openai/primary", "openai/backup"])

    async def test_authentication_and_bad_request_do_not_switch_models(self):
        for cls in (litellm.AuthenticationError, litellm.BadRequestError):
            error = cls(message="private-key-and-prompt", llm_provider="openai", model="primary")
            with self.subTest(error=cls.__name__), patch("litellm.acompletion", new=AsyncMock(side_effect=error)) as api:
                with self.assertRaises(LLMRequestError) as failure:
                    await LLMClient(config()).generate(model="fast", messages=[{"role": "user", "content": "Hi"}])
                self.assertEqual(api.await_count, 1)
                self.assertNotIn("private-key-and-prompt", str(failure.exception))

    async def test_connection_and_server_failures_exhaust_finite_targets(self):
        for cls in (litellm.APIConnectionError, litellm.InternalServerError):
            error = cls(message="server detail", llm_provider="openai", model="primary")
            with self.subTest(error=cls.__name__), patch("litellm.acompletion", new=AsyncMock(side_effect=error)) as api:
                with self.assertRaises(LLMRoutingError) as failure:
                    await LLMClient(config()).generate(model="fast", messages=[HumanMessage(content="Hi")])
                self.assertEqual(api.await_count, 2)
                self.assertFalse(failure.exception.deadline)
                self.assertEqual(len(failure.exception.attempts), 2)

    async def test_deadline_cancels_slow_primary_without_granting_fallback_new_budget(self):
        cancelled = asyncio.Event()

        async def slow(**kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch("litellm.acompletion", new=AsyncMock(side_effect=slow)) as api:
            with self.assertRaises(LLMRoutingError) as failure:
                await LLMClient(config()).generate(model="fast", messages=[HumanMessage(content="Hi")],
                                                  timeout_seconds=0.02)
            self.assertTrue(failure.exception.deadline)
            self.assertTrue(cancelled.is_set())
            self.assertEqual(api.await_count, 1)

    async def test_fallback_receives_remaining_budget(self):
        budgets = []

        async def invoke(target, remaining):
            budgets.append(remaining)
            if target.model.endswith("primary"):
                await asyncio.sleep(0)
                raise litellm.RateLimitError("busy", "openai", target.model)
            return "ok"

        with patch("ecommerce_callcenter_agent.llm.router.asyncio", wraps=asyncio) as runtime:
            runtime.get_running_loop.return_value = Mock()
            runtime.get_running_loop.return_value.time.side_effect = [10.0, 10.0, 10.25]
            result = await ModelRouter(config()).run("fast", invoke, timeout_seconds=1)
        self.assertEqual(result.value, "ok")
        self.assertEqual(budgets, [1.0, 0.75])

    async def test_caller_cancellation_does_not_trigger_fallback(self):
        started = asyncio.Event()

        async def slow(**kwargs):
            started.set()
            await asyncio.Event().wait()

        with patch("litellm.acompletion", new=AsyncMock(side_effect=slow)) as api:
            task = asyncio.create_task(LLMClient(config()).generate(model="fast", messages=[HumanMessage(content="Hi")]))
            await started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(api.await_count, 1)

    async def test_structured_output_validates_open_intent_and_rejects_bad_output_without_fallback(self):
        with patch("litellm.acompletion", new=AsyncMock(return_value=response(
            '{"intent":"hỏi bảo hành","entities":[],"uncertainties":[]}'
        ))):
            result = await LLMClient(config()).generate_structured(
                model="fast", messages=[HumanMessage(content="Bảo hành sao?")], response_model=PerceptionResult)
            self.assertEqual(result.intent, "hỏi bảo hành")
        for content in ('{"intent":"hi"}', 'not JSON'):
            with self.subTest(content=content), patch("litellm.acompletion", new=AsyncMock(return_value=response(content))) as api:
                with self.assertRaises(LLMOutputError):
                    await LLMClient(config()).generate_structured(
                        model="fast", messages=[HumanMessage(content="Hi")], response_model=PerceptionResult)
                self.assertEqual(api.await_count, 1)

    async def test_tool_call_survives_into_followup_tool_message(self):
        calls = [{"id": "call-1", "type": "function",
                  "function": {"name": "catalog_search", "arguments": '{"sku":"SKU-1"}'}}]
        with patch("litellm.acompletion", new=AsyncMock(side_effect=[response(calls=calls), response("Đã tra")])) as api:
            client = LLMClient(config())
            answer = await client.generate(model="fast", messages=[HumanMessage(content="Tìm SKU-1")])
            self.assertEqual(answer.message.tool_calls[0]["args"], {"sku": "SKU-1"})
            await client.generate(model="fast", messages=[
                answer.message, ToolMessage(content='{"items":[]}', tool_call_id="call-1"),
            ])
            sent = api.await_args_list[1].kwargs["messages"]
            self.assertEqual(sent[0]["tool_calls"][0]["id"], sent[1]["tool_call_id"])

    async def test_invalid_tool_json_is_not_treated_as_success_or_fallback(self):
        calls = [{"id": "call-1", "type": "function", "function": {"name": "search", "arguments": "[]"}}]
        with patch("litellm.acompletion", new=AsyncMock(return_value=response(calls=calls))) as api:
            with self.assertRaises(LLMOutputError):
                await LLMClient(config()).generate(model="fast", messages=[HumanMessage(content="Hi")])
            self.assertEqual(api.await_count, 1)

    async def test_unknown_alias_missing_credentials_and_incompatible_fallback_fail_before_provider(self):
        cases = [
            (config(), "unknown", {}),
            (config(supports_tools=False), "fast", {"tools": [{"type": "function"}]}),
        ]
        for cfg, alias, extra in cases:
            with self.subTest(alias=alias, extra=extra), patch("litellm.acompletion", new=AsyncMock()) as api:
                with self.assertRaises(LLMConfigurationError):
                    await LLMClient(cfg).generate(model=alias, messages=[HumanMessage(content="Hi")], **extra)
                api.assert_not_awaited()
        cfg = LLMConfig.model_validate({"models": {"fast": {"primary": {
            "model": "openai/primary", "api_key_env": "MISSING_TEST_KEY",
        }}}})
        with patch.dict(os.environ, {}, clear=True), patch("litellm.acompletion", new=AsyncMock()) as api:
            with self.assertRaises(LLMConfigurationError):
                await LLMClient(cfg).generate(model="fast", messages=[HumanMessage(content="Hi")])
            api.assert_not_awaited()

    def test_yaml_expansion_is_explicit_and_does_not_embed_api_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "configs" / "model.yaml"
            path.parent.mkdir()
            path.write_text('models:\n  fast:\n    primary:\n      model: "${TEST_MODEL_ID}"\n      api_key_env: TEST_KEY\n', encoding="utf-8")
            with patch.dict(os.environ, {"TEST_MODEL_ID": "openai/chosen", "TEST_KEY": "private-secret"}):
                loaded = load_config(path)
                self.assertEqual(loaded.resolve("fast")[0].model, "openai/chosen")
                self.assertNotIn("private-secret", loaded.model_dump_json())
            with patch.dict(os.environ, {}, clear=True), self.assertRaises(LLMConfigurationError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
