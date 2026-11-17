"""Single gateway for model calls through the configured LiteLLM Router."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import time
from typing import Any

import yaml
from litellm import CustomStreamWrapper, ModelResponse, Router

from ecommerce_callcenter_agent.llm.router import (
    DEFAULT_CONFIG_PATH, available_router_settings, load_model_list,
)
from ecommerce_callcenter_agent.llm.usage import METER
from langsmith import traceable, get_current_run_tree

logger = logging.getLogger(__name__)

#: Per request, enforced here. configs/model.yaml already says ``timeout: 30``, but one
#: request still waited 19 minutes on a socket read inside LiteLLM's Responses bridge, so
#: the limit has to hold even when the provider layer ignores its own.
REQUEST_TIMEOUT_S = 45.0
#: A call this slow is logged, so a slow model is seen before it is a timeout.
SLOW_CALL_S = 20.0


def _record_llm_usage(response: ModelResponse) -> None:
    """Attach actual model and token usage to LangSmith, and to the local meter.

    The local meter is recorded first and unconditionally. LangSmith may be disabled,
    unreachable or outside a run tree; an experiment still has to be able to state what
    it spent, from its own process.
    """
    METER.record(response)

    run = get_current_run_tree()
    if run is None:
        return

    if response.model:
        run.metadata["ls_model_name"] = response.model

    usage = response.usage
    if usage is None:
        return

    input_tokens = usage.prompt_tokens or 0
    output_tokens = usage.completion_tokens or 0

    run.set(
        usage_metadata={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": (
                usage.total_tokens
                if usage.total_tokens is not None
                else input_tokens + output_tokens
            ),
        }
    )

class LLMClient:
    """Reuse one Router for synchronous and asynchronous model requests.

    Messages use OpenAI's role/content/tool_calls format. Responses, streaming
    iterators, and provider exceptions are returned unchanged by this gateway.
    Deployments whose API key variable is unset are skipped (with their fallback
    routes); at least one key must be set before constructing the client.
    """

    def __init__(self, config_path: str | Path = DEFAULT_CONFIG_PATH) -> None:
        with Path(config_path).open(encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
        model_list = load_model_list(config_path)
        self._router = Router(
            model_list=model_list,
            **available_router_settings(config.get("router_settings", {}), model_list),
        )
    @traceable(
        run_type="llm",
        name="litellm-completion",
    )
    def completion(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> ModelResponse | CustomStreamWrapper:
        """Call a configured model alias; kwargs override its default parameters."""
        if tools is not None:
            kwargs["tools"] = tools
        response = self._router.completion(
            model=model,
            messages=messages,
            **kwargs,
        )

        if isinstance(response, ModelResponse):
            _record_llm_usage(response)

        return response

    @traceable(
        run_type="llm",
        name="litellm-acompletion",
    )
    async def acompletion(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> ModelResponse | CustomStreamWrapper:
        """Call a configured model alias without blocking the caller's event loop."""
        if tools is not None:
            kwargs["tools"] = tools

        async def call() -> ModelResponse | CustomStreamWrapper:
            response = await self._router.acompletion(
                model=model,
                messages=messages,
                **kwargs,
            )
            if isinstance(response, ModelResponse):
                _record_llm_usage(response)
            return response

        started = time.perf_counter()
        try:
            return await asyncio.wait_for(call(), timeout=REQUEST_TIMEOUT_S)
        finally:
            elapsed = time.perf_counter() - started
            if elapsed > SLOW_CALL_S:
                logger.warning("slow LLM call: %.1f s (model %s)", elapsed, model)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    client = LLMClient()
    response = client.completion(
        model="fast",
        messages=[{"role": "user", "content": "Reply with exactly: LLM client works."}],
        max_tokens=32,
    )
    print(f"Model: {response.model}")
    print(f"Reply: {response.choices[0].message.content}")
    print(f"Usage: {response.usage}")
