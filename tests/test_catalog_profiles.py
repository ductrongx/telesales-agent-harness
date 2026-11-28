"""Offline M2 catalog generation and profile integration."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastmcp import Client

from ecommerce_callcenter_agent.agent.advice import candidates
from ecommerce_callcenter_agent.agent.catalog_adapter import search_catalog
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.catalog import provider
from ecommerce_callcenter_agent.catalog.search import default_search
from ecommerce_callcenter_agent.mcp_servers import product_server
from ecommerce_callcenter_agent.perception.sku_reading import normalize_sku_value
from ecommerce_callcenter_agent.simulator.runner import product_names
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, TrustedContext
from ecommerce_callcenter_agent.voice.itn import catalog_codes
from ecommerce_callcenter_agent.voice.service import catalog_product_name
from scripts.dataset.generate_catalog import TEMPLATES, compare, generate, normalized


class CatalogGenerationTests(unittest.TestCase):
    def test_reproducibility_and_btc_preservation(self):
        source = provider.read_catalog_source(provider.BTC_CATALOG)
        templates = provider.read_catalog_source(TEMPLATES)
        first = generate(source, templates, 42, 60)
        self.assertEqual(first, generate(source, templates, 42, 60))
        alternative = generate(source, templates, 123, 60)
        self.assertNotEqual(first["products.json"], alternative["products.json"])
        self.assertEqual(first["products.json"], (provider.CATALOG_EXPORT / "products.json").read_bytes())
        base = json.loads(source)["products"]
        for run in (first, alternative):
            synthetic = json.loads(run["synthetic_products.json"])["products"]
            merged = json.loads(run["products.json"])["products"]
            self.assertEqual(merged[:40], base)
            self.assertEqual(merged[40:], synthetic)
            self.assertEqual(len({p["category"] for p in synthetic}), 60)
            codes = [sku for p in merged for sku in
                     [p["sku"], *(v["variant_sku"] for v in p["variants"])]]
            self.assertEqual(len(codes), len(set(map(normalized, codes))))
            self.assertEqual(json.loads(run["validation.json"])["distribution"],
                             {"gia-dung": 20, "thoi-trang": 20, "me-be": 20})

    def test_comparison_detects_normalized_and_phonetic_collisions(self):
        limits = {"min_edit_distance": 3, "max_token_similarity": .6, "min_phonetic_distance": 2}
        normalized_pair = compare("SKU-TEST-12", "SKU-TE-ST12", limits)
        self.assertIn("normalized_duplicate", normalized_pair["rejection_reasons"])
        phonetics = compare("SKU-FIN-12", "SKU-VAN-12", limits)
        self.assertEqual(phonetics["phonetic_distance"], 0)
        self.assertIn("phonetic_distance", phonetics["rejection_reasons"])

    def test_impossible_threshold_has_bounded_failure(self):
        templates = json.loads(provider.read_catalog_source(TEMPLATES))
        templates["validation"].update(min_edit_distance=100, max_attempts_per_type=1)
        with self.assertRaisesRegex(ValueError, "failed after 1 attempts"):
            generate(provider.read_catalog_source(provider.BTC_CATALOG),
                     provider.encode_catalog(templates), 42, 60)

    def test_configuration_missing_mode_invalid_mode_and_missing_extended(self):
        with patch.dict(os.environ), patch.object(provider, "catalog_settings", return_value={}):
            os.environ.pop(provider.MODE_ENV, None)
            self.assertEqual(provider.active_catalog().mode, "btc")
            os.environ[provider.MODE_ENV] = "unsupported"
            with self.assertRaisesRegex(ValueError, "expected btc or extended"):
                provider.active_catalog()
            os.environ[provider.MODE_ENV] = "extended"
            with patch.object(provider, "SYNTHETIC_CATALOG", Path("missing-synthetic-products.json")):
                with self.assertRaisesRegex(FileNotFoundError, "generate_catalog.py"):
                    provider.active_catalog()


class CatalogRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_btc_extended_btc_through_mcp_and_local_consumers(self):
        synthetic = json.loads(provider.SYNTHETIC_CATALOG.read_bytes())["products"]
        with patch.dict(os.environ, {provider.MODE_ENV: "extended"}):
            extended = provider.active_catalog()
        self.assertEqual(extended.hash, provider.sha256((provider.CATALOG_EXPORT / "products.json").read_bytes()))
        before = provider.BTC_CATALOG.read_bytes()
        sample = synthetic[0]
        sku, name = sample["sku"], sample["name"]
        on = "2026-10-15"
        original_resolver = original_search = order_id = None
        db = Path("agent.sqlite3")
        for mode in ("btc", "extended", "btc"):
            with self.subTest(mode=mode), patch.dict(os.environ):
                if mode == "btc":
                    os.environ.pop(provider.MODE_ENV, None)
                else:
                    os.environ[provider.MODE_ENV] = "extended"
                catalog = provider.active_catalog()
                products = catalog.products()
                resolver, index = default_resolver(), default_search()
                is_extended = mode == "extended"
                self.assertEqual(catalog.mode, mode)
                self.assertEqual(len(products), 100 if is_extended else 40)
                self.assertEqual(len(resolver._variant_parent), 96)
                self.assertEqual(normalize_sku_value(sku.replace("-", "")), sku if is_extended else None)
                self.assertEqual(sku in candidates(name, ""), is_extended)
                self.assertEqual(sku in {p["sku"] for p in index.products}, is_extended)
                self.assertEqual(sku in catalog_codes(), is_extended)
                self.assertEqual(catalog_product_name(sku), name if is_extended else None)
                self.assertEqual(product_names().get(sku), name if is_extended else None)
                self.assertEqual(provider.catalog_db_path(db, catalog) == db, not is_extended)
                if not is_extended:
                    if original_resolver is None:
                        original_resolver, original_search = resolver, index
                    else:
                        self.assertIs(resolver, original_resolver)
                        self.assertIs(index, original_search)
                async with Client(product_server.mcp) as product_mcp:
                    results = (await product_mcp.call_tool("product_search", {"query": name})).data
                    self.assertEqual(sku in {p["sku"] for p in results["items"]}, is_extended)
                async with CommerceMCPClient.from_config(provider.ROOT / "configs/mcp.json") as commerce:
                    for product in products:
                        code = product["sku"]
                        result = await commerce.call_tool("catalog_search", {"sku": code})
                        self.assertTrue(result.ok)
                        self.assertEqual(result.data["items"][0]["sku"], code)
                        self.assertEqual(resolver.product(code), product)
                        for variant in product["variants"]:
                            variant_code = variant["variant_sku"]
                            lookup = await commerce.call_tool("catalog_search", {"sku": variant_code})
                            self.assertTrue(lookup.ok, lookup.error)
                            self.assertEqual(lookup.data["items"][0]["sku"], code)
                            self.assertEqual(resolver.variant(variant_code), variant)
                    result = await commerce.call_tool("catalog_search", {"sku": sku})
                    self.assertEqual(result.data["total"], int(is_extended))
                    if order_id and not is_extended:
                        result = await commerce.call_tool("order_status", {"order_id": order_id})
                        self.assertEqual(result.data["orders"], [])
                    if not is_extended:
                        continue
                    adapted, _ = await search_catalog(commerce, {"query": name}, {}, timeout=10,
                                                       correlation_id="m2-advice")
                    self.assertEqual(adapted.data["items"][0]["attributes"], sample["attributes"])
                    for product in synthetic:
                        code = product["sku"]
                        self.assertEqual(normalize_sku_value(code.replace("-", "")), code)
                        stock = await commerce.call_tool("inventory_check", {"sku": code, "on": on})
                        quote = await commerce.call_tool("pricing_get_quote", {"sku": code, "on": on})
                        self.assertEqual(stock.data["qty"], product["stock"])
                        self.assertEqual(quote.data["list_price_vnd"], product["list_price_vnd"])
                        promos = {p["promo_code"] for p in quote.data["applied_promos"]}
                        self.assertIn("COD-0", promos)
                        expected_shipping = product["category"].startswith("me-be/") and product["list_price_vnd"] >= 500_000
                        self.assertEqual("MOM-FREESHIP" in promos, expected_shipping)
                    quote = await commerce.call_tool("pricing_get_quote", {"sku": sku, "on": on})
                    basket = await commerce.call_tool("pricing_quote_order", {
                        "lines": [{"sku": code, "qty": 1} for code in ("SKU-AP-X", sku)], "on": on,
                    })
                    self.assertTrue(basket.ok, basket.error)
                    self.assertEqual([unit["sku"] for unit in basket.data["units"]], ["SKU-AP-X", sku])
                    phone = "0000000000"
                    order = await commerce.call_tool("order_create", {
                        "sku": sku, "on": on, "customer_phone": phone,
                        "price_vnd": quote.data["final_price_vnd"], "address": "Ho Chi Minh",
                    }, trusted_context=TrustedContext("offline M2 fixture"))
                    self.assertTrue(order.ok, order.error)
                    self.assertEqual(order.data.get("status"), "created", order.data)
                    order_id = order.data["order_id"]
                    status = await commerce.call_tool("order_status", {
                        "order_id": order_id, "customer_phone": phone,
                    }, trusted_context=TrustedContext("offline M2 fixture"))
                    self.assertEqual(status.data["orders"][0]["sku"], sku)
        self.assertEqual(provider.BTC_CATALOG.read_bytes(), before)
