"""A process-local meter for what the model actually charged for.

The client already reports usage to LangSmith. That is the right place for it in
production and the wrong place for an experiment: an A/B has to state its own cost, from
the same process that produced the traces, without depending on a tracing backend being
configured, reachable, or enabled for that run.

So this records the provider's own numbers -- ``usage.prompt_tokens`` and
``usage.completion_tokens``, not an estimate from a tokenizer -- and prices them with
LiteLLM's table when that table knows the model.

**Cost may legitimately be unknown.** LiteLLM prices a model it has in its map and
declines one it does not. A deployment on a model name LiteLLM has never heard of gets
accurate token counts and no price, and this module says so with ``priced_calls`` rather
than reporting zero, because a zero that means "free" and a zero that means "unknown" are
not the same number.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelUsage:
    """What one model alias cost, as the provider reported it."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cost_usd: float = 0.0
    priced_calls: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "cached_input_tokens": self.cached_input_tokens,
                "estimated_cost_usd": round(self.cost_usd, 6),
                "priced_calls": self.priced_calls}


@dataclass
class UsageMeter:
    """Totals since the last reset, per model and overall."""

    by_model: dict[str, ModelUsage] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, response: Any) -> None:
        """Add one response. Never raises: a meter must not be able to fail a run."""
        try:
            usage = getattr(response, "usage", None)
            if usage is None:
                return
            model = str(getattr(response, "model", None) or "unknown")
            cost, priced = _price(response)
            with self._lock:
                entry = self.by_model.setdefault(model, ModelUsage())
                entry.calls += 1
                entry.input_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                details = getattr(usage, "prompt_tokens_details", None)
                cached = getattr(details, "cached_tokens", None) if details is not None else None
                if cached is None and isinstance(details, dict):
                    cached = details.get("cached_tokens")
                entry.cached_input_tokens += int(cached or 0)
                entry.output_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
                entry.cost_usd += cost
                entry.priced_calls += int(priced)
        except Exception:  # noqa: BLE001 - measurement is never worth a failed turn
            return

    def reset(self) -> None:
        with self._lock:
            self.by_model.clear()

    def snapshot(self) -> dict[str, Any]:
        """Totals as plain data, with the honesty flags the summary needs."""
        with self._lock:
            models = {name: usage.as_dict() for name, usage in self.by_model.items()}
        calls = sum(item["calls"] for item in models.values())
        priced = sum(item["priced_calls"] for item in models.values())
        input_total = sum(item["input_tokens"] for item in models.values())
        cached_total = sum(item["cached_input_tokens"] for item in models.values())
        return {
            "calls": calls,
            "input_tokens": input_total,
            "cached_input_tokens": cached_total,
            "cached_ratio": round(cached_total / input_total, 4) if input_total else 0.0,
            "output_tokens": sum(item["output_tokens"] for item in models.values()),
            # Named "estimated" because that is what it is: LiteLLM's price table
            # applied to the provider's token counts. It is not the amount billed. Free
            # credits, promotional pricing, a negotiated rate or a cached-token discount
            # all make the invoice differ, and nothing in this process can see any of
            # them. Only the token counts here are measurements.
            "estimated_cost_usd": round(
                sum(item["estimated_cost_usd"] for item in models.values()), 6),
            # ``cost_complete`` false means some calls ran on a model LiteLLM cannot
            # price, so even the estimate is a lower bound.
            "priced_calls": priced,
            "cost_complete": calls > 0 and priced == calls,
            "by_model": models,
            # Stated because these are the provider's counts, not ours. Every other token
            # figure in this project is an estimate from a tokenizer; these are not.
            "tokens_source": "provider_usage",
            "cost_source": "litellm_price_table_estimate",
        }


def _price(response: Any) -> tuple[float, bool]:
    """``(cost, was_priced)``. LiteLLM declines models it has no entry for."""
    try:
        from litellm import completion_cost

        cost = completion_cost(completion_response=response)
    except Exception:  # noqa: BLE001 - an unpriced model is a normal outcome
        return 0.0, False
    if cost is None:
        return 0.0, False
    try:
        value = float(cost)
    except (TypeError, ValueError):
        return 0.0, False
    return value, value > 0.0


#: One meter per process. The evaluation runner resets it between configurations, which is
#: the only thing that makes a per-configuration cost meaningful.
METER = UsageMeter()
