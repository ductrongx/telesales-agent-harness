"""Offline plumbing tests; synthetic vectors are NEVER benchmark results."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments/kaggle_bge_m3"))
from bge_encoder import BGEEncoder, windows
import run_benchmark as benchmark
from prepare_bundle import prepare
from verify_outputs import verify
from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicySearch, ingest_policy
from ecommerce_callcenter_agent.rag.embeddings import EmbeddingIndex, reciprocal_rank_fusion
from tests.test_rag import workspace_directory
from tests.test_rag_retrieval import TinyEncoder


class Tokenizer:
    def encode(self, text, **kwargs):
        return list(text.encode("utf-8"))

    def num_special_tokens_to_add(self, *args):
        return 2

    def build_inputs_with_special_tokens(self, ids):
        return [0]+ids+[2]


class SyntheticEncoder(TinyEncoder):
    def __init__(self, *args, **kwargs):
        super().__init__()
        self.signature = dict(self.signature, benchmark_test_only=True)
        self.query_encoding_ms, self.encoding_ms = [], []

    def encode_windows(self, records):
        value = super().encode_windows(records)
        self.encoding_ms.append(0.0)
        return value

    def encode_query(self, query):
        value = super().encode_query(query)
        self.query_encoding_ms.append(0.0)
        return value

    def runtime(self):
        return {"test_only": True}


class KaggleBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = workspace_directory()
        cls.directory = cls.workspace.__enter__()
        cls.index = cls.directory / "index.json"
        ingest_policy(ROOT / "dataset/btc/policy", cls.index)
        cls.base = PolicySearch(cls.index)

    @classmethod
    def tearDownClass(cls):
        cls.workspace.__exit__(None, None, None)

    def test_windows_cover_tail_and_preserve_id(self):
        chunk = replace(self.base.chunks[0], title="title", content="public evidence "*1000)
        records, metadata = windows(Tokenizer(), chunk, max_tokens=256, overlap=32)
        self.assertGreater(len(records), 1)
        self.assertEqual(metadata["canonical_chunk_id"], chunk.chunk_id)
        spans = metadata["window_spans"]
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(chunk.content.encode()))
        self.assertTrue(all(a[1] >= b[0] for a, b in zip(spans, spans[1:])))
        self.assertTrue(all(len(r["input_ids"]) <= 256 for r in records))

    def test_raw_restricted_rejected_before_tokenization(self):
        chunk = replace(self.base.chunks[0], classification="restricted", content="secret")
        with self.assertRaises(ValueError):
            windows(None, chunk)

    def test_pool_version_and_permissions_unchanged(self):
        with workspace_directory() as root:
            index = root / "index.json"
            index.write_bytes(self.index.read_bytes())
            backend = EmbeddingIndex(index, self.base.manifest, encoder=SyntheticEncoder())
            for created in ("2026-09-30", "2026-10-01"):
                context = PolicyContext("2026-10-15", order_created_at=created, scope="order")
                for method in ("e5", "hybrid"):
                    engine = benchmark.TimedSearch(index, method=method, backend=backend)
                    for audit in (False, True):
                        access = AccessContext(audit_evidence=audit)
                        expected = self.base.candidate_pool("đổi trả", context=context, access_context=access)
                        self.assertEqual(expected, engine.candidate_pool("đổi trả", context=context, access_context=access))
                        result = engine.search_policy("đổi trả", context=context, access_context=access)
                        self.assertTrue(all(h.chunk.classification != "restricted" for h in result.items))
                        self.assertTrue(all(not c.content for c in expected if c.classification == "restricted"))
                    self.assertEqual(engine.search_policy("zzzxxyy987", context=context).status, "no_result")

    def test_cache_invalidation_and_deterministic_fusion(self):
        with workspace_directory() as root:
            index = root / "index.json"
            index.write_bytes(self.index.read_bytes())
            a = EmbeddingIndex(index, self.base.manifest, encoder=SyntheticEncoder())
            a.prepare(self.base.chunks[:2])
            b = EmbeddingIndex(index, self.base.manifest, encoder=SyntheticEncoder())
            self.assertTrue(b.loaded_from_cache)
            index.write_bytes(index.read_bytes()+b"\n")
            c = EmbeddingIndex(index, self.base.manifest, encoder=SyntheticEncoder())
            self.assertNotEqual(a.cache_key, c.cache_key)
            self.assertFalse(c.loaded_from_cache)
            ranked = [(self.base.chunks[0], .5), (self.base.chunks[1], .4)]
            fused = reciprocal_rank_fusion([ranked, ranked[::-1]], k=60)
            self.assertEqual([x.chunk_id for x, _ in fused], sorted(x.chunk_id for x, _ in ranked))

    def test_oom_retries_smaller_batch_without_losing_rows(self):
        import torch
        import numpy as np
        encoder = BGEEncoder.__new__(BGEEncoder)
        encoder.torch, encoder.device, encoder.batch_size = torch, "cpu", 4
        encoder.encoding_ms, encoder.oom_retries = [], 0
        class Batch(dict):
            def to(self, _):
                return self
        encoder.tokenizer = SimpleNamespace(pad=lambda records, **kw: Batch(n=len(records)))
        def model(n):
            if n > 2:
                raise torch.cuda.OutOfMemoryError("synthetic OOM")
            return SimpleNamespace(last_hidden_state=torch.ones((n, 3, 8)))
        encoder.model = model
        vectors = encoder.encode_windows([{}]*7)
        self.assertEqual(vectors.shape, (7, 8))
        self.assertEqual(encoder.oom_retries, 1)
        self.assertEqual(encoder.batch_size, 2)
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-6)

    def test_allowlisted_bundle_excludes_secrets_and_raw_corpus(self):
        with workspace_directory() as root, redirect_stdout(io.StringIO()):
            out = root / "bundle"
            manifest = prepare(out, self.index)
            self.assertFalse(manifest["upload_approved"])
            self.assertEqual(len(manifest["files"]), 27)
            self.assertFalse(any(".env" in p or "/policy/" in p or "model-cache" in p for p in manifest["files"]))
            self.assertEqual(len(json.loads((out / "input/index.json").read_text(encoding="utf-8"))["chunks"]), 99)

    def test_full_export_with_synthetic_vectors_and_real_btc_scorer(self):
        # Exercise all 60 questions and real exports/scorer; no claim about BGE quality.
        with workspace_directory() as root, patch.object(benchmark, "BGEEncoder", SyntheticEncoder), redirect_stdout(io.StringIO()):
            out = root / "SYNTHETIC_TEST_ONLY"
            args = SimpleNamespace(require_gpu=False, out=out, index=self.index,
                qa=ROOT / "dataset/btc/rag/qa_labeled.json", max_tokens=2048)
            benchmark.main(args)
            report = json.loads((out / "benchmark_report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(report["methods"]), 6)
            self.assertIsNone(report["methods"]["bge_dense"]["version_accuracy"])
            data = json.loads((out / "bge_dense_rag_results.json").read_text(encoding="utf-8"))
            data.pop("Q01")
            (out / "bge_dense_rag_results.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Incomplete questions"):
                verify(out, args.qa, ROOT / "dataset/btc/eval/reference_eval.py")


if __name__ == "__main__":
    unittest.main()
