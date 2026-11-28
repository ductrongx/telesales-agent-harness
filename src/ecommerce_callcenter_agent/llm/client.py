"""Single gateway for model calls through the configured LiteLLM Router."""
from __future__ import annotations

import asyncio
import json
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

#: Per attempt, enforced here. configs/model.yaml already says ``timeout: 30``, but requests
#: have waited 87 s, and once 19 minutes, on a body read the provider layer never timed out,
#: so the limit has to hold even when that layer ignores its own. Well under the turn's own
#: limit, so an attempt that stalls still leaves time for the fallback deployment: an
#: ordinary call answers in under 5 s, and one past this is a stall, not a slow answer.
ATTEMPT_TIMEOUT_S = 12.0


async def hard_timeout(awaitable, timeout: float):
    """``await awaitable``, but give up at ``timeout`` seconds -- exactly then.

    ``asyncio.wait_for`` cancels at the deadline and then waits for the cancelled call to
    finish, and a provider call cancelled mid-read has taken 15 s more to do that (a 12 s
    limit returned after 26.8 s). Here the cancelled call finishes on its own, unwatched.
    """
    task = asyncio.ensure_future(awaitable)
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout)
    except asyncio.CancelledError:
        task.cancel()
        raise
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never "never retrieved"
    raise TimeoutError(f"no answer within {timeout:.1f} s")


#: A call this slow is logged, so a slow model is seen before it is a timeout.
SLOW_CALL_S = 8.0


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

#: Routers by the exact configuration they were built from. A LiteLLM Router registers
#: itself in litellm's global callback lists when built, so a discarded one is never freed
#: (with its HTTP clients), and past 100 litellm refuses to register more. An evaluation
#: builds an LLMClient per scenario, so each one must reuse the Router, not build its own.
#: A Router keeps provider health (cooldowns), never conversation, so sharing it is safe.
_ROUTERS: dict[str, Router] = {}


def _shared_router(model_list: list[dict[str, Any]], settings: dict[str, Any]) -> Router:
    key = json.dumps([model_list, settings], sort_keys=True, default=str)
    router = _ROUTERS.get(key)
    if router is None:
        router = _ROUTERS[key] = Router(model_list=model_list, **settings)
    return router


class LLMClient:
    """Reuse one Router for synchronous and asynchronous model requests.

    Messages use OpenAI's role/content/tool_calls format. Responses, streaming
    iterators, and provider exceptions are returned unchanged by this gateway.
    Deployments whose API key variable is unset are skipped (with their fallback
    routes); at least one key must be set before constructing the client.
    """

    def __init__(self, config_path: str | Path = DEFAULT_CONFIG_PATH, *,
                 attempt_timeout: float = ATTEMPT_TIMEOUT_S) -> None:
        import math

        if not math.isfinite(attempt_timeout) or attempt_timeout <= 0:
            raise ValueError("attempt_timeout must be finite and positive")
        self._attempt_timeout = attempt_timeout
        with Path(config_path).open(encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
        model_list = load_model_list(config_path)
        # Aliases whose first deployment cannot take a JSON *schema*: DeepSeek answers
        # ``response_format={"type": "json_schema"}`` with a 400 ("This response_format type
        # is unavailable now"), which the router then treats as a failure and sends every
        # extraction to the fallback provider -- silently, so runs measured as DeepSeek
        # were a third another model.
        self._schema_unsupported = {
            deployment["model_name"] for deployment in model_list
            if str(deployment["litellm_params"].get("model", "")).startswith("deepseek/")}
        #: Aliases served by OpenAI, which routes requests sharing a ``prompt_cache_key`` to
        #: the same cache. Other providers cache by prefix alone.
        self._keyed_cache = {
            deployment["model_name"] for deployment in model_list
            if str(deployment["litellm_params"].get("model", "")).startswith("openai/")}
        settings = available_router_settings(config.get("router_settings", {}), model_list)
        self._router = _shared_router(model_list, settings)
        #: The deployment an alias falls back to when an attempt stalls. The router's own
        #: fallback only runs on an error it sees; a stall cut by our timeout cancels it.
        self._stall_fallback = {alias: targets[0] for route in settings.get("fallbacks", [])
                                for alias, targets in route.items() if targets}
        self.attempted_aliases: list[str] = []
    def _compatible(self, model: str, messages: list[dict[str, Any]],
                    kwargs: dict[str, Any]) -> list[dict[str, Any]]:
        """Downgrade a JSON-schema request to JSON mode for a provider without schemas.

        The schema still reaches the model: if no message already carries it, it is added
        as a system message. Every caller validates the JSON it gets back, as it must for
        any provider. Returns the messages to send (``kwargs`` is updated in place).
        """
        response_format = kwargs.get("response_format")
        if (model not in getattr(self, "_schema_unsupported", ()) or not isinstance(response_format, dict)
                or response_format.get("type") != "json_schema"):
            return messages
        kwargs["response_format"] = {"type": "json_object"}
        schema = (response_format.get("json_schema") or {}).get("schema")
        if schema is None:
            return messages
        text = json.dumps(schema, ensure_ascii=False)
        if any(isinstance(m.get("content"), str) and text in m["content"] for m in messages):
            return messages
        return [*messages, {"role": "system",
                            "content": "Trả về đúng một object JSON theo schema sau:\n" + text}]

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
        messages = self._compatible(model, messages, kwargs)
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
        cache_key = kwargs.pop("cache_key", None)
        original = dict(kwargs)

        async def call(alias: str) -> ModelResponse | CustomStreamWrapper:
            self.attempted_aliases.append(alias)
            options = dict(original)
            if cache_key and alias in getattr(self, "_keyed_cache", ()):
                # One key per conversation keeps its requests on one cache. A fallback to a
                # provider without the parameter drops it rather than failing.
                options.update(prompt_cache_key=cache_key, drop_params=True)
            sent = self._compatible(alias, messages, options)
            began = time.perf_counter()
            try:
                response = await self._router.acompletion(model=alias, messages=sent, **options)
            finally:
                elapsed = time.perf_counter() - began
                if elapsed > SLOW_CALL_S:
                    logger.warning("slow LLM call: %.1f s (model %s)", elapsed, alias)
            if isinstance(response, ModelResponse):
                _record_llm_usage(response)
                # A streamed call is timed by the stream's consumer, which sees its end.
                from ecommerce_callcenter_agent.agent import timeline

                timeline.record("llm", began=began, stream=False,
                                purpose="extract" if options.get("response_format") else "model",
                                tool_calls=bool(getattr(response.choices[0].message,
                                                        "tool_calls", None)),
                                **timeline.usage_fields(response))
            return response

        timeout = getattr(self, "_attempt_timeout", ATTEMPT_TIMEOUT_S)
        alias = model
        attempted = {alias}
        while True:
            try:
                return await hard_timeout(call(alias), timeout)
            except TimeoutError:
                fallback = getattr(self, "_stall_fallback", {}).get(alias)
                if fallback is None or fallback in attempted:
                    raise
                logger.warning("LLM call on %s stalled past %.0f s; retrying on %s",
                               alias, timeout, fallback)
                alias = fallback
                attempted.add(alias)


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
