"""The exchange window is counted by the host: dates from the customer's words or the record, the
policy version from the day the order was created, the days by the calendar."""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.return_window import return_window


def state(*said, call_date="2026-10-27", orders=None):
    return {"call_date": call_date, "call_brief": {"orders": orders or []},
            "messages": [HumanMessage(content=text, additional_kwargs={"turn_id": f"t{i}"})
                         for i, text in enumerate(said, 1)]}


class ReturnWindowTests(unittest.TestCase):
    def test_a_received_date_in_numbers_or_spoken_words_gives_the_same_count(self):
        for words in ("Đôi giày chị nhận ngày 12/10, giờ muốn đổi màu",
                      "Đôi giày chị nhận ngày mười hai tháng mười, giờ muốn đổi màu"):
            with self.subTest(words=words):
                window = return_window(state(words))
                self.assertEqual((window["received_on"], window["days_since_received"]), ("2026-10-12", 15))
                self.assertFalse(window["within_window"])

    def test_inside_the_window(self):
        window = return_window(state("Đơn tạo ngày 22/10, em nhận ngày 24/10 nên muốn đổi size"))
        self.assertEqual((window["days_since_received"], window["within_window"]), (3, True))
        self.assertEqual(window["last_day_in_window"], "2026-10-31")

    def test_the_day_of_the_month_alone_is_the_latest_such_day(self):
        window = return_window(state("Anh nhận ngày mười lăm, giờ mang ngoài đường rồi"))
        self.assertEqual(window["received_on"], "2026-10-15")

    def test_the_order_created_before_the_cut_over_follows_the_earlier_policy(self):
        window = return_window(state("Đơn tạo ngày 30/09, nhận ngày 02/10, hôm nay đổi được không", call_date="2026-10-10"))
        self.assertEqual((window["policy_version"], window["window_days"], window["within_window"]),
                         ("2026-06", 14, True))
        window = return_window(state("Đơn tạo ngày 01/10, nhận ngày 03/10"))
        self.assertEqual((window["policy_version"], window["window_days"], window["within_window"]),
                         ("2026-10", 7, False))

    def test_the_created_date_comes_from_the_record_when_the_customer_does_not_say(self):
        orders = [{"order_id": "OD1", "date": "2026-09-20", "status": "delivered"}]
        window = return_window(state("Đơn OD1 chị nhận ngày 25/10 nhé", orders=orders))
        self.assertEqual((window["policy_version"], window["window_days"]), ("2026-06", 14))

    def test_a_received_date_without_a_created_date_answers_only_where_both_policies_agree(self):
        self.assertTrue(return_window(state("Nhận ngày 24/10"))["within_window"])           # 3 days
        self.assertFalse(return_window(state("Nhận ngày 12/10"))["within_window"])          # 15 days
        between = return_window(state("Nhận ngày 18/10"))                                    # 9 days
        self.assertIsNone(between["within_window"])
        self.assertIn("hỏi khách ngày tạo đơn", between["note"])

    def test_without_a_received_date_there_is_no_answer(self):
        self.assertIsNone(return_window(state("Chị muốn đổi size đôi giày hôm trước")))
        self.assertIsNone(return_window(state("Nhận ngày 30/10", call_date="2026-10-27")))

    def test_a_received_date_before_the_cut_over_needs_no_created_date(self):
        window = return_window(state("Chị nhận hàng ngày 20/09"))
        self.assertEqual((window["policy_version"], window["window_days"], window["within_window"]),
                         ("2026-06", 14, False))


if __name__ == "__main__":
    unittest.main()
