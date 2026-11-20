"""Loading a procedure the agent may follow, and refusing anything else.

A skill is a document, so it is the one input to a benchmark that can change without
any code changing. Two things follow. It has to be pinned by content, or a Post-SKILL
result cannot say which text produced it. And it has to be loaded from a place no
caller can write to, because a procedure the model follows would otherwise be
something a customer could compose.

Broken skills raise rather than being skipped. Skipping would leave the agent on its
old behaviour while the trace reported a skill as available, which is the kind of gap
that makes an A/B uninterpretable.
"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ecommerce_callcenter_agent.skills import registry

GOOD = """---
name: order-completion
description: >
  Use when the customer has decided to order or to change an order.
---

# Order completion

1. Do the thing.
"""


class LoadTests(unittest.TestCase):
    def test_the_real_skill_loads(self):
        skills = registry.load()

        self.assertIn("order-completion", skills)
        self.assertTrue(skills["order-completion"].body.strip())

    def test_the_description_is_collapsed_to_one_line(self):
        """A folded YAML block is still a single sentence to whoever reads it."""
        skill = registry.load()["order-completion"]

        self.assertNotIn("\n", skill.description)

    def test_the_version_is_the_content(self):
        skill = registry.load()["order-completion"]

        self.assertEqual(len(skill.version), 12)
        self.assertTrue(skill.digest.startswith(skill.version))

    def test_a_changed_body_changes_the_version(self):
        """So "which procedure ran" is never a judgement call."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "order-completion").mkdir()
            path = root / "order-completion" / "SKILL.md"
            path.write_text(GOOD, encoding="utf-8")
            first = registry.load(root)["order-completion"].version
            path.write_text(GOOD + "\n2. Do another thing.\n", encoding="utf-8")
            second = registry.load(root)["order-completion"].version

        self.assertNotEqual(first, second)


class RefusalTests(unittest.TestCase):
    """What must not be loaded, each for its own reason."""

    def _load(self, text, *, name="order-completion"):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / name).mkdir()
            (root / name / "SKILL.md").write_text(text, encoding="utf-8")
            return registry.load(root)

    def test_a_file_without_frontmatter_is_refused(self):
        with self.assertRaises(registry.SkillError):
            self._load("# Just a heading\n")

    def test_a_missing_name_is_refused(self):
        with self.assertRaises(registry.SkillError):
            self._load("---\ndescription: something\n---\n\nbody\n")

    def test_a_missing_description_is_refused(self):
        with self.assertRaises(registry.SkillError):
            self._load("---\nname: order-completion\n---\n\nbody\n")

    def test_a_name_that_disagrees_with_its_directory_is_refused(self):
        """Otherwise one folder could serve a procedure under another one's name."""
        with self.assertRaises(registry.SkillError) as caught:
            self._load("---\nname: something-else\ndescription: x\n---\n\nbody\n")

        self.assertIn("order-completion", str(caught.exception))

    def test_an_empty_body_is_refused(self):
        with self.assertRaises(registry.SkillError):
            self._load("---\nname: order-completion\ndescription: x\n---\n\n   \n")

    def test_a_body_over_the_limit_is_refused(self):
        """A procedure that costs more than the brief is a mistake, not a feature."""
        bulk = "x" * (registry.MAX_BODY_CHARS + 1)
        with self.assertRaises(registry.SkillError):
            self._load(f"---\nname: order-completion\ndescription: x\n---\n\n{bulk}\n")

    def test_a_directory_not_on_the_allowlist_is_not_loaded(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "anything-goes").mkdir()
            (root / "anything-goes" / "SKILL.md").write_text(GOOD, encoding="utf-8")

            self.assertEqual(registry.load(root), {})

    def test_the_allowlist_is_explicit_rather_than_a_glob(self):
        """"Every folder here is a procedure the agent may follow" is too wide a claim."""
        self.assertEqual(registry.ALLOWED, (
            "after-sales-support", "callback-scheduling", "handoff", "needs-discovery",
            "objection-handling", "order-completion", "price-change", "product-advice",
            "returning-opening"))


class CacheTests(unittest.TestCase):
    def test_the_runtime_parses_once(self):
        """Re-reading per turn would let a mid-run edit change the procedure while the
        manifest still named the old digest."""
        from ecommerce_callcenter_agent.skills import runtime

        runtime._cache = None
        with patch.object(registry, "load", wraps=registry.load) as loader:
            runtime.skills()
            runtime.skills()

        self.assertEqual(loader.call_count, 1)
        runtime._cache = None


if __name__ == "__main__":
    unittest.main()
