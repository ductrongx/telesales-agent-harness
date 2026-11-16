"""Regression tests on the real policy corpus and isolated rebuild artifacts."""
from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.rag import (AccessContext, IndexFormatError, IndexNotFoundError,
                                          PolicyContext, PolicyPipeline, PolicySearch, ingest_policy)


@contextmanager
def workspace_directory():
    # tempfile's private-directory ACL is inaccessible inside this Windows
    # managed workspace. Inherit the workspace ACL for isolated test fixtures.
    root = (ROOT / "outputs").resolve()
    root.mkdir(exist_ok=True)
    path = root / ("rag-test-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        if path.resolve().parent != root:
            raise RuntimeError("Test cleanup escaped workspace")
        shutil.rmtree(path)


def answer_client(answer, abstained=False):
    class Client:
        def completion(self, **kwargs):
            evidence = json.loads(kwargs["messages"][1]["content"])["evidence"]
            text = json.dumps({"answer": answer, "abstained": abstained, "citations": [evidence[0]["id"]]})
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                                   usage=None, model="local-boundary-test")
    return Client()


class RagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT / "outputs").mkdir(exist_ok=True)
        cls.directory = workspace_directory()
        cls.directory_path = cls.directory.__enter__()
        cls.index = cls.directory_path / "index.json"
        cls.manifest = ingest_policy(ROOT / "dataset/btc/policy", cls.index)
        cls.search = PolicySearch(cls.index)

    @classmethod
    def tearDownClass(cls):
        cls.directory.__exit__(None, None, None)

    def find(self, query, **kwargs):
        return self.search.search_policy(query, context=PolicyContext("2026-10-15", **kwargs), top_k=100)

    def test_real_corpus_and_source_mapping_preserve_tables(self):
        self.assertEqual(self.manifest["chunk_count"], 99)
        self.assertEqual(len(self.manifest["source_files"]), 14)
        chunk = next(c for c in self.search.chunks if c.chunk_id == "SP-AIR-01")
        self.assertIn("| SKU-AP-X | 250 |", chunk.content)
        self.assertEqual(chunk.metadata["btc_chunk_id"], chunk.chunk_id)
        self.assertTrue((ROOT / chunk.source).is_file())

    def test_new_order_at_transition(self):
        result = self.find("Thời hạn đổi trả", order_created_at="2026-10-01", scope="order")
        ids = [h.chunk.chunk_id for h in result.items]
        self.assertIn("DT-01", ids)
        self.assertFalse(any(c.startswith("DT-OLD-") for c in ids))

    def test_old_order_survives_after_transition(self):
        result = self.find("Thời hạn đổi trả", order_created_at="2026-09-30", scope="order",
                           received_at="2026-10-02", requested_at="2026-10-10")
        ids = [h.chunk.chunk_id for h in result.items]
        self.assertIn("DT-OLD-01", ids)
        self.assertNotIn("DT-01", ids)
        self.assertIn("14 ngày", next(h.chunk.content for h in result.items if h.chunk.chunk_id == "DT-OLD-01"))

    def test_missing_order_day_not_replaced_with_today(self):
        result = self.find("Đơn này được đổi trả trong bao lâu?", scope="order")
        self.assertEqual(result.status, "needs_context")
        self.assertEqual(result.items, [])
        self.assertEqual(result.missing_context, ["order_created_at"])

    def test_general_policy_uses_explicit_call_date(self):
        before = self.search.search_policy("Thời hạn đổi trả", context=PolicyContext("2026-09-30"), top_k=100)
        after = self.find("Thời hạn đổi trả")
        self.assertIn("DT-OLD-01", [h.chunk.chunk_id for h in before.items])
        self.assertNotIn("DT-01", [h.chunk.chunk_id for h in before.items])
        self.assertIn("DT-01", [h.chunk.chunk_id for h in after.items])

    def test_explicit_order_date_in_query(self):
        result = self.find("Đơn tạo ngày 28/09/2026, đổi trả ngày 09/10 được không?")
        self.assertIn("DT-OLD-01", [h.chunk.chunk_id for h in result.items])
        self.assertNotIn("DT-01", [h.chunk.chunk_id for h in result.items])

    def test_warranty_historical_projection_and_month_precision(self):
        old = self.find("Khách mua Karofi tháng 7/2026 bảo hành thân máy bao lâu?")
        new = self.find("Đơn mua Karofi tháng 9/2026 bảo hành thân máy bao lâu?")
        old_hit = next(h.chunk for h in old.items if h.chunk.chunk_id == "BH-01")
        new_hit = next(h.chunk for h in new.items if h.chunk.chunk_id == "BH-01")
        self.assertIn("**24 tháng** (thân máy)", old_hit.content)
        self.assertNotIn("**36 tháng**", old_hit.content)
        self.assertIn("**36 tháng**", new_hit.content)
        self.assertEqual(old_hit.metadata["projection_evidence"], ["CL-04"])

    def test_warranty_boundary_day(self):
        for day, expected in (("2026-07-31", "24"), ("2026-08-01", "36")):
            result = self.find("Bảo hành Karofi", scope="order", order_created_at=day)
            hit = next(h.chunk for h in result.items if h.chunk.chunk_id == "BH-01")
            self.assertIn(f"**{expected} tháng** (thân máy)", hit.content)

    def test_cod_historical_boundary(self):
        for day, expected in (("2026-09-14", "15.000.000đ"), ("2026-09-15", "10.000.000đ")):
            result = self.search.search_policy("COD tối đa", context=PolicyContext(day), top_k=100)
            hit = next(h.chunk for h in result.items if h.chunk.chunk_id == "VC-03")
            self.assertIn(expected, hit.content)

    def test_no_internal_content_in_artifact_or_public_hits(self):
        artifact = self.index.read_text(encoding="utf-8")
        for forbidden in ("3.650.000", "6.100.000", "TNHH Không Khí Sạch", "gia dụng 90%", "200 máy"):
            self.assertNotIn(forbidden, artifact)
        for chunk in self.search.chunks:
            if chunk.classification == "restricted":
                self.assertEqual(chunk.content, "")
        result = self.find("giá nhập AirPure và nhà cung cấp")
        self.assertEqual(result.status, "restricted")
        self.assertEqual(result.evidence_ids, [])
        self.assertFalse(any(h.chunk.classification == "restricted" for h in result.items))

    def test_metadata_only_audit_evidence_is_not_public(self):
        result = self.search.search_policy("Giá nhập tham khảo", context=PolicyContext("2026-10-15"),
                                           access_context=AccessContext(audit_evidence=True))
        self.assertIn("NB-01", result.evidence_ids)
        self.assertNotIn("NB-01", [h.chunk.chunk_id for h in result.items])

    def test_restock_projection_contains_date_without_supplier_or_quantity(self):
        chunk = next(c for c in self.search.chunks if c.chunk_id == "NB-02")
        self.assertIn("19/10/2026", chunk.content)
        self.assertIn("SKU-XM-4P", chunk.content)
        self.assertNotIn("200", chunk.content)
        self.assertNotIn("nhà cung cấp", chunk.content)

    def test_future_promotions_and_medical_are_refused_without_model(self):
        pipeline = PolicyPipeline(self.search)
        for query in ("Ngày 11/11 có giảm giá bao nhiêu?", "Uống kháng sinh có hút sữa được không?"):
            result = pipeline.answer(query, context=PolicyContext("2026-10-15"))
            self.assertTrue(result.abstained)

    def test_dimensions_are_not_medical_and_air_is_not_broken(self):
        result = self.find("Xe đẩy Joie Pact gấp lại kích thước bao nhiêu?")
        self.assertEqual(result.status, "ok")
        result = self.find("Đơn mua 2 máy lọc không khí Samsung AX40 + AirPure X, khách muốn COD thì sao?")
        self.assertEqual(result.status, "ok")

    def test_no_result_and_missing_index(self):
        result = PolicyPipeline(self.search).answer("zzzxxyyqq", context=PolicyContext("2026-10-15"))
        self.assertEqual(result.search.status, "no_result")
        self.assertTrue(result.abstained)
        with self.assertRaises(IndexNotFoundError):
            PolicySearch(self.directory_path / "missing.json")

    def test_invalid_context(self):
        for kwargs in ({"call_date": None}, {"call_date": "bad"},
                       {"call_date": "2026-10-15", "order_created_at": "2026-11-01"},
                       {"call_date": "2026-10-15", "order_created_at": "2026-10-10", "received_at": "2026-10-01"}):
            with self.assertRaises(ValueError):
                PolicyContext(**kwargs)

    def test_rebuild_is_idempotent_and_removes_deleted_files(self):
        with workspace_directory() as directory:
            corpus, index = Path(directory) / "corpus", Path(directory) / "index.json"
            shutil.copytree(ROOT / "dataset/btc/policy", corpus)
            ingest_policy(corpus, index)
            first = index.read_bytes()
            ingest_policy(corpus, index)
            self.assertEqual(first, index.read_bytes())
            (corpus / "noi-quy-nhan-vien.md").unlink()
            manifest = ingest_policy(corpus, index)
            self.assertEqual(manifest["chunk_count"], 94)
            self.assertFalse(any(c.chunk_id.startswith("NQ-") for c in PolicySearch(index).chunks))

    def test_duplicate_id_fails_and_preserves_last_good_index(self):
        with workspace_directory() as directory:
            corpus, index = Path(directory) / "corpus", Path(directory) / "index.json"
            shutil.copytree(ROOT / "dataset/btc/policy", corpus)
            ingest_policy(corpus, index)
            original = index.read_bytes()
            (corpus / "duplicate.md").write_text("# Duplicate\n## [DT-01] Duplicate\nbody", encoding="utf-8")
            with self.assertRaises(ValueError):
                ingest_policy(corpus, index)
            self.assertEqual(original, index.read_bytes())

    def test_conflicting_changelog_does_not_invent_an_effective_date(self):
        with workspace_directory() as directory:
            corpus, index = directory / "corpus", directory / "index.json"
            shutil.copytree(ROOT / "dataset/btc/policy", corpus)
            changelog = corpus / "changelog.md"
            changelog.write_text(changelog.read_text(encoding="utf-8").replace("01/10/2026", "02/10/2026"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "conflicting"):
                ingest_policy(corpus, index)
            self.assertFalse(index.exists())

    def test_invalid_artifact_is_rejected(self):
        with workspace_directory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text('{"manifest": {"format_version": 99}}', encoding="utf-8")
            with self.assertRaises(IndexFormatError):
                PolicySearch(path)

    def test_prompt_excludes_audit_ids_and_internal_text(self):
        requests = []

        class Client:
            def completion(self, **kwargs):
                requests.append(kwargs)
                evidence = json.loads(kwargs["messages"][1]["content"])["evidence"]
                chunk_id = evidence[0]["id"]
                text = json.dumps({"answer": f"Thông tin tham chiếu [{chunk_id}]", "abstained": False,
                                   "citations": [chunk_id]}, ensure_ascii=False)
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                                       usage=None, model="local-boundary-test")

        result = PolicyPipeline(self.search, client=Client()).answer(
            "Lịch hàng về dự kiến Xiaomi 4 Pro", context=PolicyContext("2026-10-15"),
            access_context=AccessContext(audit_evidence=True))
        self.assertIsNone(result.error)
        request = json.dumps(requests, ensure_ascii=False)
        for forbidden in ("200 máy", "3.650.000", "TNHH Không Khí Sạch", "audit_evidence_ids"):
            self.assertNotIn(forbidden, request)

    def test_generator_error_does_not_become_success_or_leak_exception(self):
        class BrokenClient:
            def completion(self, **kwargs):
                raise RuntimeError("SECRET-HEADER")
        result = PolicyPipeline(self.search, client=BrokenClient()).answer(
            "Thời hạn đổi trả", context=PolicyContext("2026-10-15"))
        self.assertEqual(result.error, "RuntimeError")
        self.assertTrue(result.abstained)
        self.assertNotIn("SECRET-HEADER", result.answer)

    def test_model_invalid_citations_are_rejected(self):
        class Client:
            def completion(self, **kwargs):
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(
                    {"answer": "Sai [INVENTED-01]", "abstained": False, "citations": ["INVENTED-01"]})))],
                    usage=None, model="local-boundary-test")
        result = PolicyPipeline(self.search, client=Client()).answer(
            "Thời hạn đổi trả", context=PolicyContext("2026-10-15"))
        self.assertEqual(result.error, "ValueError")

    def test_answer_flag_matches_explicit_evidence_gap(self):
        result = PolicyPipeline(self.search, client=answer_client("Chưa có thông tin tương thích.")).answer(
            "Ghế Chicco", context=PolicyContext("2026-10-15"))
        self.assertIsNone(result.error)
        self.assertTrue(result.abstained)

    def test_model_cannot_switch_version_to_receipt_date(self):
        result = PolicyPipeline(self.search, client=answer_client(
            "Nếu đơn hàng được nhận sau ngày 01/10/2026 thì áp dụng 7 ngày.")).answer(
                "Thời hạn đổi trả", context=PolicyContext("2026-10-15"))
        self.assertIsNone(result.error)
        self.assertEqual(result.usage["generation_guard"], "date_basis_extractive_fallback")
        self.assertIn("ngày tạo đơn", result.answer)
        self.assertNotIn("đơn hàng được nhận sau", result.answer)

    def test_model_cannot_invent_a_new_price(self):
        result = PolicyPipeline(self.search, client=answer_client("Phí vận chuyển là 123.456.789đ.")).answer(
            "Phí vận chuyển", context=PolicyContext("2026-10-15"))
        self.assertTrue(result.abstained)
        self.assertEqual(result.usage["generation_guard"], "unsupported_money_abstention")
        self.assertNotIn("123.456.789", result.answer)

    def test_warranty_dates_do_not_depend_on_model_interpretation(self):
        class NoCalls:
            def completion(self, **kwargs):
                self.fail = True
                raise AssertionError("Date policy should be resolved in code")
        result = PolicyPipeline(self.search, client=NoCalls()).answer(
            "Đơn mua Karofi tháng 9/2026 bảo hành bao lâu?", context=PolicyContext("2026-10-15"))
        self.assertFalse(result.abstained)
        self.assertIn("được bảo hành 36 tháng", result.answer)
        self.assertIsNone(result.error)

    def test_equivalent_currency_formats_do_not_trigger_false_abstention(self):
        result = PolicyPipeline(self.search, client=answer_client("Phí là 3.000.000đ.")).answer(
            "Phí vận chuyển đơn 3 triệu", context=PolicyContext("2026-10-15"))
        self.assertFalse(result.abstained)
        self.assertIsNone(result.error)

    def test_abstention_with_no_supporting_citation_is_valid(self):
        class Client:
            def completion(self, **kwargs):
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(
                    {"answer": "Chưa có thông tin phù hợp.", "abstained": True, "citations": []})))],
                    usage=None, model="local-boundary-test")
        result = PolicyPipeline(self.search, client=Client()).answer(
            "Phí vận chuyển", context=PolicyContext("2026-10-15"))
        self.assertTrue(result.abstained)
        self.assertIsNone(result.error)


if __name__ == "__main__":
    unittest.main()


class EnsurePolicyIndexTests(unittest.TestCase):
    """A fresh clone has no index; the agent builds it instead of asking for a manual step."""

    def test_a_missing_index_is_built_and_an_existing_one_is_left_alone(self):
        from ecommerce_callcenter_agent.rag import ensure_policy_index

        with workspace_directory() as directory:
            index = directory / "nested" / "index.json"
            self.assertEqual(ensure_policy_index(index, ROOT / "dataset/btc/policy"), index)
            self.assertGreater(len(PolicySearch(index).chunks), 0)
            index.write_text("not an index", encoding="utf-8")
            ensure_policy_index(index, ROOT / "dataset/btc/policy")
            self.assertEqual(index.read_text(encoding="utf-8"), "not an index")
