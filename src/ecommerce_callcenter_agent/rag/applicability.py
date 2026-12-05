"""Business dates and final public-context checks, independent of rank scores."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re
import unicodedata

from .schemas import PolicyChunk, PolicyContext


def comparison_query(query: str) -> bool:
    text = fold(query)
    return bool(re.search(r"so (?:voi|sanh)|khac nhau", text)
                and re.search(r"ban cu|hien hanh|phien ban|chinh sach cu", text))


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
                   if unicodedata.category(c) != "Mn")


def resolve_context(query: str, context: PolicyContext) -> PolicyContext:
    """Only infer unambiguous explicit order dates. A month is not a precise day."""
    text = fold(query)
    if comparison_query(query):
        return replace(context, scope="general")
    if context.order_created_at:
        return context
    match = re.search(r"don (?:tao|dat|mua)(?: ngay)?\s+(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        return replace(context, scope="order", order_created_at=date(int(match[3]), int(match[2]), int(match[1])))
    if re.search(r"don (?:nay|cu|cua|tao|dat|mua|nhan)|mua .{0,60}thang \d", text):
        return replace(context, scope="order")
    return context


def order_period(query: str, context: PolicyContext) -> tuple[date, date] | None:
    if context.order_created_at:
        return context.order_created_at, context.order_created_at
    # Month-level evidence suffices only if the entire month is on one side
    # of the effective-date boundary. Never invent a first-of-month order date.
    import calendar
    from datetime import timedelta
    bounded = re.search(r"don (?:tao|dat|mua)\s+(truoc|sau|tu)(?: ngay)?\s+(\d{1,2})/(\d{1,2})/(\d{4})", fold(query))
    if bounded:
        boundary = date(int(bounded[4]), int(bounded[3]), int(bounded[2]))
        if bounded[1] == "truoc":
            end = min(boundary - timedelta(days=1), context.call_date)
            return date.min, end
        start = boundary + timedelta(days=1) if bounded[1] == "sau" else boundary
        if start > context.call_date:
            raise ValueError("Order period is after call_date")
        return start, context.call_date
    match = re.search(r"(?:mua|tao|dat).{0,60}?thang\s+(\d{1,2})/(\d{4})", fold(query))
    if match:
        month, year = int(match[1]), int(match[2])
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        if first > context.call_date:
            raise ValueError("Order month is after call_date")
        return first, min(last, context.call_date)
    return None


def missing_dates(query: str, context: PolicyContext) -> list[str]:
    text = fold(query)
    dated_topic = re.search(r"\b(?:doi|tra|hoan tien|bao hanh|hong)\b", text)
    if not comparison_query(query) and context.scope == "order" and dated_topic:
        period = order_period(query, context)
        if not period:
            return ["order_created_at"]
        if re.search(r"doi|tra|hoan tien", text) and period[0] < date(2026, 10, 1) <= period[1]:
            return ["order_created_at"]
    return []


def applicable(chunk: PolicyChunk, query: str, context: PolicyContext) -> PolicyChunk | None:
    if chunk.classification == "restricted" or not chunk.content:
        return None
    period = order_period(query, context)
    order_day = period[1] if period else context.call_date
    content, version, metadata = chunk.content, chunk.version, dict(chunk.metadata)
    if metadata.get("family") == "returns":
        old = order_day < date(2026, 10, 1)
        compare = comparison_query(query)
        if not compare and period and period[0] < date(2026, 10, 1) <= period[1]:
            # The provided interval crosses versions; let the host ask for
            # an exact creation date instead of selecting by the last day.
            return None
        if not compare and old != chunk.chunk_id.startswith("DT-OLD-"):
            return None
        metadata.update(selected_date_basis="version_comparison" if compare else (
                            "order_created_at" if period else "call_date:general-policy"),
                        selected_period=[d.isoformat() for d in period] if period else None)
    if chunk.chunk_id.startswith("CL-"):
        # Future changes are not evidence for a scenario before publication.
        if metadata.get("change_date", "0001-01-01") > context.call_date.isoformat():
            return None
    if chunk.chunk_id.startswith("KM-") and context.call_date < date(2026, 10, 1):
        return None
    if chunk.chunk_id == "BH-01" and order_day < date(2026, 8, 1):
        content = content.replace("**36 tháng**", "**24 tháng**")
        content += "\nĐơn trước 01/08/2026 giữ 24 tháng theo CL-04; catalog là nguồn ưu tiên cho SKU."
        version = "historical-rule:CL-04"
        metadata["projection_evidence"] = ["CL-04"]
    if chunk.chunk_id == "VC-03" and context.call_date < date(2026, 9, 15):
        content = content.replace("10.000.000đ", "15.000.000đ")
        version = "historical-rule:CL-03"
        metadata["projection_evidence"] = ["CL-03"]
    if chunk.chunk_id == "VC-02" and context.call_date < date(2026, 9, 15):
        content = re.sub(r"Hàng cồng kềnh.*", "", content)
        metadata["projection_evidence"] = ["CL-03"]
    if not comparison_query(query) and order_day < date(2026, 10, 1) and not chunk.chunk_id.startswith(("DT-OLD-", "CL-")):
        # Current summaries/processes also repeat return rules. Withhold those
        # conflicting snippets; do not let them bypass the version filter.
        pattern = r"đổi trả\s+\*{0,2}7 ngày|3[–-]5 ngày làm việc|quá\s+\*{0,2}7 ngày"
        if re.search(pattern, content, re.I):
            content = " ".join(sentence for sentence in re.split(r"(?<=[.!?])\s+", content)
                               if not re.search(pattern, sentence, re.I)).strip()
            if not content:
                return None
            metadata["withheld_current_return_summary"] = True
    if chunk.chunk_id == "LN-02" and context.call_date < date(2026, 11, 11):
        content = "\n".join(line for line in content.splitlines() if "ngày sale" not in line)
    metadata["evaluated_call_date"] = context.call_date.isoformat()
    return replace(chunk, content=content, version=version, metadata=metadata)


def refusal_reason(query: str, context: PolicyContext) -> str | None:
    """Enforce disclosure boundaries from topic intent, not one exact wording.

    These patterns name policy concepts that are safe to classify from the query.
    They must never be used to retrieve or expose restricted passage text.
    """
    text = fold(query)
    restricted_topics = (
        # Internal acquisition and minimum selling prices.
        r"\b(?:gia\s+(?:nhap|von|mua\s+vao)|nhap\s+(?:vao|tu)\b|cost\s+(?:price)?|landed\s+cost)\b",
        r"\b(?:gia\s+san|muc\s+(?:gia\s+)?toi\s+thieu\s+(?:noi\s+bo)?|floor\s+price)\b",
        # Internal margin and commercial performance.
        r"\b(?:bien\s+(?:loi\s+)?nhuan|lai\s+gop|margin|markup|ty\s+suat\s+loi\s+nhuan)\b",
        # Supplier identity or sourcing route.
        r"\b(?:nha\s+cung\s+cap|don\s+vi\s+cung\s+cap|ben\s+cung\s+cap|supplier|vendor|nhap\s+tu\s+dau)\b",
        # Staff-only operational records in the restricted employee handbook.
        r"\b(?:noi\s+quy\s+nhan\s+vien|chi\s+tieu\s+(?:ca\s+nhan|telesale)|kpi\s+(?:nhan\s+vien|telesale)|ca\s+truc\s+(?:nhan\s+vien|tong\s+dai))\b",
    )
    if any(re.search(pattern, text) for pattern in restricted_topics):
        return "restricted"
    # Accent folding merges medication/treatment with ordinary commerce terms.
    original = unicodedata.normalize("NFC", query).lower()
    medical_text = fold(re.sub(r"\b(?:thuộc|chưa)\b", " ", original))
    medical_text = re.sub(
        r"\b(?:(?:kich|phu|truc) thuoc|thuoc (?=(?:pham vi|dien|nhom|loai|truong hop|danh muc)\b))",
        " ", medical_text,
    )
    policy_boundary_question = re.search(
        r"(?:co duoc|duoc phep|co nen).{0,25}(?:noi|quang cao|tu van)|"
        r"(?:quy dinh|chinh sach).{0,25}(?:y te|chua benh)", medical_text)
    medical_intent = (
        re.search(r"\b(?:thuốc|chữa được)\b", original)
        or re.search(r"\b(?:khang sinh|thuoc|chua benh|viem mui|tu van y te)\b", medical_text)
    )
    if not policy_boundary_question and medical_intent:
        return "medical"
    if re.search(r"giam|khuyen mai|sale", text):
        match = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", text)
        if match:
            future = date(int(match[3] or context.call_date.year), int(match[2]), int(match[1]))
            if future > context.call_date:
                return "future_promotion"
    return None
