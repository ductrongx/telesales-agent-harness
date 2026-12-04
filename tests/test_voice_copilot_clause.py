"""Price guard on a staff line that also mentions a gift or free shipping."""
import asyncio
import unittest

from ecommerce_callcenter_agent.voice.copilot import Copilot


async def _quote(sku, call_date):
    return {"sku": sku, "final_price_vnd": 5_200_000, "list_price_vnd": 5_200_000}


class ClauseScopedOtherAmountTests(unittest.TestCase):
    def check(self, text):
        return asyncio.run(Copilot(_quote).check(text, call_date="2026-10-15"))

    def test_gift_and_free_shipping_do_not_hide_a_wrong_price(self):
        alerts = self.check("Dạ, máy lọc không khí AirPure Y hôm nay giá 4.200.000đ ạ, "
                            "tặng kèm lõi lọc và miễn phí vận chuyển.")
        self.assertEqual([(a.said, a.expected) for a in alerts], [(4_200_000, "5.200.000 ₫")])

    def test_amount_in_a_fee_clause_is_still_skipped(self):
        self.assertEqual(self.check("Dạ AirPure Y phí vận chuyển 30.000đ ạ."), [])


if __name__ == "__main__":
    unittest.main()
