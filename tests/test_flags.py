"""The v2 switches: defaults are the v1 behaviour, and an A/B run sets them per process."""
import os
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.agent import flags

_NAMES = ("SUDO_REWRITE_POLICY", "SUDO_PREFETCH", "SUDO_EXTRACT_CONCURRENT", "API_WARMUP")


def env(**values):
    cleared = {name: value for name, value in os.environ.items() if name not in _NAMES}
    return patch.dict(os.environ, {**cleared, **values}, clear=True)


class FlagTests(unittest.TestCase):
    def test_defaults_are_the_old_behaviour(self):
        with env():
            self.assertEqual(flags.rewrite_policy(), "all")
            self.assertFalse(flags.prefetch_enabled())
            self.assertFalse(flags.extract_concurrent())
            self.assertTrue(flags.api_warmup_enabled())

    def test_a_flag_set_in_the_environment_is_read_when_used(self):
        with env(SUDO_REWRITE_POLICY="critical", SUDO_PREFETCH="1",
                 SUDO_EXTRACT_CONCURRENT="true", API_WARMUP="0"):
            self.assertEqual(flags.rewrite_policy(), "critical")
            self.assertTrue(flags.prefetch_enabled())
            self.assertTrue(flags.extract_concurrent())
            self.assertFalse(flags.api_warmup_enabled())

    def test_an_unknown_rewrite_policy_means_all(self):
        with env(SUDO_REWRITE_POLICY="sometimes"):
            self.assertEqual(flags.rewrite_policy(), "all")

    def test_values_are_case_and_space_tolerant(self):
        with env(SUDO_REWRITE_POLICY=" CRITICAL ", SUDO_PREFETCH=" On "):
            self.assertEqual(flags.rewrite_policy(), "critical")
            self.assertTrue(flags.prefetch_enabled())


if __name__ == "__main__":
    unittest.main()
