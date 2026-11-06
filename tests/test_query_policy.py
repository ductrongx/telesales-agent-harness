"""CLI regressions for the legacy Linked policy search."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import query_policy
from ecommerce_callcenter_agent.rag import PolicyContext, ingest_policy
from tests.test_rag import workspace_directory


class QueryPolicyTests(unittest.TestCase):
    def test_linked_uses_old_order_and_public_projection(self):
        with workspace_directory() as root:
            index = root / "index.json"
            ingest_policy(ROOT / "dataset/btc/policy", index)
            search = query_policy.build_search(index)
            context = PolicyContext("2026-10-15", order_created_at="2026-09-20")
            result = search.search_policy("thoi han doi tra", context=context)
            self.assertEqual(result.status, "ok")
            self.assertTrue(any(hit.chunk.chunk_id.startswith("DT-OLD-") for hit in result.items))
            self.assertTrue(all(hit.chunk.classification != "restricted" for hit in result.items))
            self.assertEqual(result.evidence_ids, [])
            self.assertIsNone(search._embedding_index)

    def test_unknown_query_keeps_no_result(self):
        with workspace_directory() as root:
            index = root / "index.json"
            ingest_policy(ROOT / "dataset/btc/policy", index)
            result = query_policy.build_search(index).search_policy(
                "zzzxxyy987", context=PolicyContext("2026-10-15"))
            self.assertEqual(result.status, "no_result")


if __name__ == "__main__":
    unittest.main()
