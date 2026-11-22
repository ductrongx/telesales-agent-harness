"""What an extracted value must be grounded in before it can reach memory.

Public J058: "mẫu nào giá mềm hơn RunLite Một" was stored as interest in HikePro (a catalog
candidate the customer never named), and "size bốn mươi ba" as size XL. The next call then
quoted the wrong shoe for "đôi em tư vấn hôm trước".
"""
import unittest

from ecommerce_callcenter_agent.perception.extract import _sounds_like_evidence


class CandidateNameTests(unittest.TestCase):
    def test_a_misheard_name_still_maps_to_its_catalog_name(self):
        self.assertTrue(_sounds_like_evidence("Pigeon", "bình sữa Pison loại nào tốt"))
        self.assertTrue(_sounds_like_evidence("AirPure Y", "máy ê a pure y"))

    def test_a_product_the_customer_never_named_is_not_grounded(self):
        self.assertFalse(_sounds_like_evidence(
            "Giày trekking HikePro", "Bên em có mẫu nào giá mềm hơn RunLite Một không em?"))


class SizeEvidenceTests(unittest.TestCase):
    def unusable(self, value, text):
        from ecommerce_callcenter_agent.perception.extract import _unusable
        from ecommerce_callcenter_agent.agent.contracts import Entity

        entity = Entity(name="size", value=value, source_turn_id="t1",
                        source_text=text)
        return _unusable(entity, {"t1": [(text, "customer")]})

    def test_a_spoken_size_grounds_its_digits(self):
        self.assertIsNone(self.unusable("43", "còn size bốn mươi ba không ạ"))
        self.assertIsNone(self.unusable("M", "lấy size M nhé"))

    def test_a_size_the_customer_did_not_say_is_refused(self):
        self.assertEqual(self.unusable("XL", "còn size bốn mươi ba không ạ"),
                         "size không có trong lời khách")


if __name__ == "__main__":
    unittest.main()
