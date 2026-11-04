"""CLI regressions: dates/public permissions and experimental backend selection."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "experiments/kaggle_bge_m3"))
import query_policy
from ecommerce_callcenter_agent.rag import PolicyContext, ingest_policy
from tests.test_rag import workspace_directory


class QueryPolicyTests(unittest.TestCase):
    def test_linked_uses_old_order_and_public_projection(self):
        with workspace_directory() as root:
            index = root / "index.json"
            ingest_policy(ROOT / "dataset/btc/policy", index)
            search = query_policy.build_search(index, "linked")
            context = PolicyContext("2026-10-15", order_created_at="2026-09-20")
            result = search.search_policy("thời hạn đổi trả", context=context)
            self.assertEqual(result.status, "ok")
            self.assertTrue(any(h.chunk.chunk_id.startswith("DT-OLD-") for h in result.items))
            self.assertTrue(all(h.chunk.classification != "restricted" for h in result.items))
            self.assertEqual(result.evidence_ids, [])
            self.assertIsNone(search._embedding_index)

    def test_unknown_query_keeps_no_result(self):
        with workspace_directory() as root:
            index = root / "index.json"
            ingest_policy(ROOT / "dataset/btc/policy", index)
            result = query_policy.build_search(index, "linked").search_policy(
                "zzzxxyy987", context=PolicyContext("2026-10-15"))
            self.assertEqual(result.status, "no_result")

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "requires optional retrieval dependencies")
    def test_bge_flags_inject_bge_encoder_instead_of_loading_e5(self):
        from tests.test_rag_retrieval import TinyEncoder
        with workspace_directory() as root:
            index = root / "index.json"
            ingest_policy(ROOT / "dataset/btc/policy", index)
            for requested, mapped in (("bge", "e5"), ("bge-hybrid", "hybrid")):
                encoder = TinyEncoder()
                with patch("bge_encoder.BGEEncoder", return_value=encoder) as factory:
                    search = query_policy.build_search(index, requested)
                factory.assert_called_once()
                self.assertEqual(search.method, mapped)
                self.assertIs(search._embeddings().encoder, encoder)
                result = search.search_policy("thời hạn đổi trả", context=PolicyContext("2026-10-15"))
                self.assertEqual(result.status, "ok")
                self.assertTrue(all(h.chunk.classification != "restricted" for h in result.items))


if __name__ == "__main__":
    unittest.main()
