"""CI gate: runtime code must not contain held-out test material.

A SKU, order id, promotion code or customer sentence from ``dataset/btc/test_set`` in
``src/`` means a rule was written for a test rather than for customers. The generated dev
and holdout sets are protected the same way, so tuning on them cannot leak either.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_test_leak", ROOT / "scripts" / "dev" / "check_test_leak.py")
check_test_leak = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_test_leak)


class NoTestLeakTests(unittest.TestCase):
    def test_src_contains_no_test_set_identifier_or_sentence(self):
        dirs = [ROOT / "dataset" / "btc" / "test_set"]
        generated = ROOT / "dataset" / "generated" / "test_set"
        if generated.exists():
            dirs.append(generated)
        identifiers, sentences = check_test_leak.collect(dirs)
        self.assertTrue(identifiers and sentences, "test set not found; the gate would pass vacuously")
        hits = check_test_leak.scan(ROOT / "src", identifiers, sentences)
        self.assertEqual(hits, [], "test-set material found in src/: " + repr(hits[:10]))


if __name__ == "__main__":
    unittest.main()
