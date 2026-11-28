"""Load an independent BTC business oracle using the requested catalog snapshot."""
from __future__ import annotations

import importlib.util
from contextlib import ExitStack
from pathlib import Path
from types import ModuleType

from ecommerce_callcenter_agent.catalog.provider import ROOT, Catalog

BTC_REFERENCE = ROOT / "dataset/btc/eval/mock_tools.py"


def load_reference(path: Path = BTC_REFERENCE, *, catalog: Catalog | None = None) -> ModuleType:
    target = path.resolve()
    if not target.is_file():
        raise FileNotFoundError(f"BTC reference module not found at {target}")
    spec = importlib.util.spec_from_file_location("ecca_btc_mock_tools", target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load BTC reference module from {target}")
    module = importlib.util.module_from_spec(spec)
    # The reference bootstrap opens JSON files without context managers.
    with ExitStack() as handles:
        module.open = lambda *args, **kwargs: handles.enter_context(open(*args, **kwargs))
        spec.loader.exec_module(module)
    del module.open
    if catalog is not None and catalog.mode == "extended":
        products = catalog.products()
        if products[:40] != module.PRODUCTS:
            raise ValueError("Extended catalog is incompatible with the commerce reference catalog")
        module.PRODUCTS = products
        module._BY_SKU = {p["sku"]: p for p in products}
        module._VAR = {v["variant_sku"]: (p, v) for p in products for v in p["variants"]}
    return module
