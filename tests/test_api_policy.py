"""The policy routes only read: the corpus and the RAG index are never written or rebuilt."""
from contextlib import asynccontextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.api.policy import _public_filename
from tests.test_harness import ScriptedClient

SECOND_DOC = """# A

## [X-01] Mục
Nội dung.
"""
PUBLIC_DOC = """# Chính sách đổi trả — bản kiểm thử

## [DT-01] Thời hạn đổi trả
Trong vòng 7 ngày.
"""
INTERNAL_DOC = """# Ghi chú nội bộ

## [NB-01] Giá nhập
Không công bố.
"""


def _chunk(chunk_id, source, classification, content, **metadata):
    return {"chunk_id": chunk_id, "source": source, "document_title": "Tài liệu kiểm thử",
            "title": "Mục " + chunk_id, "content": content, "version": "2026-10",
            "classification": classification,
            "metadata": {"effective_from": "2026-10-01", "warnings": [], **metadata}}


class ApiPolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_public_filename_strips_windows_posix_and_unc_roots(self):
        for source in (
            r"D:\Research\project\dataset\policy.md",
            "/srv/app/dataset/policy.md",
            r"\\fileserver\share\app\dataset\policy.md",
        ):
            with self.subTest(source=source):
                self.assertEqual(_public_filename(Path(source)), "policy.md")

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.corpus = root / "policy"
        self.corpus.mkdir()
        # write_bytes, không phải write_text: trên Windows write_text đổi \n thành \r\n nên nội
        # dung trên đĩa sẽ khác chuỗi dùng để tính sha256 trong manifest kiểm thử.
        (self.corpus / "doi-tra.md").write_bytes(PUBLIC_DOC.encode("utf-8"))
        (self.corpus / "noi-bo.md").write_bytes(INTERNAL_DOC.encode("utf-8"))
        (self.corpus / "chua-index.md").write_bytes("# Chưa index\n".encode("utf-8"))
        (self.corpus / "khong-phai-policy.txt").write_text("bỏ qua", encoding="utf-8")
        self.index_path = root / "index.json"
        self.index_path.write_text(json.dumps({
            "manifest": {
                "format_version": 1, "parser_version": "btc-sections-public-v2",
                "source_files": {
                    "doi-tra.md": hashlib.sha256(PUBLIC_DOC.encode("utf-8")).hexdigest(),
                    "noi-bo.md": hashlib.sha256(INTERNAL_DOC.encode("utf-8")).hexdigest(),
                    "da-xoa.md": "0" * 64,
                },
                "corpus_sha256": "f" * 64, "chunk_count": 4,
                "raw_restricted_content_stored": False,
            },
            "chunks": [
                _chunk("DT-01", "dataset/btc/policy/doi-tra.md", "public", "Trong vòng 7 ngày."),
                _chunk("DT-02", "dataset/btc/policy/doi-tra.md", "public", "Đổi size miễn phí."),
                _chunk("NB-01", "dataset/btc/policy/noi-bo.md", "restricted", ""),
                _chunk("XX-01", "dataset/btc/policy/da-xoa.md", "public", "Tài liệu đã bị xoá."),
            ],
        }, ensure_ascii=False), encoding="utf-8")
        self.before = self._fingerprint()

        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=runtime)

        settings = Settings(policy_dir=self.corpus, rag_index=self.index_path)
        self.app = create_app(settings, service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        self.assertEqual(self._fingerprint(), self.before, "policy corpus or index was modified")
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    def _fingerprint(self):
        files = sorted(Path(self.temp.name).rglob("*"))
        return {f.as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in files if f.is_file()}

    async def test_listing_reports_documents_and_index_reconciliation(self):
        body = (await self.http.get("/policy/documents")).json()
        index, documents = body["index"], {d["doc_id"]: d for d in body["documents"]}
        self.assertEqual(set(documents), {"doi-tra.md", "noi-bo.md", "chua-index.md"})
        self.assertEqual(index["documents_on_disk"], 3)
        self.assertEqual(index["documents_in_index"], 2)
        self.assertEqual(index["documents_matching_hash"], 2)
        self.assertEqual(index["documents_missing_from_index"], ["chua-index.md"])
        self.assertEqual(index["documents_missing_on_disk"], ["da-xoa.md"])
        self.assertEqual(index["chunk_count"], 4)
        self.assertEqual(documents["doi-tra.md"]["chunk_count"], 2)
        self.assertEqual(documents["doi-tra.md"]["versions"], ["2026-10"])
        self.assertEqual(documents["doi-tra.md"]["effective_from"], ["2026-10-01"])
        self.assertTrue(documents["doi-tra.md"]["index_matches_file"])
        self.assertEqual(documents["chua-index.md"]["chunk_count"], 0)
        self.assertIsNone(documents["chua-index.md"]["index_matches_file"])

    async def test_listing_never_serializes_configured_absolute_paths(self):
        body = (await self.http.get("/policy/documents")).json()
        serialized = json.dumps(body)
        self.assertNotIn(str(self.corpus.resolve()), serialized)
        self.assertNotIn(str(self.index_path.resolve()), serialized)
        self.assertEqual(body["index"]["path"], self.index_path.name)
        self.assertEqual({doc["path"] for doc in body["documents"]},
                         {"doi-tra.md", "noi-bo.md", "chua-index.md"})

    async def test_chunk_api_strips_windows_posix_and_unc_source_roots(self):
        original = self.index_path.read_bytes()
        try:
            for source in (
                r"D:\Research\Admin\policy\doi-tra.md",
                "/srv/Admin/policy/doi-tra.md",
                r"\\fileserver\Admin\policy\doi-tra.md",
            ):
                with self.subTest(source=source):
                    payload = json.loads(original)
                    payload["chunks"][0]["source"] = source
                    self.index_path.write_text(json.dumps(payload), encoding="utf-8")
                    body = (await self.http.get("/policy/documents/doi-tra.md/chunks")).json()
                    serialized = json.dumps(body)
                    self.assertEqual(body["chunks"][0]["source"], "doi-tra.md")
                    self.assertNotIn("Admin", serialized)
                    self.assertNotIn("fileserver", serialized)
        finally:
            self.index_path.write_bytes(original)

    async def test_single_document_and_chunk_routes_never_expose_server_paths(self):
        """Trường `path` và `source` không còn được UI dùng, nhưng vẫn phải sạch đường dẫn máy chủ."""
        original = self.index_path.read_bytes()
        try:
            payload = json.loads(original)
            payload["chunks"][0]["source"] = r"C:\Users\Admin\policy\doi-tra.md"
            self.index_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            document = (await self.http.get("/policy/documents/doi-tra.md")).json()
            chunk = (await self.http.get("/policy/chunks/DT-01")).json()
            for body in (document, chunk):
                serialized = json.dumps(body)
                self.assertNotIn("Admin", serialized)
                self.assertNotIn(str(self.corpus.resolve()), serialized)
                self.assertNotIn(str(self.index_path.resolve()), serialized)
            self.assertEqual(document["document"]["path"], "doi-tra.md")
            self.assertEqual(chunk["source"], "doi-tra.md")
            self.assertEqual(chunk["document_id"], "doi-tra.md")
        finally:
            self.index_path.write_bytes(original)

    async def test_document_body_is_served_byte_for_byte(self):
        body = (await self.http.get("/policy/documents/doi-tra.md")).json()
        self.assertEqual(body["content"], PUBLIC_DOC)
        self.assertEqual(body["document"]["sha256"],
                         hashlib.sha256(PUBLIC_DOC.encode("utf-8")).hexdigest())

    async def test_restricted_document_keeps_its_body_off_the_wire(self):
        body = (await self.http.get("/policy/documents/noi-bo.md")).json()
        self.assertIsNone(body["content"])
        self.assertFalse(body["document"]["body_available"])
        self.assertIn("nội bộ", body["document"]["body_withheld_reason"].lower())
        self.assertNotIn("Giá nhập", json.dumps(body, ensure_ascii=False))

    async def test_chunks_come_from_the_index_with_paging(self):
        body = (await self.http.get("/policy/documents/doi-tra.md/chunks")).json()
        self.assertEqual(body["total"], 2)
        self.assertEqual([c["chunk_id"] for c in body["chunks"]], ["DT-01", "DT-02"])
        first = body["chunks"][0]
        self.assertEqual(first["content"], "Trong vòng 7 ngày.")
        self.assertEqual(first["position"], 1)
        self.assertEqual(first["document_id"], "doi-tra.md")
        self.assertEqual(first["metadata"]["effective_from"], "2026-10-01")
        page = (await self.http.get("/policy/documents/doi-tra.md/chunks?limit=1&offset=1")).json()
        self.assertEqual([c["chunk_id"] for c in page["chunks"]], ["DT-02"])
        self.assertEqual(page["chunks"][0]["position"], 2)

    async def test_restricted_chunk_text_is_not_exposed(self):
        body = (await self.http.get("/policy/documents/noi-bo.md/chunks")).json()
        self.assertEqual(body["chunks"][0]["content"], "")
        self.assertTrue(body["chunks"][0]["content_withheld"])

    async def test_single_chunk_lookup(self):
        body = (await self.http.get("/policy/chunks/DT-02")).json()
        self.assertEqual(body["chunk_id"], "DT-02")
        self.assertEqual(body["position"], 2)
        self.assertEqual((await self.http.get("/policy/chunks/KHONG-CO")).status_code, 404)

    async def test_a_crafted_doc_id_cannot_read_outside_the_corpus(self):
        secret = Path(self.temp.name) / "secret.env"
        secret.write_text("API_KEY=abc", encoding="utf-8")
        self.before = self._fingerprint()
        for doc_id in ("../secret.env", "..%2Fsecret.env", "/etc/passwd", "doi-tra.md/../../secret.env",
                       "khong-phai-policy.txt"):
            with self.subTest(doc_id=doc_id):
                response = await self.http.get("/policy/documents/" + doc_id)
                self.assertIn(response.status_code, (404, 422))
                self.assertNotIn("API_KEY", response.text)

    async def test_a_missing_index_is_reported_without_failing_the_listing(self):
        self.index_path.unlink()
        self.before = self._fingerprint()
        body = (await self.http.get("/policy/documents")).json()
        self.assertFalse(body["index"]["available"])
        self.assertIsNotNone(body["index"]["error"])
        self.assertEqual(body["index"]["documents_on_disk"], 3)
        self.assertTrue(all(d["chunk_count"] == 0 for d in body["documents"]))
        self.assertEqual((await self.http.get("/policy/chunks/DT-01")).status_code, 503)

    async def test_an_unreadable_index_does_not_crash_the_listing(self):
        self.index_path.write_text("{ khong phai json", encoding="utf-8")
        self.before = self._fingerprint()
        body = (await self.http.get("/policy/documents")).json()
        self.assertFalse(body["index"]["available"])
        self.assertIsNotNone(body["index"]["error"])

    async def test_a_source_file_edited_after_indexing_is_flagged_not_fixed(self):
        (self.corpus / "doi-tra.md").write_bytes((PUBLIC_DOC + "\nthêm dòng\n").encode("utf-8"))
        self.before = self._fingerprint()
        body = (await self.http.get("/policy/documents")).json()
        document = next(d for d in body["documents"] if d["doc_id"] == "doi-tra.md")
        self.assertFalse(document["index_matches_file"])
        self.assertEqual(body["index"]["documents_hash_mismatch"], ["doi-tra.md"])
        self.assertEqual(body["index"]["documents_matching_hash"], 1)

    async def test_the_read_routes_expose_no_write_verb(self):
        """Các route đọc phải chỉ có GET.

        POST /policy/documents là tính năng thêm tài liệu do chủ dự án bổ sung (ghi tệp và
        chạy lại ingest); nó nằm ngoài phạm vi đọc nên được liệt kê riêng ở đây thay vì
        bị khoá cứng, để test không âm thầm cho qua một write verb mới nào khác.
        """
        schema = (await self.http.get("/openapi.json")).json()
        allowed_writes = {"/policy/documents": {"post"}}
        for path, item in schema["paths"].items():
            if not path.startswith("/policy"):
                continue
            with self.subTest(path=path):
                self.assertEqual(set(item) - {"get"}, allowed_writes.get(path, set()), path)


class ApiPolicyWriteTests(unittest.IsolatedAsyncioTestCase):
    """POST /policy/documents ghi thật, nên test chạy trên corpus tạm.

    Kho policy thật của repo được chụp hash trước và sau mỗi test: nếu một thay đổi nào đó khiến
    endpoint ghi nhầm vào `dataset/btc/policy/` hoặc `outputs/rag/index.json`, test sẽ đỏ.
    """

    REAL_CORPUS = Path("dataset/btc/policy")
    REAL_INDEX = Path("outputs/rag/index.json")

    async def asyncSetUp(self):
        self.real_before = self._real_fingerprint()
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.corpus = root / "policy"
        self.corpus.mkdir()
        (self.corpus / "doi-tra.md").write_bytes(PUBLIC_DOC.encode("utf-8"))
        self.index_path = root / "outputs" / "index.json"

        runtime = AgentRuntime(ScriptedClient("answer"))

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=runtime)

        settings = Settings(policy_dir=self.corpus, rag_index=self.index_path)
        self.app = create_app(settings, service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        self.assertEqual(self._real_fingerprint(), self.real_before,
                         "kho policy thật của repo đã bị thay đổi")
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    @classmethod
    def _real_fingerprint(cls):
        files = sorted(cls.REAL_CORPUS.glob("*.md")) + ([cls.REAL_INDEX] if cls.REAL_INDEX.is_file() else [])
        return {f.as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}

    async def test_adding_a_document_writes_only_inside_the_configured_corpus(self):
        body = """# Chính sách mới

## [MO-01] Điều khoản thử nghiệm
Nội dung thử nghiệm cho kiểm thử.
"""
        response = await self.http.post("/policy/documents",
                                        json={"filename": "chinh-sach-moi.md", "content": body})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["doc_id"], "chinh-sach-moi.md")
        written = self.corpus / "chinh-sach-moi.md"
        self.assertTrue(written.is_file())
        self.assertEqual(written.read_bytes().decode("utf-8"), body)
        self.assertTrue(self.index_path.is_file())
        listed = (await self.http.get("/policy/documents")).json()
        self.assertIn("chinh-sach-moi.md", [d["doc_id"] for d in listed["documents"]])

    async def test_adding_the_same_filename_twice_is_refused(self):
        payload = {"filename": "trung-ten.md", "content": SECOND_DOC}
        self.assertEqual((await self.http.post("/policy/documents", json=payload)).status_code, 201)
        second = await self.http.post("/policy/documents", json=payload)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["error"]["code"], "document_exists")

    async def test_a_crafted_filename_cannot_escape_the_corpus(self):
        for name in ("../escape.md", "..\\escape.md", "/tmp/escape.md", "sub/dir.md", "khong-duoi-md.txt"):
            with self.subTest(filename=name):
                response = await self.http.post("/policy/documents",
                                                json={"filename": name, "content": "# A\n\nNội dung.\n"})
                self.assertIn(response.status_code, (404, 422))
        self.assertEqual(sorted(f.name for f in self.corpus.iterdir()), ["doi-tra.md"])

    async def test_empty_or_binary_content_is_refused(self):
        for content in ("   ", "Có ký tự nul \x00 bên trong"):
            with self.subTest(content=content[:12]):
                response = await self.http.post(
                    "/policy/documents", json={"filename": "rong.md", "content": content})
                self.assertEqual(response.status_code, 422)
        self.assertFalse((self.corpus / "rong.md").exists())
