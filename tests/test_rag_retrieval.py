"""Offline regressions for the isolated retrieval experiment.

These small synthetic vectors test plumbing/cache invariants, not retrieval
quality. The actual E5 evaluation uses the pinned real encoder, never this fake.
"""
from dataclasses import replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicySearch, ingest_policy
from ecommerce_callcenter_agent.rag.embeddings import (E5Encoder, EmbeddingIndex, MAX_TOKENS,
                                                      passage_key, reciprocal_rank_fusion, unit_vectors)
from ecommerce_callcenter_agent.rag.model_encoders import MODELS, offline_model_dir
from tests.test_rag import workspace_directory


class TinyEncoder:
    dimension = 8
    signature = {"model": "test-only-not-real-e5", "revision": "v1", "dimension": 8}

    def __init__(self):
        self.passages = []
        self.calls = 0

    def passage_windows(self, chunk):
        passage_key(chunk)
        self.passages.append((chunk.chunk_id, chunk.title, chunk.content))
        data = chunk.title + "\n" + chunk.content
        windows = [{"text": data[i:i+50]} for i in range(0, len(data), 50)]
        return windows, {"canonical_chunk_id": chunk.chunk_id, "window_count": len(windows),
                         "window_spans": [[i*50, min(len(data), (i+1)*50)] for i in range(len(windows))]}

    def encode_windows(self, windows):
        import numpy as np
        self.calls += 1
        return unit_vectors(np.array([[b+1 for b in hashlib.sha256(w["text"].encode()).digest()[:8]]
                                      for w in windows], dtype=np.float32))

    def encode_query(self, query):
        return self.encode_windows([{"text": "query: " + query}])[0]


@unittest.skipUnless(importlib.util.find_spec("numpy"), "install optional rag-e5 extra for numeric regression tests")
class RetrievalExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = workspace_directory()
        cls.root = cls.directory.__enter__()
        cls.index = cls.root / "index.json"
        cls.manifest = ingest_policy(ROOT / "dataset/btc/policy", cls.index)
        cls.base = PolicySearch(cls.index)

    @classmethod
    def tearDownClass(cls):
        cls.directory.__exit__(None, None, None)

    def backend(self, filename="index.json", encoder=None):
        path = self.root / filename
        if not path.exists():
            path.write_bytes(self.index.read_bytes())
        return EmbeddingIndex(path, self.manifest, encoder=encoder or TinyEncoder())

    def test_linked_remains_lazy_and_does_not_import_dense_dependencies(self):
        engine = PolicySearch(self.index, method="linked")
        with patch.object(engine, "_embeddings", side_effect=AssertionError("Dense backend used by linked")):
            result = engine.search_policy("Thời hạn đổi trả", context=PolicyContext("2026-10-15"))
            engine.prepare_embeddings("Thời hạn đổi trả", context=PolicyContext("2026-10-15"))
        self.assertEqual(result.status, "ok")

    def test_all_methods_share_projected_candidate_pool_and_version_boundaries(self):
        encoder = TinyEncoder()
        backend = self.backend(encoder=encoder)
        for created in ("2026-09-30", "2026-10-01"):
            context = PolicyContext("2026-10-15", order_created_at=created, scope="order")
            pools = []
            for method in ("linked", "e5", "hybrid"):
                engine = PolicySearch(self.index, method=method)
                with patch.object(engine, "_embeddings", return_value=backend):
                    pool = engine.candidate_pool("Thời hạn đổi trả", context=context, access_context=AccessContext(True))
                    pools.append([(c.chunk_id, c.content) for c in pool])
                    result = engine.search_policy("Thời hạn đổi trả", context=context, top_k=100)
                ids = [h.chunk.chunk_id for h in result.items]
                if created < "2026-10-01":
                    self.assertIn("DT-OLD-01", ids)
                    self.assertNotIn("DT-01", ids)
                else:
                    self.assertIn("DT-01", ids)
                    self.assertFalse(any(c.startswith("DT-OLD-") for c in ids))
                self.assertFalse(any(h.chunk.classification == "restricted" for h in result.items))
            self.assertEqual(pools[0], pools[1])
            self.assertEqual(pools[1], pools[2])

    def test_historical_variants_of_same_id_have_distinct_cached_vectors(self):
        engine = PolicySearch(self.index)
        old = engine.candidate_pool("Bảo hành Karofi", context=PolicyContext("2026-10-15", order_created_at="2026-07-31"))
        new = engine.candidate_pool("Bảo hành Karofi", context=PolicyContext("2026-10-15", order_created_at="2026-08-01"))
        old = next(c for c in old if c.chunk_id == "BH-01")
        new = next(c for c in new if c.chunk_id == "BH-01")
        encoder = TinyEncoder()
        backend = self.backend("historical.json", encoder)
        backend.prepare([old, new])
        self.assertNotEqual(passage_key(old), passage_key(new))
        self.assertIn("**24 tháng** (thân máy)", old.content)
        self.assertIn("**36 tháng** (thân máy)", new.content)
        self.assertNotEqual(backend.entries[passage_key(old)]["rows"], backend.entries[passage_key(new)]["rows"])

    def test_restricted_raw_text_is_never_encoded_and_never_returned_publicly(self):
        encoder = TinyEncoder()
        backend = self.backend("restricted.json", encoder)
        for method in ("e5", "hybrid"):
            engine = PolicySearch(self.index, method=method)
            with patch.object(engine, "_embeddings", return_value=backend):
                result = engine.search_policy("Giá nhập tham khảo", context=PolicyContext("2026-10-15"),
                                              access_context=AccessContext(audit_evidence=True), top_k=100)
            self.assertEqual(result.status, "restricted")
            self.assertIn("NB-01", result.evidence_ids)
            self.assertNotIn("NB-01", [h.chunk.chunk_id for h in result.items])
            default = engine.candidate_pool("Giá nhập", context=PolicyContext("2026-10-15"))
            self.assertFalse(any(c.classification == "restricted" for c in default))
        text = json.dumps(encoder.passages, ensure_ascii=False)
        for value in ("3.650.000", "TNHH Không Khí Sạch", "200 máy", "gia dụng 90%"):
            self.assertNotIn(value, text)
        internal = next(c for c in self.base.chunks if c.chunk_id == "NB-01")
        with self.assertRaises(ValueError):
            backend.prepare([replace(internal, content="unauthorized raw restricted content")])

    def test_no_result_and_missing_context_do_not_invoke_e5(self):
        for method in ("linked", "e5", "hybrid"):
            engine = PolicySearch(self.index, method=method)
            with patch.object(engine, "_embeddings", side_effect=AssertionError("Model should not be invoked")):
                result = engine.search_policy("zzzxxyyqq", context=PolicyContext("2026-10-15"))
                self.assertEqual(result.status, "no_result")
                missing = engine.search_policy("Đơn này đổi trả bao lâu?", context=PolicyContext("2026-10-15", scope="order"))
                self.assertEqual(missing.status, "needs_context")
                self.assertEqual(missing.items, [])

    def test_persistent_cache_reuses_vectors_without_encoding_passages_again(self):
        chunk = next(c for c in self.base.chunks if c.chunk_id == "DT-01")
        first = self.backend("reuse.json")
        first.prepare([chunk])
        second_encoder = TinyEncoder()
        second = self.backend("reuse.json", second_encoder)
        self.assertTrue(second.loaded_from_cache)
        second.prepare([chunk])
        self.assertEqual(second_encoder.calls, 0)
        self.assertEqual(second_encoder.passages, [])
        self.assertEqual(first.rank("đổi trả", [chunk])[0][0].chunk_id, "DT-01")

    def test_cache_invalidates_on_actual_index_hash_corpus_hash_and_model_revision(self):
        path = self.root / "invalidation.json"
        path.write_bytes(self.index.read_bytes())
        first = EmbeddingIndex(path, self.manifest, encoder=TinyEncoder())
        chunk = next(c for c in self.base.chunks if c.chunk_id == "DT-01")
        first.prepare([chunk])
        data = json.loads(path.read_text(encoding="utf-8"))
        data["chunks"] = [c for c in data["chunks"] if c["chunk_id"] != "DT-01"]
        data["manifest"]["chunk_count"] -= 1
        path.write_text(json.dumps(data), encoding="utf-8")
        changed = EmbeddingIndex(path, self.manifest, encoder=TinyEncoder())
        self.assertNotEqual(changed.cache_key, first.cache_key)
        self.assertFalse(changed.loaded_from_cache)
        self.assertEqual(changed.entries, {})
        corpus = EmbeddingIndex(path, dict(self.manifest, corpus_sha256="different"), encoder=TinyEncoder())
        self.assertNotEqual(corpus.cache_key, changed.cache_key)
        encoder = TinyEncoder()
        encoder.signature = dict(encoder.signature, revision="v2")
        model = EmbeddingIndex(path, self.manifest, encoder=encoder)
        self.assertNotEqual(model.cache_key, changed.cache_key)

    def test_portable_cache_signature_ignores_host_library_build_tag(self):
        chunk = next(c for c in self.base.chunks if c.chunk_id == "DT-01")
        first_encoder = TinyEncoder()
        first_encoder.cache_signature = {"model": "test-model", "revision": "v1", "abi": 1}
        first = self.backend("portable.json", first_encoder)
        first.prepare([chunk])

        second_encoder = TinyEncoder()
        second_encoder.signature = dict(second_encoder.signature, torch="2.6.0+cpu", host="windows")
        second_encoder.cache_signature = {"model": "test-model", "revision": "v1", "abi": 1}
        second = self.backend("portable.json", second_encoder)
        self.assertTrue(second.loaded_from_cache)
        second.prepare([chunk])
        self.assertEqual(second_encoder.calls, 0)

    def test_offline_model_resolution_requires_matching_manifest_and_local_config(self):
        root = self.root / "models-offline"
        name = "jina-v3"
        package = root / name
        model = package / "model"
        model.mkdir(parents=True)
        (model / "config.json").write_text("{}", encoding="utf-8")
        manifest = {"model_id": MODELS[name]["id"], "revision": MODELS[name]["revision"]}
        (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(offline_model_dir(name, root), model)

        manifest["revision"] = "different"
        (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match pinned"):
            offline_model_dir(name, root)

    def test_corrupt_cache_is_rebuilt_without_pickle(self):
        chunk = next(c for c in self.base.chunks if c.chunk_id == "DT-01")
        backend = self.backend("corrupt.json")
        backend.prepare([chunk])
        backend.path.write_bytes(b"not an npz")
        rebuilt = self.backend("corrupt.json")
        self.assertTrue(rebuilt.rebuilt_corrupt_cache)
        self.assertFalse(rebuilt.loaded_from_cache)
        rebuilt.prepare([chunk])
        self.assertTrue(self.backend("corrupt.json").loaded_from_cache)

    def test_multi_window_scores_collapse_to_one_original_chunk_id(self):
        long = replace(self.base.chunks[0], chunk_id="TEST-01", content="public long passage " * 100)
        backend = self.backend("windows.json")
        ranked = backend.rank("long passage", [long])
        self.assertEqual([c.chunk_id for c, _ in ranked], ["TEST-01"])
        self.assertGreater(backend.entries[passage_key(long)]["window_count"], 1)
        self.assertEqual(backend.entries[passage_key(long)]["canonical_chunk_id"], "TEST-01")

    def test_e5_token_windows_cover_tail_and_keep_prefix_and_canonical_id(self):
        class Tokenizer:
            def encode(self, text, **kwargs):
                return list(map(ord, text))
            def num_special_tokens_to_add(self, **kwargs):
                return 2
            def build_inputs_with_special_tokens(self, ids):
                return [1, *ids, 2]
            def __call__(self, text, **kwargs):
                self.query_text = text
                self.query_options = kwargs
                ids = list(map(ord, text))[:kwargs["max_length"]-2]
                return {"input_ids": [1, *ids, 2], "attention_mask": [1]*(len(ids)+2)}
        encoder = object.__new__(E5Encoder)
        encoder.tokenizer = Tokenizer()
        long = replace(self.base.chunks[0], chunk_id="TEST-02", title="Table", content="x" * 1600 + "TAIL")
        windows, metadata = encoder.passage_windows(long)
        self.assertEqual(metadata["canonical_chunk_id"], "TEST-02")
        self.assertEqual(metadata["window_spans"][-1][1], len(long.content))
        for window in windows:
            self.assertLessEqual(len(window["input_ids"]), MAX_TOKENS)
            self.assertTrue("".join(map(chr, window["input_ids"][1:-1])).startswith("passage: Table\n"))
        for previous, current in zip(metadata["window_spans"], metadata["window_spans"][1:]):
            self.assertLess(current[0], previous[1])
        self.assertIn("TAIL", "".join(map(chr, windows[-1]["input_ids"][1:-1])))
        import numpy as np
        encoder.encode_windows = lambda records: unit_vectors(np.ones((len(records), 8)))
        encoder.encode_query("z" * 1000)
        self.assertTrue(encoder.tokenizer.query_text.startswith("query: "))
        self.assertEqual(encoder.tokenizer.query_options["max_length"], 512)
        self.assertTrue(encoder.tokenizer.query_options["truncation"])

    def test_rrf_k60_is_deterministic_deduplicates_and_uses_rank_not_score(self):
        first, second = sorted(self.base.chunks[:2], key=lambda c: c.chunk_id)
        a, b = [(first, 9000), (second, .0001)], [(second, -20), (first, -500)]
        fused = reciprocal_rank_fusion([a, b], k=60)
        self.assertEqual([c.chunk_id for c, _ in fused], [first.chunk_id, second.chunk_id])
        self.assertAlmostEqual(fused[0][1], 1/61 + 1/62)
        self.assertEqual(fused, reciprocal_rank_fusion([b, a], k=60))
        self.assertEqual(fused, reciprocal_rank_fusion([[a[0], a[0], a[1]], b], k=60))
        self.assertEqual(reciprocal_rank_fusion([[], []]), [])


@unittest.skipUnless(os.environ.get("RAG_E5_INTEGRATION_INDEX"),
                     "set RAG_E5_INTEGRATION_INDEX to run real pinned-E5 regressions")
class RealE5RegressionTests(unittest.TestCase):
    """Run separately from timed evaluation, with real cached E5 weights."""
    @classmethod
    def setUpClass(cls):
        cls.index = Path(os.environ["RAG_E5_INTEGRATION_INDEX"])
        cls.dense = PolicySearch(cls.index, method="e5")
        cls.context = PolicyContext("2026-10-15")
        cls.dense.prepare_embeddings("Thời hạn đổi trả", context=cls.context, access_context=AccessContext(True))
        cls.backend = cls.dense._embeddings()

    def test_real_model_filters_new_old_and_missing_order_dates(self):
        for method in ("linked", "e5", "hybrid"):
            engine = PolicySearch(self.index, method=method)
            engine._embedding_index = self.backend
            for day, expected, forbidden in (("2026-09-30", "DT-OLD-01", "DT-01"),
                                              ("2026-10-01", "DT-01", "DT-OLD-01")):
                result = engine.search_policy("Thời hạn đổi trả", context=PolicyContext(
                    "2026-10-15", order_created_at=day, scope="order"), top_k=100)
                ids = [hit.chunk.chunk_id for hit in result.items]
                self.assertIn(expected, ids)
                self.assertNotIn(forbidden, ids)
                self.assertEqual(len(ids), len(set(ids)))
            missing = engine.search_policy("Đơn này đổi trả bao lâu?", context=PolicyContext("2026-10-15", scope="order"))
            self.assertEqual(missing.status, "needs_context")

    def test_real_model_canonical_mapping_windows_normalization_and_no_result(self):
        import numpy as np
        chunk = next(c for c in self.dense.chunks if c.chunk_id == "SP-AIR-01")
        # BTC's real chunks currently fit 512 tokens. Exercise overflow with a
        # public-only long variant, without adding it to the benchmark cache.
        long = replace(chunk, content=(chunk.content + "\n") * 4)
        windows, metadata = self.backend.encoder.passage_windows(long)
        self.assertGreater(len(windows), 1)
        self.assertTrue(all(len(w["input_ids"]) <= 512 for w in windows))
        self.assertEqual(metadata["window_spans"][-1][1], metadata["body_tokens"])
        self.assertEqual(metadata["canonical_chunk_id"], "SP-AIR-01")
        vectors = self.backend.encoder.encode_windows(windows)
        self.assertTrue(np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4))
        self.assertEqual([c.chunk_id for c, _ in self.backend.rank("CADR máy lọc không khí", [chunk])], ["SP-AIR-01"])
        self.assertTrue(np.allclose(np.linalg.norm(self.backend.vectors, axis=1), 1, atol=1e-4))
        self.assertEqual(self.dense.search_policy("zzzxxyyqq", context=self.context).status, "no_result")

    def test_real_model_public_projection_and_audit_separation(self):
        canonical = {c.chunk_id for c in self.dense.chunks}
        self.assertEqual(len(canonical), 99)
        for query in ("Giá nhập tham khảo", "Nhà cung cấp", "Lịch hàng về Xiaomi 4 Pro"):
            result = self.dense.search_policy(query, context=self.context,
                                              access_context=AccessContext(True), top_k=100)
            self.assertTrue(set(result.evidence_ids) <= canonical)
            self.assertTrue({h.chunk.chunk_id for h in result.items} <= canonical)
            self.assertFalse(any(h.chunk.classification == "restricted" for h in result.items))
            text = "\n".join(h.chunk.content for h in result.items)
            for forbidden in ("3.650.000", "TNHH Không Khí Sạch", "200 máy", "gia dụng 90%"):
                self.assertNotIn(forbidden, text)

    def test_real_model_persistent_cache_and_invalidation(self):
        import numpy as np
        with workspace_directory() as directory:
            path = directory / "index.json"
            path.write_bytes(self.index.read_bytes())
            first = EmbeddingIndex(path, self.dense.manifest, encoder=self.backend.encoder)
            chunk = next(c for c in self.dense.chunks if c.chunk_id == "DT-01")
            first.prepare([chunk])
            loaded = EmbeddingIndex(path, self.dense.manifest, encoder=self.backend.encoder)
            self.assertTrue(loaded.loaded_from_cache)
            self.assertTrue(np.array_equal(first.vectors, loaded.vectors))
            path.write_bytes(path.read_bytes() + b"\n")
            invalidated = EmbeddingIndex(path, self.dense.manifest, encoder=self.backend.encoder)
            self.assertNotEqual(invalidated.cache_key, first.cache_key)
            self.assertFalse(invalidated.loaded_from_cache)


if __name__ == "__main__":
    unittest.main()
