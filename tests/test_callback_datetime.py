"""perception.datetimes.callback_slot: one callback moment from the customer's words, or none.

Sentences are written for these tests, not taken from any scenario. Expected dates are
computed from the call date, so the cases hold whatever weekday the call falls on.
"""
import unittest
from datetime import date, timedelta

from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot, callback_slot

CALL = "2026-11-04"
TODAY = date.fromisoformat(CALL)


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def next_weekday(weekday: int) -> str:
    ahead = (weekday - TODAY.weekday()) % 7 or 7
    return day(ahead)


class SlotTests(unittest.TestCase):
    def slot(self, text):
        return callback_slot(text, CALL)

    def test_a_day_and_an_hour_make_one_moment(self):
        cases = {
            "3 giờ chiều mai em gọi chị nhé": f"{day(1)}T15:00",
            "Mai tầm 10h gọi anh nha": f"{day(1)}T10:00",
            "ok e, 4h chiều mai a rảnh": f"{day(1)}T16:00",
            "tối nay 8 giờ em gọi lại được không": None,  # a question about it: still one moment
            "ngày kia lúc 14:30 nhé": f"{day(2)}T14:30",
            "chiều nay 5h nhé em": f"{day(0)}T17:00",
            "9 giờ rưỡi sáng ngày mốt": f"{day(2)}T09:30",
        }
        for text, expected in cases.items():
            if expected is None:
                continue
            with self.subTest(text=text):
                self.assertEqual(self.slot(text), Slot(expected))
        self.assertEqual(self.slot("tối nay 8 giờ em gọi lại được không"), Slot(f"{day(0)}T20:00"))

    def test_weekdays_and_dates(self):
        saturday = 5
        if TODAY.weekday() != saturday:
            self.assertEqual(self.slot("3h chiều thứ Bảy gọi chị"),
                             Slot(f"{next_weekday(saturday)}T15:00"))
            self.assertEqual(self.slot("t7 3h chiều nhé"), Slot(f"{next_weekday(saturday)}T15:00"))
        monday_next_week = day(7 - TODAY.weekday())
        self.assertEqual(self.slot("10h sáng thứ Hai tuần sau"), Slot(f"{monday_next_week}T10:00"))
        self.assertEqual(self.slot("gọi lại ngày 20/11 lúc 2 giờ chiều"), Slot("2026-11-20T14:00"))

    def test_a_date_already_past_this_year_is_next_year(self):
        self.assertEqual(self.slot("5/1 lúc 10h sáng"), Slot("2027-01-05T10:00"))

    def test_hours_said_without_morning_or_evening(self):
        self.assertEqual(self.slot("mai 2h gọi chị"),
                         Ambiguous((f"{day(1)}T02:00",), "outside_callback_hours"))
        self.assertEqual(self.slot("mai 11h em gọi"), Slot(f"{day(1)}T11:00"))
        self.assertEqual(self.slot("mai 12 giờ nhé"), Slot(f"{day(1)}T12:00"))
        self.assertEqual(self.slot("8h mai gọi anh"), Slot(f"{day(1)}T08:00"))
        self.assertEqual(self.slot("9 giờ mai"), Slot(f"{day(1)}T09:00"))
        for text in ("21 giờ mai", "9 giờ tối mai"):
            self.assertEqual(self.slot(text),
                             Ambiguous((f"{day(1)}T21:00",), "outside_callback_hours"))

    def test_typed_shorthands(self):
        self.assertEqual(self.slot("mai 10g nha"), Slot(f"{day(1)}T10:00"))
        self.assertEqual(self.slot("mai 9h30 sáng"), Slot(f"{day(1)}T09:30"))

    def test_an_already_normalised_transcript(self):
        self.assertEqual(self.slot("10:00 2026-11-05 em gọi chị"), Slot("2026-11-05T10:00"))

    def test_incomplete_or_vague_is_not_a_moment(self):
        for text in ("chiều mai gọi nhé", "để chị suy nghĩ rồi gọi lại sau", "cuối tuần nhé em",
                     "chị chờ 2 tiếng nữa nhé"):
            with self.subTest(text=text):
                self.assertIsNone(self.slot(text))

    def test_a_clock_time_alone_is_not_a_moment(self):
        # No day was said: the workflow keeps the clock and asks for the day, never today.
        self.assertIsNone(self.slot("3 giờ chiều gọi chị"))
        self.assertIsNone(self.slot("sau 6h em liên hệ anh nhé"))
        self.assertEqual(self.slot("chiều nay 3 giờ gọi chị"), Slot(f"{day(0)}T15:00"))

    def test_a_time_window_is_not_one_moment(self):
        for text in ("mai khoảng 2 tới 4 giờ chiều chị rảnh", "từ 9-11h sáng mai gọi anh"):
            with self.subTest(text=text):
                self.assertNotIsInstance(self.slot(text), Slot)
        self.assertEqual(self.slot("từ 2 đến 4 giờ mai"),
                         Ambiguous((f"{day(1)}T02:00", f"{day(1)}T04:00"), "time_window"))

    def test_two_moments_are_ambiguous(self):
        self.assertIsInstance(self.slot("mai hoặc ngày kia, 3h chiều"), Ambiguous)
        self.assertIsInstance(self.slot("mai 3h hoặc 5h chiều"), Ambiguous)

    def test_a_name_is_not_a_day(self):
        # "Mai" is the caller's name here, not tomorrow: no day was said at all.
        self.assertIsNone(self.slot("chị Mai gọi lúc 3h chiều"))
        self.assertEqual(self.slot("chị Mai gọi lúc 3h chiều mai"), Slot(f"{day(1)}T15:00"))

    def test_a_day_counted_from_today(self):
        cases = {
            "sau hai ngày anh gọi lại lúc 3 giờ chiều": f"{day(2)}T15:00",
            "4 hôm nữa tầm 10 giờ sáng em gọi chị": f"{day(4)}T10:00",
            "một tuần nữa 9h sáng gọi giúp anh": f"{day(7)}T09:00",
            "3 ngày tới khoảng 4 giờ chiều": f"{day(3)}T16:00",
        }
        for text, at in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.slot(text), Slot(at))

    def test_a_window_of_days_is_not_one_day(self):
        for text in ("1-2 ngày nữa 3 giờ chiều gọi anh", "tầm 2 tới 3 ngày nữa lúc 4 giờ chiều"):
            with self.subTest(text=text):
                self.assertIsInstance(self.slot(text), Ambiguous)

    def test_outside_callback_hours(self):
        self.assertIsInstance(self.slot("mai 10h tối gọi anh"), Ambiguous)

    def test_explicit_clock_uses_the_shop_calendar(self):
        self.assertEqual(self.slot("11/11 lúc 22:00 gọi anh"), Slot("2026-11-11T22:00"))
        self.assertEqual(callback_slot("sau hai ngày lúc 10:00", "2026-10-24"),
                         Ambiguous(("2026-10-26T10:00",), "outside_callback_hours"))
        self.assertEqual(self.slot("Mai hẹn lúc 21:00"),
                         Ambiguous((f"{day(1)}T21:00",), "outside_callback_hours"))

    def test_the_same_weekday_as_today_is_ambiguous(self):
        names = ["Hai", "Ba", "Tư", "Năm", "Sáu", "Bảy"]
        if TODAY.weekday() < 6:
            text = f"3h chiều thứ {names[TODAY.weekday()]}"
            self.assertIsInstance(self.slot(text), Ambiguous)

    def test_deferral_tonight_does_not_override_callback_day_or_period(self):
        t4 = "Tầm chín giờ sáng được không em? Anh hỏi người nhà tối nay rồi mai trao đổi."
        self.assertEqual(self.slot(t4), Slot(f"{day(1)}T09:00"))
        t5 = "Dạ, vậy mai em gọi anh lúc chín giờ nhé. Tối nay anh hỏi người nhà rồi mai mình trao đổi sau."
        self.assertEqual(self.slot(t5), Slot(f"{day(1)}T09:00"))

    def test_explicit_date_and_weekday_are_checked_together(self):
        self.assertEqual(callback_slot("9 giờ thứ Sáu ngày 4/12/2026", "2026-12-04"),
                         Slot("2026-12-04T09:00"))
        self.assertIsInstance(callback_slot("9 giờ thứ Sáu ngày 5/12/2026", "2026-12-04"),
                              Ambiguous)


if __name__ == "__main__":
    unittest.main()
