"""Policy views and validated addition to the existing RAG index.

Read routes expose what is already on disk. Adding a document rebuilds the index using
the same ingestion pipeline before publishing the new source and index.

Restricted material stays restricted. ``rag/ingestion.py`` deliberately stores no raw text for
chunks classified ``restricted`` (manifest ``raw_restricted_content_stored``), and
``rag/search.py`` refuses an index that contains any. Serving those documents' bodies over HTTP
would route around that decision, so a document whose indexed chunks are restricted is listed
with its metadata and chunk titles while its body is withheld.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import Field, JsonValue

from ecommerce_callcenter_agent.agent.contracts import ContractModel
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.rag.ingestion import ingest_policy, REPO_ROOT

router = APIRouter()

#: A document identifier is the file name inside the configured corpus directory. Only this
#: shape is accepted, and the name must also appear in the directory listing, so a crafted
#: value cannot escape the corpus or read an arbitrary file.
_DOC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.md$")
_CHUNK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_ERRORS = {status: {"model": ErrorResponse} for status in (404, 422, 503)}
#: Index content is re-read when the file changes, keyed by path, size and mtime.
_INDEX_CACHE: dict[str, tuple[tuple[int, int], dict]] = {}
_WRITE_LOCK = Lock()


class PolicyCreate(ContractModel):
    filename: str = Field(min_length=1, max_length=123)
    content: str = Field(min_length=1, max_length=60000)


class PolicyChunkView(ContractModel):
    """One chunk exactly as the index stores it; nothing is recomputed here."""

    chunk_id: str
    source: str
    document_id: str
    document_title: str
    title: str
    content: str
    position: int = Field(ge=1)
    version: str | None
    classification: str
    metadata: dict[str, JsonValue]
    content_withheld: bool


class PolicyDocumentView(ContractModel):
    doc_id: str
    title: str
    path: str = Field(description="Đường dẫn tương đối từ thư mục policy đã cấu hình.")
    size_bytes: int = Field(ge=0)
    sha256: str
    modified_at: str
    indexed: bool
    indexed_sha256: str | None
    index_matches_file: bool | None
    chunk_count: int = Field(ge=0)
    classifications: dict[str, int]
    versions: list[str]
    effective_from: list[str]
    effective_until: list[str]
    body_available: bool
    body_withheld_reason: str | None


class PolicyIndexView(ContractModel):
    """Manifest facts plus counts measured from the files on disk."""

    available: bool
    path: str = Field(description="Tên tệp index RAG, không bao gồm đường dẫn máy chủ.")
    sha256: str | None
    format_version: int | None
    parser_version: str | None
    corpus_sha256: str | None
    chunk_count: int | None
    raw_restricted_content_stored: bool | None
    documents_on_disk: int = Field(ge=0)
    documents_in_index: int = Field(ge=0)
    documents_matching_hash: int = Field(ge=0)
    documents_missing_from_index: list[str]
    documents_missing_on_disk: list[str]
    documents_hash_mismatch: list[str]
    error: str | None


class PolicyDocumentsResponse(ContractModel):
    index: PolicyIndexView
    documents: list[PolicyDocumentView]


class PolicyDocumentResponse(ContractModel):
    document: PolicyDocumentView
    content: str | None
    content_format: Literal["markdown"] = "markdown"


class PolicyChunksResponse(ContractModel):
    doc_id: str | None
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)
    chunks: list[PolicyChunkView]


def _paths(request: Request) -> tuple[Path, Path]:
    settings = request.app.state.settings
    return Path(settings.policy_dir), Path(settings.rag_index)


def _public_filename(path: Path) -> str:
    """Serialize only the leaf name, independent of Windows, POSIX or UNC separators."""
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def _documents_on_disk(corpus: Path) -> dict[str, Path]:
    if not corpus.is_dir():
        return {}
    return {entry.name: entry for entry in sorted(corpus.iterdir())
            if entry.is_file() and entry.suffix == ".md"}


def _load_index(index_path: Path) -> tuple[dict, str | None]:
    """Return the parsed index and an error string; never raises on bad input."""
    if not index_path.is_file():
        return {}, "Chưa có chỉ mục RAG tại đường dẫn cấu hình."
    try:
        stat = index_path.stat()
        key = str(index_path.resolve())
        stamp = (stat.st_size, stat.st_mtime_ns)
        cached = _INDEX_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1], None
        raw = index_path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("chunks"), list):
            return {}, "Chỉ mục RAG không đúng định dạng mong đợi."
        parsed = {"manifest": data.get("manifest") or {}, "chunks": data["chunks"],
                  "sha256": hashlib.sha256(raw).hexdigest()}
        _INDEX_CACHE[key] = (stamp, parsed)
        return parsed, None
    except (OSError, ValueError):
        return {}, "Không đọc được chỉ mục RAG."


def _chunks_by_document(index: dict) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for chunk in index.get("chunks", []):
        if not isinstance(chunk, dict):
            continue
        name = _public_filename(Path(str(chunk.get("source") or "")))
        grouped.setdefault(name, []).append(chunk)
    return grouped


def _withheld(chunks: list[dict]) -> str | None:
    if any(str(c.get("classification")) == "restricted" for c in chunks):
        return ("Tài liệu nội bộ: chỉ mục cố tình không lưu nội dung thô của phần hạn chế, "
                "nên nội dung không được phát qua API.")
    return None


def _document_view(name: str, file: Path, index: dict, chunks: list[dict]) -> PolicyDocumentView:
    raw = file.read_bytes()
    manifest = index.get("manifest") or {}
    indexed_sha = (manifest.get("source_files") or {}).get(name)
    digest = hashlib.sha256(raw).hexdigest()
    titles = [str(c.get("document_title") or "") for c in chunks if c.get("document_title")]
    classifications: dict[str, int] = {}
    for chunk in chunks:
        key = str(chunk.get("classification") or "unknown")
        classifications[key] = classifications.get(key, 0) + 1
    def meta_values(field: str) -> list[str]:
        found = {str((c.get("metadata") or {}).get(field)) for c in chunks
                 if (c.get("metadata") or {}).get(field)}
        return sorted(found)
    withheld = _withheld(chunks)
    return PolicyDocumentView(
        doc_id=name,
        title=titles[0] if titles else name,
        path=_public_filename(file),
        size_bytes=len(raw),
        sha256=digest,
        modified_at=_iso(file),
        indexed=bool(chunks),
        indexed_sha256=indexed_sha,
        index_matches_file=None if indexed_sha is None else indexed_sha == digest,
        chunk_count=len(chunks),
        classifications=classifications,
        versions=sorted({str(c.get("version")) for c in chunks if c.get("version")}),
        effective_from=meta_values("effective_from"),
        effective_until=meta_values("effective_until"),
        body_available=withheld is None,
        body_withheld_reason=withheld,
    )


def _iso(file: Path) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(file.stat().st_mtime, tz=timezone.utc).isoformat()


def _chunk_view(chunk: dict, position: int) -> PolicyChunkView:
    content = chunk.get("content")
    classification = str(chunk.get("classification") or "unknown")
    withheld = classification == "restricted"
    source = str(chunk.get("source") or "")
    return PolicyChunkView(
        chunk_id=str(chunk.get("chunk_id") or ""),
        # Index files may come from another host and contain an absolute path.
        # The UI only needs the filename, so keep server paths off the API response.
        source=_public_filename(Path(source)),
        document_id=_public_filename(Path(source)),
        document_title=str(chunk.get("document_title") or ""),
        title=str(chunk.get("title") or ""),
        content="" if withheld else str(content or ""),
        position=position,
        version=None if chunk.get("version") in (None, "") else str(chunk.get("version")),
        classification=classification,
        metadata=chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {},
        content_withheld=withheld or not content,
    )


def _resolve_document(request: Request, doc_id: str) -> tuple[str, Path, dict, list[dict]]:
    if not _DOC_ID.match(doc_id):
        raise ApiError(422, "validation_error", "Mã tài liệu không hợp lệ.")
    corpus, index_path = _paths(request)
    files = _documents_on_disk(corpus)
    file = files.get(doc_id)
    if file is None:
        raise ApiError(404, "document_not_found", "Không tìm thấy tài liệu policy.")
    index, _ = _load_index(index_path)
    return doc_id, file, index, _chunks_by_document(index).get(doc_id, [])


def verify_gap_sources(request: Request, question: str, refs: list[str]) -> list[str]:
    """Resolve selected sources against the current public, searchable policy index."""
    from datetime import datetime, timedelta, timezone
    from ecommerce_callcenter_agent.rag.policy_payload import local_bm25_search

    corpus, index_path = _paths(request)
    index, _ = _load_index(index_path)
    if not index:
        raise ApiError(409, "policy_not_indexed", "Chỉ mục tài liệu chính sách chưa sẵn sàng.")
    docs = _documents_on_disk(corpus)
    chunks = _chunks_by_document(index)
    verified = []
    for ref in refs:
        path_ref, _, chunk_ref = ref.partition("#")
        name = Path(path_ref.replace("\\", "/")).name
        file = docs.get(name)
        if file is None or not chunks.get(name):
            raise ApiError(422, "policy_not_indexed", "Chọn tài liệu có trong kho Chính sách.")
        view = _document_view(name, file, index, chunks[name])
        if not view.index_matches_file or _withheld(chunks[name]):
            raise ApiError(422, "policy_not_current", "Tài liệu cần có bản công khai đã lập chỉ mục.")
        if (name, chunk_ref) not in verified:
            verified.append((name, chunk_ref))
    business_date = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    result = local_bm25_search({"call_date": business_date,
                               "source_query": question, "query": question}, index_path)
    canonical = []
    for name, chunk_ref in verified:
        item = next((item for item in result["items"]
                     if Path(item["source"]).name == name
                     and (not chunk_ref or item["chunk_id"] == chunk_ref)), None)
        if item is None:
            raise ApiError(422, "policy_not_retrievable",
                           "Chưa tìm được nguồn đã chọn khi tra câu hỏi này. Kiểm tra nội dung và chọn lại nguồn.")
        canonical.append(item["source"] + (f"#{chunk_ref}" if chunk_ref else ""))
    return canonical


@router.post("/policy/documents", status_code=201, responses=_ERRORS,
             summary="Thêm tài liệu policy và lập lại chỉ mục")
def add_document(request: Request, document: PolicyCreate) -> dict:
    name, content = document.filename, document.content
    if not _DOC_ID.fullmatch(name) or not content.strip() or "\x00" in content:
        raise ApiError(422, "validation_error", "Tên tệp hoặc nội dung Markdown không hợp lệ.")
    corpus, index_path = _paths(request)
    if not corpus.is_dir():
        raise ApiError(503, "policy_not_configured", "Không tìm thấy thư mục Policy.")
    target = corpus / name
    staged_index = index_path.parent / f".policy-{uuid4().hex}.tmp"
    created = False
    with _WRITE_LOCK:
        if target.exists():
            raise ApiError(409, "document_exists", "Tệp Policy đã tồn tại.")
        try:
            index_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="policy-ingest-", dir=corpus.parent) as tmp:
                staged_corpus = Path(tmp) / "policy"
                shutil.copytree(corpus, staged_corpus, ignore=shutil.ignore_patterns("*~"))
                (staged_corpus / name).write_text(content, encoding="utf-8", newline="")
                manifest = ingest_policy(staged_corpus, staged_index)
                payload = json.loads(staged_index.read_text(encoding="utf-8"))
                for chunk in payload["chunks"]:
                    source = (corpus / Path(chunk["source"]).name).resolve()
                    try:
                        chunk["source"] = source.relative_to(REPO_ROOT).as_posix()
                    except ValueError:
                        chunk["source"] = source.as_posix()
                staged_index.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                with target.open("x", encoding="utf-8", newline="") as stream:
                    created = True
                    stream.write(content)
                os.replace(staged_index, index_path)
        except FileExistsError:
            raise ApiError(409, "document_exists", "Tệp Policy đã tồn tại.") from None
        except ValueError as exc:
            if created:
                target.unlink(missing_ok=True)
            raise ApiError(422, "invalid_policy", str(exc)) from None
        except OSError:
            if created:
                target.unlink(missing_ok=True)
            raise ApiError(503, "policy_write_failed", "Không thể lưu Policy hoặc cập nhật chỉ mục.") from None
        finally:
            staged_index.unlink(missing_ok=True)
    return {"doc_id": name, "chunk_count": manifest["chunk_count"]}


@router.get("/policy/documents", response_model=PolicyDocumentsResponse, responses=_ERRORS,
            summary="Danh sách tài liệu policy và trạng thái chỉ mục (chỉ đọc)")
async def list_documents(request: Request) -> PolicyDocumentsResponse:
    corpus, index_path = _paths(request)
    files = _documents_on_disk(corpus)
    index, error = _load_index(index_path)
    grouped = _chunks_by_document(index)
    manifest = index.get("manifest") or {}
    documents = [_document_view(name, file, index, grouped.get(name, []))
                 for name, file in files.items()]
    matching = [d for d in documents if d.index_matches_file]
    return PolicyDocumentsResponse(
        index=PolicyIndexView(
            available=bool(index),
            path=_public_filename(index_path),
            sha256=index.get("sha256"),
            format_version=manifest.get("format_version"),
            parser_version=manifest.get("parser_version"),
            corpus_sha256=manifest.get("corpus_sha256"),
            chunk_count=manifest.get("chunk_count"),
            raw_restricted_content_stored=manifest.get("raw_restricted_content_stored"),
            documents_on_disk=len(files),
            documents_in_index=len([d for d in documents if d.indexed]),
            documents_matching_hash=len(matching),
            documents_missing_from_index=[d.doc_id for d in documents if not d.indexed],
            documents_missing_on_disk=sorted(set(grouped) - set(files)),
            documents_hash_mismatch=[d.doc_id for d in documents if d.index_matches_file is False],
            error=error,
        ),
        documents=documents,
    )


@router.get("/policy/documents/{doc_id}", response_model=PolicyDocumentResponse, responses=_ERRORS,
            summary="Nội dung nguyên văn của một tài liệu policy (chỉ đọc)")
async def read_document(request: Request, doc_id: str) -> PolicyDocumentResponse:
    name, file, index, chunks = _resolve_document(request, doc_id)
    view = _document_view(name, file, index, chunks)
    content = None
    if view.body_available:
        try:
            # Đọc bytes rồi decode: read_text() sẽ đổi CRLF thành LF, không còn nguyên văn.
            content = file.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            raise ApiError(503, "document_unreadable", "Không đọc được tệp tài liệu.") from None
    return PolicyDocumentResponse(document=view, content=content)


@router.get("/policy/documents/{doc_id}/chunks", response_model=PolicyChunksResponse,
            responses=_ERRORS, summary="Các chunk đã lập chỉ mục của một tài liệu (chỉ đọc)")
async def document_chunks(request: Request, doc_id: str,
                          limit: Annotated[int, Query(ge=1, le=200)] = 50,
                          offset: Annotated[int, Query(ge=0)] = 0) -> PolicyChunksResponse:
    name, _file, _index, chunks = _resolve_document(request, doc_id)
    window = chunks[offset:offset + limit]
    return PolicyChunksResponse(
        doc_id=name, total=len(chunks), offset=offset, limit=limit,
        chunks=[_chunk_view(chunk, offset + position + 1) for position, chunk in enumerate(window)],
    )


@router.get("/policy/chunks/{chunk_id}", response_model=PolicyChunkView, responses=_ERRORS,
            summary="Chi tiết một chunk trong chỉ mục (chỉ đọc)")
async def read_chunk(request: Request, chunk_id: str) -> PolicyChunkView:
    if not _CHUNK_ID.match(chunk_id):
        raise ApiError(422, "validation_error", "Mã chunk không hợp lệ.")
    _corpus, index_path = _paths(request)
    index, error = _load_index(index_path)
    if not index:
        raise ApiError(503, "rag_index_unavailable", error or "Chỉ mục RAG chưa sẵn sàng.")
    for position, chunk in enumerate(index.get("chunks", []), start=1):
        if isinstance(chunk, dict) and str(chunk.get("chunk_id")) == chunk_id:
            same_doc = [c for c in index["chunks"]
                        if _public_filename(Path(str(c.get("source") or "")))
                        == _public_filename(Path(str(chunk.get("source") or "")))]
            return _chunk_view(chunk, same_doc.index(chunk) + 1 if chunk in same_doc else position)
    raise ApiError(404, "chunk_not_found", "Không tìm thấy chunk trong chỉ mục.")
