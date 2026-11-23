"""Public policy search over MCP, using the existing RAG index and filters."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index
from ecommerce_callcenter_agent.rag.policy_payload import policy_payload
from ecommerce_callcenter_agent.rag.schemas import AccessContext, PolicyContext
from ecommerce_callcenter_agent.rag.search import PolicySearch
from ecommerce_callcenter_agent.rag.selected import (
    DEFAULT_INDEX, EmbeddingPolicySearch, SELECTED_MODEL, SELECTED_MODE,
)

mcp = FastMCP("rag")


def _settings(model: str | None, mode: str | None) -> tuple[str, str]:
    model = model or os.environ.get("SUDO_RAG_MCP_MODEL", SELECTED_MODEL)
    mode = mode or os.environ.get("SUDO_RAG_MCP_MODE", SELECTED_MODE)
    if model not in {"linked", "jina-v3", "bge-m3"}:
        raise ToolError(f"invalid_argument: unsupported RAG model {model!r}")
    if mode not in {"dense", "hybrid"} or (model == "linked" and mode != "hybrid"):
        raise ToolError(f"invalid_argument: unsupported RAG mode {mode!r} for {model}")
    return model, mode


@lru_cache(maxsize=8)
def _load_search(index: str, model: str, mode: str, revision=None):
    if model == "linked":
        return PolicySearch(index, method="linked")
    return EmbeddingPolicySearch(index, model=model, mode=mode)


def _search(model: str | None = None, mode: str | None = None):
    selected_model, selected_mode = _settings(model, mode)
    index = Path(os.environ.get("SUDO_RAG_INDEX", DEFAULT_INDEX))
    if index == Path(DEFAULT_INDEX):
        ensure_policy_index(index)
    try:
        stat = index.stat()
        revision = (stat.st_mtime_ns, stat.st_size)
    except FileNotFoundError:
        revision = None
    return _load_search(str(index), selected_model, selected_mode, revision)


@mcp.tool(
    name="policy_search",
    description=(
        "Tìm điều khoản chính sách và FAQ của shop. query là câu hỏi ngắn, giữ sản phẩm, "
        "ngày và điều kiện khách nêu. Không có kết quả thì không suy ra chính sách."
    ),
    meta={"visibility": "model_safe", "business_name": "policy.search"},
    tags={"model_safe", "policy"},
)
def policy_search(
    query: Annotated[str, Field(description="Policy search query")],
    source_query: Annotated[str, Field(description="Host supplied user question and eligible follow-up context")],
    call_date: Annotated[str, Field(description="Host supplied business date YYYY-MM-DD")],
    scope: Annotated[str, Field(description="Host supplied general or order scope")] = "general",
    order_created_at: Annotated[str | None, Field(description="Host verified order date")] = None,
    received_at: Annotated[str | None, Field(description="Host verified receipt date")] = None,
    requested_at: Annotated[str | None, Field(description="Host verified request date")] = None,
    model: Literal["jina-v3", "bge-m3", "linked"] | None = None,
    mode: Literal["hybrid", "dense"] | None = None,
) -> dict:
    if not query.strip() or len(query) > 1024:
        raise ToolError("invalid_argument: query must contain 1 to 1024 characters")
    if not source_query.strip() or len(source_query) > 2048:
        raise ToolError("invalid_argument: source_query must contain 1 to 2048 characters")
    # A model may rephrase terms for ranking, but may not manufacture a date
    # that changes which policy version is applicable.
    date_pattern = re.compile(r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}/\d{4}|\d{1,2}/\d{1,2})(?!\d)")
    if set(date_pattern.findall(query)) - set(date_pattern.findall(source_query)):
        raise ToolError("invalid_argument: query contains a date absent from source_query")
    try:
        context = PolicyContext(
            call_date=call_date, scope=scope,
            order_created_at=order_created_at, received_at=received_at,
            requested_at=requested_at,
        )
    except ValueError as exc:
        raise ToolError(f"invalid_argument: {exc}") from None
    # Keep the sourced question first so refusal and version rules see it, then
    # add the model's focused terms for ranking.
    selected_model, selected_mode = _settings(model, mode)
    result = _search(selected_model, selected_mode).search_policy(
        source_query + "\n" + query, context=context, top_k=5,
                                     access_context=AccessContext())
    return policy_payload(result, model=selected_model, mode=selected_mode)


if __name__ == "__main__":
    mcp.run(transport="stdio")
