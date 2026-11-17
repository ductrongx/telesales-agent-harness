"""configs/model.yaml: Gemini is the fallback; DeepSeek stays defined but is not routed."""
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
                                     {"reasoning": ["reasoning-fallback-gemini"]}])
        self.assertTrue({"fast-fallback-gemini", "summary-fallback-gemini",
                         "reasoning-fallback-gemini"} <= names)

    def test_deepseek_stays_defined_but_is_never_routed_to(self):
        names, fallbacks = routes(KEYS)
        self.assertTrue({"fast-fallback-1", "summary-fallback-1", "reasoning-fallback-1"} <= names)
        targets = {target for route in fallbacks for targets in route.values() for target in targets}
        self.assertFalse(targets & {"fast-fallback-1", "summary-fallback-1", "reasoning-fallback-1"})

    def test_without_a_gemini_key_there_is_no_fallback_even_if_deepseek_has_one(self):
        _, fallbacks = routes({"OPENAI_API_KEY": "k-openai", "DEEPSEEK_API_KEY": "k-deepseek"})
        self.assertEqual(fallbacks, [])

    def test_without_any_fallback_key_the_system_still_starts(self):
        names, fallbacks = routes({"OPENAI_API_KEY": "k-openai"})
        self.assertEqual(fallbacks, [])
        self.assertIn("fast", names)

    def test_the_router_builds_with_the_real_config(self):
        with patch.dict(os.environ, KEYS, clear=False):
            client = LLMClient()
        self.assertIn("fast-fallback-gemini", {m["model_name"] for m in client._router.model_list})


if __name__ == "__main__":
    unittest.main()
