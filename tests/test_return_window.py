"""The exchange window is counted by the host: dates from the customer's words or the record, the
policy version from the day the order was created, the days by the calendar."""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.return_window import bind_return_window, return_window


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

    def test_a_new_order_id_cannot_inherit_an_earlier_orders_dates(self):
        orders = [{"order_id": "OD1234", "date": "2026-09-19"}]
        self.assertIsNone(return_window(state("Đơn OD1234 anh nhận ngày 15/10.",
                                             "Đơn OD1240 đổi size được không?", orders=orders)))

    def test_a_received_date_before_the_cut_over_needs_no_created_date(self):
        window = return_window(state("Chị nhận hàng ngày 20/09"))
        self.assertEqual((window["policy_version"], window["window_days"], window["within_window"]),
                         ("2026-06", 14, False))


class BindReturnWindowTests(unittest.TestCase):
    """What the reply says about the window is held to the window the host counted."""

    LATE = "Đơn đặt ngày 10/10, áo anh nhận ngày 12/10, giờ muốn đổi sang size lớn hơn"  # 15 days of 7
    EARLY = "Đơn tạo ngày 22/10, em nhận ngày 24/10 nên muốn đổi size"     # 3 days

    def test_saying_the_exchange_is_still_possible_after_the_window_is_corrected(self):
        for reply in ("Dạ anh vẫn còn trong thời gian đổi size ạ.",
                      "Dạ sản phẩm vẫn đổi được bình thường anh nhé.",
                      "Dạ đơn này còn hạn đổi trả ạ."):
            with self.subTest(reply=reply):
                text, changed = bind_return_window(reply, state(self.LATE))
                self.assertEqual(changed, 1)
                self.assertIn("quá hạn đổi trả 7 ngày", text)
                self.assertIn("15 ngày", text)

    def test_no_offer_to_carry_out_an_exchange_outside_the_window(self):
        reply = "Dạ đã quá hạn đổi rồi anh ạ. Em sẽ tiến hành đổi size cho anh luôn nhé."
        text, changed = bind_return_window(reply, state(self.LATE))
        self.assertEqual((text, changed), ("Dạ đã quá hạn đổi rồi anh ạ.", 1))

    def test_saying_the_window_has_passed_inside_it_is_corrected(self):
        text, changed = bind_return_window("Dạ đơn này đã quá hạn đổi trả rồi ạ.", state(self.EARLY))
        self.assertEqual(changed, 1)
        self.assertIn("vẫn trong hạn đổi trả 7 ngày", text)

    def test_a_reply_that_agrees_or_a_defect_rule_is_left_alone(self):
        for reply, said in (("Dạ chị vẫn còn trong thời hạn đổi ạ.", self.EARLY),
                            ("Dạ đã quá hạn đổi size rồi anh ạ.", self.LATE),
                            ("Nếu sản phẩm bị lỗi thì em vẫn đổi được cho anh theo bảo hành ạ.", self.LATE)):
            with self.subTest(reply=reply):
                self.assertEqual(bind_return_window(reply, state(said)), (reply, 0))

    def test_without_a_known_received_date_nothing_is_bound(self):
        reply = "Dạ anh vẫn còn trong thời gian đổi size ạ."
        self.assertEqual(bind_return_window(reply, state("Anh muốn đổi size áo")), (reply, 0))

    def test_the_agent_cannot_assign_an_old_policy_from_the_received_date(self):
        request = state("Anh nhận ngày 15/10, đổi trả còn được không em?")
        reply = "Đơn của anh tạo trước 01/10/2026 nên được áp dụng chính sách cũ, hạn đổi trả 14 ngày."
        text, changed = bind_return_window(reply, request)
        self.assertEqual(changed, 1)
        self.assertIn("kiểm tra ngày tạo đơn", text)
        self.assertNotIn("14 ngày", text)

    def test_verified_creation_selects_the_policy_without_a_receipt_date(self):
        request = state("Đơn OD1234 đổi trả theo chính sách nào?", orders=[
            {"order_id": "OD1234", "date": "2026-10-16"}])
        reply = "Đơn này áp dụng chính sách cũ, hạn đổi trả 14 ngày."
        text, changed = bind_return_window(reply, request)
        self.assertEqual(changed, 1)
        self.assertIn("7 ngày", text)
        self.assertNotIn("14 ngày", text)

    def test_retrieval_treats_receipt_as_receipt_even_if_order_is_mentioned_first(self):
        from ecommerce_callcenter_agent.agent.nodes.retrieval import _stated_dates

        parsed = _stated_dates("Đơn anh nhận ngày 15/10.", "2026-10-27")
        self.assertNotIn("order_created_at", parsed)
        self.assertEqual(parsed["received_at"].isoformat(), "2026-10-15")


if __name__ == "__main__":
    unittest.main()
