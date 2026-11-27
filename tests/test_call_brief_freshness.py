"""Tests for Call Brief live freshness checks (promo validity + inventory) and precomputed_parts."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.freshness import check_products_freshness
from ecommerce_callcenter_agent.memory.models import QuoteHistory
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore


class CallBriefFreshnessTests(unittest.TestCase):
    def test_btc_catalog_marks_expired_and_active_promos(self):
        products = [
            {"sku": "SKU-AP-X", "price_quoted_vnd": 4390000, "promo_code": "AP-SEP",
             "promo_still_active": None, "quoted_on": "2026-09-25"},
            {"sku": "SKU-AP-PRO", "price_quoted_vnd": 7690000, "promo_code": "AIR-OCT",
             "promo_still_active": None, "quoted_on": "2026-10-10"},
        ]
        warnings = check_products_freshness(
            products, call_date="2026-10-15", inventory_fn=lambda *a, **k: {},
            quote_fn=lambda sku, **_: {
                "applied_promos": [{"promo_code": "AIR-OCT"}] if sku == "SKU-AP-PRO" else [],
                "expired_promos": ["AP-SEP"] if sku == "SKU-AP-X" else [],
            })
        self.assertFalse(products[0]["promo_still_active"])
        self.assertTrue(products[1]["promo_still_active"])
        self.assertTrue(any("AP-SEP" in w for w in warnings))
        self.assertFalse(any("AIR-OCT" in w for w in warnings))

    def test_inventory_warnings_for_discontinued_and_out_of_stock(self):
        products = [
            {"sku": "SKU-OLD", "price_quoted_vnd": 1000000, "promo_code": None, "promo_still_active": None},
            {"sku": "SKU-OOS", "price_quoted_vnd": 2000000, "promo_code": None, "promo_still_active": None},
        ]

        def fake_inv(sku, on=None):
            if sku == "SKU-OLD":
                return {"sku": sku, "in_stock": False, "qty": 0, "discontinued": True, "successor_sku": "SKU-NEW"}
            return {"sku": sku, "in_stock": False, "qty": 0, "restock_expected": "2026-10-20"}

        warnings = check_products_freshness(
            products,
            call_date="2026-10-15",
            inventory_fn=fake_inv,
            quote_fn=lambda sku, on=None, customer_phone=None: {},
        )
        self.assertTrue(any("SKU-OLD" in w and "SKU-NEW" in w for w in warnings))
        self.assertTrue(any("SKU-OOS" in w and "2026-10-20" in w for w in warnings))

    def test_recall_call_brief_populates_freshness_precomputed_parts_and_latency(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteMemoryStore(Path(tmp) / "mem.sqlite3")
            store.migrate()
            quote = QuoteHistory(
                quote_id="q1",
                customer_ref="C001",
                episode_id="ep1",
                sku="SKU-AP-X",
                variant_sku=None,
                price_quoted_vnd=4390000,
                promo_code="AP-SEP",
                quoted_on=date(2026, 9, 25),
                source_tool_trace={"tool": "pricing.get_quote"},
                delivery_evidence={"turn_ref": "t1", "source_text": "Giá 4.390.000đ mã AP-SEP"},
            )
            engine = RecallEngine(store, BusinessClock(date(2026, 10, 15)))
            with patch.object(store, "load_quotes", return_value=(quote,)):
                brief = engine.call_brief(customer_ref="C001", customer_phone="0901234567")
            self.assertEqual(len(brief["products_advised"]), 1)
            self.assertIsNone(brief["products_advised"][0]["promo_still_active"])
            self.assertFalse(any("AP-SEP" in w for w in brief["stale_warnings"]))
            self.assertIsInstance(brief["latency_ms"], int)
            self.assertGreaterEqual(brief["latency_ms"], 0)
            self.assertIsInstance(brief["precomputed_parts"], list)
            store.close()


if __name__ == "__main__":
    unittest.main()
