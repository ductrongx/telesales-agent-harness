"""A price belongs to the product named before it, even when the sentence names two."""
import unittest
from unittest import mock

from ecommerce_callcenter_agent.agent import verifier

PRICED = {"SKU-AP-X": {4890000}, "SKU-AP-FLT-X": {690000}}


def wrong(reply):
    with mock.patch.object(verifier, "_prices_by_product", return_value=PRICED):
        return [claim.value for claim in verifier.misattributed_prices(reply, {})]


class MisattributedPriceTests(unittest.TestCase):
    def test_the_accessory_price_given_as_the_machine_total(self):
        reply = ("Tổng cộng cho máy lọc không khí AirPure X là 690.000đ, "
                 "đã bao gồm quà tặng màng lọc thay thế.")
        self.assertEqual(wrong(reply), [690000])

    def test_each_price_after_its_own_product_stands(self):
        for reply in ("Máy lọc không khí AirPure X giá 4.890.000đ, màng lọc thay thế giá 690.000đ.",
                      "Màng lọc thay thế giá 690.000đ ạ.",
                      "Tặng kèm màng lọc thay thế trị giá 690.000đ khi mua máy lọc không khí AirPure X."):
            with self.subTest(reply=reply):
                self.assertEqual(wrong(reply), [])

    def test_a_name_both_products_share_decides_nothing(self):
        self.assertEqual(wrong("AirPure X giá 690.000đ ạ."), [])


if __name__ == "__main__":
    unittest.main()
