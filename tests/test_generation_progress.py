"""Customer cancellation must not be reported as a provider/generation failure."""
import contextlib
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset/generation"))
from generation_progress import GenerationProgress


class ProgressCounterTests(unittest.TestCase):
    def test_stopped_customers_do_not_inflate_failure_count(self):
        with contextlib.redirect_stderr(io.StringIO()):
            progress = GenerationProgress(4, 2, ["C001", "C002", "C003", "C004"])
            progress.stopping()
            progress.finish_customer("C001", [], "stopped")
            progress.finish_customer("C002", [], "stopped")
            self.assertEqual(progress.customer_counts, {"saved": 0, "failed": 0, "stopped": 2})
            progress.finish_customer("C003", [], "failed", "API unavailable")
            progress.finish_customer("C004", ["S004-1"], "saved / failed", "Later session failed")
            self.assertEqual(progress.customer_counts, {"saved": 1, "failed": 2, "stopped": 2})
            self.assertEqual(progress.saved_count, 1)


if __name__ == "__main__":
    unittest.main()
