"""verifier.bind_prices: a price stated for the wrong product is replaced by the right one.

Only where it is certain: the sentence names exactly one priced product and the call has
exactly one current price for it. Everything else is left to the checks that hold or rewrite
the reply. Sentences are written for these tests.
"""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.verifier import bind_prices
from tests.test_checkout import quote_pair

X, Y = "SKU-AP-X", "SKU-AP-Y"
PRICE_X, PRICE_Y = 4_890_000, 5_200_000


def state(*quotes):
    messages = [HumanMessage(content="Cho chị hỏi giá hai máy", additional_kwargs={"turn_id": "t1"})]
    for index, (sku, price) in enumerate(quotes):
        messages += quote_pair(f"c{index}", sku, price, "t1")
    return {"turn_id": "t1", "messages": messages, "call_date": "2026-10-16",
            "identity": {"status": "resolved"}, "call_brief": {}, "orchestration": {"tool_outcomes": []}}


class BindPricesTests(unittest.TestCase):
    def setUp(self):
        self.two = state((X, PRICE_X), (Y, PRICE_Y))

    def test_another_products_price_is_replaced_by_the_named_products(self):
        text, fixes = bind_prices("Dạ máy AirPure X hôm nay giá 5.200.000đ ạ.", self.two)
        self.assertEqual(text, "Dạ máy AirPure X hôm nay giá 4.890.000đ ạ.")
        self.assertEqual(fixes, [(PRICE_Y, PRICE_X)])

    def test_the_right_price_is_left_alone(self):
        sentence = "Dạ máy AirPure Y giá 5.200.000đ ạ."
        self.assertEqual(bind_prices(sentence, self.two), (sentence, []))

    def test_a_comparison_reference_does_not_own_the_subjects_price(self):
        correct = "AirPure Y có công suất dư, không sát mức tối đa như X, giá hôm nay 5.200.000đ."
        self.assertEqual(bind_prices(correct, self.two), (correct, []))
        wrong = correct.replace("5.200.000", "4.890.000")
        self.assertEqual(bind_prices(wrong, self.two), (correct, [(PRICE_X, PRICE_Y)]))

    def test_a_sentence_naming_both_products_is_a_comparison_and_untouched(self):
        sentence = "AirPure X giá 4.890.000đ, còn AirPure Y giá 5.200.000đ ạ."
        self.assertEqual(bind_prices(sentence, self.two), (sentence, []))

    def test_a_sentence_naming_no_product_is_untouched_when_several_are_priced(self):
        sentence = "Dạ giá hôm nay là 5.200.000đ ạ."
        self.assertEqual(bind_prices(sentence, self.two), (sentence, []))

    def test_amounts_that_are_not_the_price_are_untouched(self):
        for sentence in ("Máy AirPure X được giảm 310.000đ so với niêm yết ạ.",
                         "Máy AirPure X giao hàng phí 30.000đ nhé.",
                         "Dạ ngân sách 5.000.000đ thì máy AirPure X vẫn hợp ạ.",
                         "Hôm trước em báo máy AirPure X giá 5.100.000đ ạ."):
            with self.subTest(sentence=sentence):
                self.assertEqual(bind_prices(sentence, self.two), (sentence, []))

    def test_an_amount_with_no_source_after_a_price_word_is_replaced_when_one_product_is_priced(self):
        one = state((X, PRICE_X))
        text, fixes = bind_prices("Dạ máy AirPure X hôm nay chỉ còn 4.390.000đ thôi ạ.", one)
        self.assertEqual(text, "Dạ máy AirPure X hôm nay chỉ còn 4.890.000đ thôi ạ.")
        self.assertEqual(fixes, [(4_390_000, PRICE_X)])

    def test_two_current_prices_for_one_product_are_not_guessed(self):
        both = state((X, PRICE_X), (X, 4_590_000))
        sentence = "Dạ máy AirPure X giá 5.200.000đ ạ."
        self.assertEqual(bind_prices(sentence, both), (sentence, []))

    def test_nothing_priced_means_nothing_to_bind(self):
        none = state()
        sentence = "Dạ máy AirPure X giá 4.890.000đ ạ."
        self.assertEqual(bind_prices(sentence, none), (sentence, []))

    def test_only_the_wrong_sentence_changes(self):
        text, fixes = bind_prices(
            "Dạ em báo giá ạ. Máy AirPure X giá 5.200.000đ nhé. Chị cần em tư vấn thêm không ạ?",
            self.two)
        self.assertEqual(text, "Dạ em báo giá ạ. Máy AirPure X giá 4.890.000đ nhé. "
                               "Chị cần em tư vấn thêm không ạ?")
        self.assertEqual(len(fixes), 1)


    def test_a_code_with_digits_in_it_is_not_an_amount(self):
        # "OD600001" is an order code; its digits once read as 600.001 and were rewritten.
        for sentence in ("Dạ máy AirPure X giá 4.890.000đ, mã đơn là OD600001 ạ.",
                         "Dạ mã đơn OD600001 cho máy AirPure X ạ.",
                         "Dạ SKU-AP-X mã vận đơn VN1234567890 giá 4.890.000đ ạ."):
            with self.subTest(sentence=sentence):
                self.assertEqual(bind_prices(sentence, self.two), (sentence, []))


if __name__ == "__main__":
    unittest.main()
