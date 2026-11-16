"""Fuzzy product search over the BTC mock catalog, exposed to the model over stdio.

Unlike the exact ``catalog.search`` business tool, this server ranks the catalog by
BM25 + character n-gram overlap so a mis-heard or phonetically varied product mention
still surfaces the right SKU. The model sees only a short candidate list, never the
full catalog.
"""
from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ecommerce_callcenter_agent.catalog.search import ProductSearch, default_search

SERVER_NAME = "product"

mcp = FastMCP(SERVER_NAME)

# One index for the whole server lifetime; the catalog is static.
_SEARCH: ProductSearch = default_search()


@mcp.tool(description="Fuzzy-search the product catalog; returns ranked SKU candidates for a spoken product mention.")
def product_search(
    query: Annotated[str, Field(description="Spoken product name/brand/model as transcribed (may be mis-heard)")],
    top_k: Annotated[int, Field(ge=1, le=10, description="Number of candidates to return")] = 5,
) -> dict:
    if not query.strip() or len(query) > 1024:
        return {"items": []}
    return {"items": _SEARCH.search(query, top_k=top_k)}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
