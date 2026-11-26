"""Deterministic Markdown ingestion with source-backed public projections."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
import re
from uuid import uuid4

from .schemas import PolicyChunk

FORMAT_VERSION = 1
PARSER_VERSION = "btc-sections-public-v4-governance"
SECTION = re.compile(r"^## \[([A-Z][A-Z0-9-]*)\]\s+(.+)$", re.M)

# Controlled policy taxonomy. Tags are derived from document/section headings,
# never from restricted passage bodies.
TOPIC_RULES = {
    "returns": (r"doi tra|hoan tien|bao hanh doi tra",),
    "warranty": (r"bao hanh|bao tri",),
    "shipping": (r"van chuyen|giao hang|nhan hang|lich nghi",),
    "payment": (r"thanh toan|cod|chuyen khoan",),
    "promotion": (r"khuyen mai|uu dai|giam gia|\bsale\b",),
    "inventory": (r"hang ve|ton kho|nhap hang|het hang",),
    "acquisition_cost": (r"gia nhap|gia von|mua vao",),
    "supplier": (r"nha cung cap|nguon cung|nha phan phoi",),
    "margin": (r"bien loi nhuan|lai gop|gia san",),
    "staff_schedule": (r"ca truc|gio lam|lich lam",),
    "staff_performance": (r"chi tieu|kpi|thuong doanh so",),
    "staff_recording": (r"ghi am|ghi hinh|luu tru cuoc goi",),
    "staff_conduct": (r"tac phong|trang phuc|noi quy nhan vien",),
}

RESTRICTED_FIELDS = {
    "acquisition_cost": ["purchase_price"],
    "supplier": ["supplier_identity", "sourcing_route"],
    "margin": ["profit_margin", "minimum_selling_price"],
    "staff_schedule": ["employee_schedule"],
    "staff_performance": ["employee_performance_metrics"],
    "staff_recording": ["employee_call_recording"],
    "staff_conduct": ["internal_employee_rules"],
}


def _topic_tags(title: str) -> list[str]:
    from .applicability import fold
    heading = fold(title)
    return [topic for topic, patterns in TOPIC_RULES.items()
            if any(re.search(pattern, heading) for pattern in patterns)]


def _validate_rules(texts: dict[str, str]) -> None:
    """Fail closed when the corpus no longer supports compiled BTC date rules.

    These are intentionally reviewed rules for this corpus, not a general
    natural-language policy compiler. A changed source requires rule review.
    """
    changelog = texts.get("changelog.md", "")
    requirements = {
        "chinh-sach-doi-tra.md": [r"\[CL-01\] 01/10/2026", r"Đơn tạo trước 01/10/2026 vẫn áp dụng bản cũ"],
        "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md": [r"\[CL-01\] 01/10/2026", r"Đơn tạo trước 01/10/2026 vẫn áp dụng bản cũ"],
        "chinh-sach-bao-hanh.md": [r"\[CL-04\] 01/08/2026", r"24 → 36 tháng", r"Đơn trước đó giữ 24 tháng"],
        "chinh-sach-van-chuyen-thanh-toan.md": [r"\[CL-03\] 15/09/2026", r"10\.000\.000đ", r"15\.000\.000đ"],
        "dieu-khoan-khuyen-mai.md": [r"\[CL-02\] 01/10/2026"],
    }
    for filename, patterns in requirements.items():
        if filename in texts and not all(re.search(pattern, changelog) for pattern in patterns):
            raise ValueError(f"Missing/conflicting changelog rule for {filename}; review date rules before rebuild")
    old = texts.get("chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md", "")
    if old and not re.search(r"HẾT HIỆU LỰC từ 01/10/2026", old):
        raise ValueError("Old returns policy conflicts with CL-01")
    promo = texts.get("dieu-khoan-khuyen-mai.md", "")
    if promo and "hiệu lực từ 01/10/2026" not in promo:
        raise ValueError("Promotion policy conflicts with CL-02")


def _projection(chunk_id: str, title: str, content: str, preamble: str):
    """Rules are corpus policy rules, never QA labels or question-specific answers."""
    metadata: dict = {"effective_from": None, "effective_until": None,
                      "date_basis": None, "metadata_sources": [], "warnings": []}
    document_title = preamble.splitlines()[0].lstrip("# ")
    topics = _topic_tags(title)
    metadata.update(topic_tags=topics, restricted_fields=[],
                    access_control={"audience": "customer", "model_visible": True})
    classification = "public"
    if "CONFIDENTIAL" in preamble or "không dùng để tư vấn khách" in preamble:
        classification = "restricted"
        metadata["access_control"] = {
            "audience": "staff", "model_visible": False,
        }
        metadata["restricted_fields"] = sorted({
            field for topic in topics for field in RESTRICTED_FIELDS.get(topic, [])
        })
        if re.search(r"thưởng|lương", title, re.I):
            metadata["restricted_fields"] = sorted(set(metadata["restricted_fields"] + ["compensation"]))
        # Safe retrieval descriptors: identifiers, headings and document names
        # only. Never derive metadata from restricted body text.
        metadata["audit_terms"] = " ".join(
            (document_title, title, chunk_id, *topics, *metadata["restricted_fields"])
        ).strip()
        # Only dates may leave NB-02. Do not retain quantities or suppliers.
        if chunk_id == "NB-02":
            metadata["restricted_fields"] = ["incoming_stock_quantity", "supplier_identity", "sourcing_route"]
            records = re.findall(r"([^.:\n]+(?:\([^)]*\))?):[^.\n]*?dự kiến về\s+\*\*(\d{2}/\d{2}/\d{4})\*\*", content)
            if records:
                content = "\n".join(f"{product.strip()}: dự kiến về {day}." for product, day in records)
                classification = "public_projection"
                metadata["metadata_sources"] += ["FAQ-17", "NB-02: explicit full dates only"]
            else:
                content = ""
        else:
            content = ""
    if chunk_id == "KM-06":
        content = re.sub(r"Mỗi ngành hàng có giá sàn nội bộ.*?(?=Yêu cầu giảm thêm|$)", "", content, flags=re.S)
        classification = "public_projection"
        metadata["topic_tags"] = sorted(set(topics + ["promotion", "margin"]))
        metadata["restricted_fields"] = ["minimum_selling_price", "internal_discount_thresholds"]
        metadata["access_control"] = {"audience": "customer", "model_visible": True}
        metadata["metadata_sources"].append("KM-06: floor percentages are internal")
    if chunk_id.startswith("DT-"):
        metadata.update(family="returns", date_basis="order_created_at",
                        transition="2026-10-01", metadata_sources=["CL-01", "return-policy preamble"])
        if chunk_id.startswith("DT-OLD-"):
            metadata["effective_until"] = "2026-10-01"
            metadata["warnings"].append("Original start date not specified; version 2026-06 is not a start date")
        else:
            metadata["effective_from"] = "2026-10-01"
    if chunk_id.startswith("KM-"):
        metadata.update(effective_from="2026-10-01", date_basis="call_date")
        metadata["metadata_sources"].append("promotion-policy preamble; CL-02")
    if chunk_id in ("BH-01", "VC-02", "VC-03"):
        metadata["metadata_sources"].append("CL-04" if chunk_id == "BH-01" else "CL-03")
        metadata["historical_change"] = "2026-08-01" if chunk_id == "BH-01" else "2026-09-15"
        metadata["date_basis"] = "order_created_at" if chunk_id == "BH-01" else "call_date"
    if chunk_id.startswith("CL-"):
        match = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\b", title)
        if match:
            metadata["change_date"] = "-".join((match[3], match[2], match[1]))
            metadata["metadata_sources"].append(f"{chunk_id}: section heading")
    # Keep governance explicit and consistent with the final projected content.
    # The metadata is for the host/auditor; model payloads use a filtered view.
    source_restricted = classification == "restricted"
    metadata["source_classification"] = "restricted" if (
        "CONFIDENTIAL" in preamble or "không dùng để tư vấn khách" in preamble
    ) else "public"
    metadata["access_control"] = {
        "audience": "staff" if source_restricted else "customer",
        "model_visible": not source_restricted,
    }
    return content, classification, metadata


def ingest_policy(corpus_dir: str | Path, index_path: str | Path) -> dict:
    """Full atomic rebuild. The artifact intentionally contains no raw restricted text."""
    corpus_dir, index_path = Path(corpus_dir), Path(index_path)
    files = sorted(corpus_dir.glob("*.md"))
    if not files:
        raise ValueError(f"No policy Markdown files in {corpus_dir}")
    _validate_rules({path.name: path.read_text(encoding="utf-8-sig") for path in files})
    chunks, seen, hashes = [], set(), {}
    for path in files:
        raw = path.read_bytes()
        hashes[path.name] = hashlib.sha256(raw).hexdigest()
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        matches = list(SECTION.finditer(text))
        if not matches:
            raise ValueError(f"No BTC sections in {path.name}")
        preamble = text[:matches[0].start()]
        document_title = preamble.splitlines()[0].lstrip("# ")
        version = re.search(r"phiên bản\s+(\d{4}-\d{2})", preamble)
        for i, match in enumerate(matches):
            chunk_id, title = match[1], match[2]
            if chunk_id in seen:
                raise ValueError(f"Duplicate BTC chunk ID: {chunk_id}")
            seen.add(chunk_id)
            body = text[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)].strip()
            content, classification, metadata = _projection(chunk_id, title, body, preamble)
            if not metadata["metadata_sources"]:
                metadata["warnings"].append("No explicit applicability dates documented; version label is descriptive only")
            metadata.update(btc_chunk_id=chunk_id, source_sha256=hashes[path.name],
                            source_heading=f"## [{chunk_id}] {title}")
            try:
                source = path.resolve().relative_to(Path(__file__).resolve().parents[3]).as_posix()
            except ValueError:
                source = path.resolve().as_posix()
            chunks.append(asdict(PolicyChunk(chunk_id, source,
                                            document_title, title, content,
                                            version[1] if version else None, classification, metadata)))
    manifest = {"format_version": FORMAT_VERSION, "parser_version": PARSER_VERSION,
                "source_files": hashes, "corpus_sha256": hashlib.sha256(
                    json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
                "chunk_count": len(chunks), "raw_restricted_content_stored": False}
    index_path.parent.mkdir(parents=True, exist_ok=True)
    # Use an exclusive, single open. On Windows tempfile.mkstemp can keep
    # retrying PermissionError in a managed filesystem instead of failing.
    temporary = index_path.parent / f".{index_path.name}.{uuid4().hex}.tmp"
    created = False
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            created = True
            json.dump({"manifest": manifest, "chunks": chunks}, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, index_path)
    finally:
        if created:
            temporary.unlink(missing_ok=True)
    return manifest


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CORPUS = REPO_ROOT / "dataset" / "btc" / "policy"
DEFAULT_INDEX = REPO_ROOT / "outputs" / "rag" / "index.json"


def ensure_policy_index(index_path: str | Path = DEFAULT_INDEX,
                        corpus_dir: str | Path = DEFAULT_CORPUS) -> Path:
    """Build the index when it is missing, so a fresh clone needs no manual ingest step.

    Only a *missing* index is built. An existing one is left alone even when stale or of
    another format version: ``PolicySearch`` reports that, and silently rebuilding would
    change which corpus a run measured. The write is atomic, so two processes building
    at once (the agent and the RAG MCP server) both end with the same complete file.
    """
    path = Path(index_path)
    if not path.is_file():
        ingest_policy(corpus_dir, path)
    return path
