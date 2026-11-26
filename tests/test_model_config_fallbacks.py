"""configs/model.yaml: DeepSeek is the main model (`fast`, `summary`, `reasoning`); Gemini is the fallback."""
import os
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.llm.router import (
    DEFAULT_CONFIG_PATH, available_router_settings, load_model_list,
)

import yaml

KEYS = {"OPENAI_API_KEY": "k-openai", "GEMINI_API_KEY": "k-gemini", "DEEPSEEK_API_KEY": "k-deepseek"}


def routes(env):
    with patch.dict(os.environ, env, clear=False):
        for name in KEYS:
            if name not in env:
                os.environ.pop(name, None)
        models = load_model_list()
        config = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
        return ({m["model_name"] for m in models},
                available_router_settings(config["router_settings"], models)["fallbacks"])


class FallbackProviderTests(unittest.TestCase):
    def test_gemini_is_the_routed_fallback_for_every_alias(self):
        names, fallbacks = routes(KEYS)
        self.assertEqual(fallbacks, [{"fast": ["fast-fallback-gemini"]},
                                     {"summary": ["summary-fallback-gemini"]},
                                     {"reasoning": ["reasoning-fallback-gemini"]},
                                     # The handover model retries on itself only.
                                     {"handover": ["handover-retry"]}])
        self.assertTrue({"fast-fallback-gemini", "summary-fallback-gemini",
                         "reasoning-fallback-gemini"} <= names)

    def test_deepseek_stays_defined_but_is_never_routed_to(self):
        names, fallbacks = routes(KEYS)
        self.assertTrue({"fast-fallback-1", "summary-fallback-1", "reasoning-fallback-1"} <= names)
        targets = {target for route in fallbacks for targets in route.values() for target in targets}
        self.assertFalse(targets & {"fast-fallback-1", "summary-fallback-1", "reasoning-fallback-1"})

    def test_without_a_gemini_key_openai_is_not_routed_for_deepseek_aliases(self):
        _, fallbacks = routes({"OPENAI_API_KEY": "k-openai", "DEEPSEEK_API_KEY": "k-deepseek"})
        self.assertEqual(fallbacks, [{"handover": ["handover-retry"]}])

    def test_with_only_the_deepseek_key_the_system_still_starts_without_fallback(self):
        names, fallbacks = routes({"DEEPSEEK_API_KEY": "k-deepseek"})
        self.assertEqual(fallbacks, [])
        self.assertTrue({"fast", "summary", "reasoning"} <= names)

    def test_primary_aliases_are_deepseek_with_thinking_off(self):
        config = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
        for alias in ("fast", "summary", "reasoning"):
            entry = next(m for m in config["model_list"] if m["model_name"] == alias)
            self.assertTrue(entry["litellm_params"]["model"].startswith("deepseek/"), alias)
            self.assertEqual(entry["litellm_params"]["extra_body"], {"thinking": {"type": "disabled"}}, alias)

    def test_the_router_builds_with_the_real_config(self):
        with patch.dict(os.environ, KEYS, clear=False):
            client = LLMClient()
        self.assertIn("fast-fallback-gemini", {m["model_name"] for m in client._router.model_list})


if __name__ == "__main__":
    unittest.main()


class SchemaCompatibilityTests(unittest.TestCase):
    """DeepSeek rejects response_format=json_schema; the gateway sends JSON mode instead."""

    def client(self):
        with patch.dict(os.environ, KEYS, clear=False):
            return LLMClient()

    def test_json_schema_becomes_json_mode_for_deepseek_with_the_schema_in_the_prompt(self):
        schema = {"type": "object", "properties": {"intent": {"type": "string"}}}
        kwargs = {"response_format": {"type": "json_schema",
                                      "json_schema": {"name": "x", "schema": schema}}}
        messages = self.client()._compatible("fast", [{"role": "user", "content": "hi"}], kwargs)
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        self.assertIn('"intent"', messages[-1]["content"])

    def test_a_schema_already_in_the_prompt_is_not_added_twice(self):
        import json
        schema = {"type": "object"}
        prompt = [{"role": "system", "content": "JSON schema:\n" + json.dumps(schema)}]
        kwargs = {"response_format": {"type": "json_schema", "json_schema": {"schema": schema}}}
        self.assertEqual(self.client()._compatible("fast", prompt, kwargs), prompt)

    def test_an_alias_on_a_schema_capable_provider_is_left_alone(self):
        kwargs = {"response_format": {"type": "json_schema", "json_schema": {"schema": {}}}}
        self.client()._compatible("handover", [], kwargs)
        self.assertEqual(kwargs["response_format"]["type"], "json_schema")
