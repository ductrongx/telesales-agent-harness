"""Single gateway for model calls through the configured LiteLLM Router."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from litellm import CustomStreamWrapper, ModelResponse, Router

from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH, load_model_list


class LLMClient:
    """Reuse one Router for synchronous and asynchronous model requests.

    Messages use OpenAI's role/content/tool_calls format. Responses, streaming
    iterators, and provider exceptions are returned unchanged by this gateway.
    API key environment variables must be set before constructing the client.
    """

    def __init__(self, config_path: str | Path = DEFAULT_CONFIG_PATH) -> None:
        with Path(config_path).open(encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
        self._router = Router(
            model_list=load_model_list(config_path),
            **config.get("router_settings", {}),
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
        return self._router.completion(model=model, messages=messages, **kwargs)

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
        return await self._router.acompletion(model=model, messages=messages, **kwargs)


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
