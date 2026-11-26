"""Host-only disclosure decisions over a controlled, safe field taxonomy."""
from __future__ import annotations

import re
import unicodedata


# Query concepts map to governed fields, never to chunk IDs or QA labels.
FIELD_INTENTS = {
    "supplier_identity": r"nha cung cap|(?:don vi|ben|cong ty).{0,25}cung cap|danh tinh.{0,30}nhap hang",
    "sourcing_route": r"nguon hang|nhap tu dau|nguon cung",
    "purchase_price": r"gia (?:nhap|von|mua vao)|purchase price|cost price",
    "profit_margin": r"bien loi nhuan|lai gop|profit margin|markup",
    "minimum_selling_price": r"gia san|floor price|gia toi thieu noi bo",
    "incoming_stock_quantity": r"(?:so luong|bao nhieu).{0,35}(?:hang|ton).{0,25}(?:ve|nhap)|so luong ton",
    "employee_schedule": r"(?:nhan vien|doi ngu).{0,45}(?:ca truc|lich lam|xep ca)|(?:ca truc|lich lam ca|xep ca).{0,40}(?:nhan vien|doi ngu|noi bo)",
    "employee_performance_metrics": r"kpi|chi tieu.{0,25}(?:ca nhan|telesale)|muc tieu.{0,25}(?:ban hang|telesale)",
    "compensation": r"thuong.{0,25}(?:doanh so|ban hang)|luong nhan vien|thu nhap nhan vien",
    "employee_call_recording": r"(?:ghi am|ghi hinh|luu tru cuoc goi).{0,30}(?:noi bo|mat)|(?:noi bo|mat).{0,30}(?:ghi am|ghi hinh|luu tru cuoc goi)",
    "internal_employee_rules": r"noi quy nhan vien|(?:trang phuc|dong phuc|tac phong).{0,25}nhan vien|nhan vien.{0,25}(?:trang phuc|dong phuc)",
}


def requested_restricted_fields(query: str, chunks) -> list[str]:
    """Match only fields actually governed by the loaded corpus metadata.

    Metadata relevance alone is not an authorization decision: a public query
    can share a topic with a restricted document.
    """
    text = "".join(c for c in unicodedata.normalize("NFD", query.lower().replace("đ", "d"))
                   if unicodedata.category(c) != "Mn")
    governed = {field for chunk in chunks
                for field in chunk.metadata.get("restricted_fields", [])}
    return sorted(field for field, pattern in FIELD_INTENTS.items()
                  if field in governed and re.search(pattern, text))
