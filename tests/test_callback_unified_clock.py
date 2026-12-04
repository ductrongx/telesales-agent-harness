"""Callback scheduling reads every date against the callback clock, never the BTC call date.

Regression for the 05/12/2026 conversation: the chat header (``call_date``) said 15/10/2026,
the callback clock said 04/12/2026, and a reply naming only a date and time ("09:00 ngày
05/12/2026") fell through to the model, which was shown a 14-day calendar starting on
15/10 and refused a day the rules allow. Rescheduling the same day went through the
deterministic workflow and was accepted.

No real callback is created: the end-to-end cases write to a temporary SQLite book through
the commerce server's live callback path, exactly as the existing end-to-end tests do.
"""
from __future__ import annotations

from datetime import datetime
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.nodes.orchestrator import (
    _callback_slot_for_turn, callback_reply_in_context, callback_time_authorized,
)
from ecommerce_callcenter_agent.agent.request import calendar_view, customer_time
from ecommerce_callcenter_agent.perception.datetimes import (
    Ambiguous, Slot, callback_clock_hint, callback_slot,
)
from tests import test_callbacks_end_to_end as e2e

BTC_DAY = "2026-10-15"     # what the chat header shows
CLOCK_DAY = "2026-12-04"   # Friday: what the callback clock says


def _state(*turns: tuple[str, str], call_date: str = BTC_DAY) -> dict:
    """A minimal state whose last customer message belongs to the current turn."""
    messages = []
    turn_id = "t0"
    for index, (role, text) in enumerate(turns):
        turn_id = f"t{index}"
        cls = HumanMessage if role == "customer" else AIMessage
        messages.append(cls(content=text, additional_kwargs={"turn_id": turn_id}))
    return {"messages": messages, "turn_id": turn_id, "call_date": call_date,
            "intents": {}, "callback_plan": None}


class ShortFormatsTests(unittest.TestCase):
    """Every short form the audit listed, read against the callback day."""

    def test_formats_with_a_day(self):
        cases = {
            "9 giờ ngày 5/12": "2026-12-05T09:00",
            "9 giờ ngày mai": "2026-12-05T09:00",
            "9 giờ thứ Bảy": "2026-12-05T09:00",
            "9h30 mai": "2026-12-05T09:30",
            "09:00 ngày 05/12/2026": "2026-12-05T09:00",
            "mai 9h": "2026-12-05T09:00",
            "9h sáng thứ 7 ngày 5/12/2026": "2026-12-05T09:00",
            "9 giờ ngày 20/12": "2026-12-20T09:00",   # outside the 14-day calendar
        }
        for text, at in cases.items():
            with self.subTest(text=text):
                self.assertEqual(callback_slot(text, CLOCK_DAY), Slot(at))

    def test_24_hour_convention_is_kept(self):
        self.assertEqual(callback_slot("21 giờ mai", CLOCK_DAY),
                         Ambiguous(("2026-12-05T21:00",), "outside_callback_hours"))
        self.assertEqual(callback_slot("9 giờ mai", CLOCK_DAY), Slot("2026-12-05T09:00"))
        self.assertEqual(callback_slot("9 giờ tối mai", CLOCK_DAY),
                         Ambiguous(("2026-12-05T21:00",), "outside_callback_hours"))

    def test_a_clock_without_a_day_is_not_assigned_today(self):
        for text in ("9h", "9h30", "09:00", "gọi lại tôi 9h", "3 giờ chiều gọi chị"):
            with self.subTest(text=text):
                self.assertIsNone(callback_slot(text, CLOCK_DAY))
                self.assertIsNotNone(callback_clock_hint(text))
        self.assertEqual(callback_clock_hint("9h30"), "09:30")

    def test_today_words_still_name_today(self):
        self.assertEqual(callback_slot("tối nay 8 giờ", CLOCK_DAY), Slot("2026-12-04T20:00"))
        self.assertEqual(callback_slot("hôm nay 15:00", CLOCK_DAY), Slot("2026-12-04T15:00"))


class CallbackDayTests(unittest.TestCase):
    """call_date ≠ callback clock: callback readings follow the clock."""

    def test_turn_reading_uses_the_callback_day(self):
        state = _state(("customer", "Em gọi lại chị lúc 9 giờ ngày mai nhé"))
        self.assertEqual(_callback_slot_for_turn(state, CLOCK_DAY), Slot("2026-12-05T09:00"))
        # Without a callback clock the BTC date stays the reference (eval runner, CLI).
        self.assertEqual(_callback_slot_for_turn(state), Slot("2026-10-16T09:00"))

    def test_authorization_uses_the_callback_day(self):
        state = _state(("customer", "Em gọi lại chị lúc 9 giờ thứ Bảy nhé"))
        self.assertTrue(callback_time_authorized(state, "2026-12-05T09:00", CLOCK_DAY))
        self.assertFalse(callback_time_authorized(state, "2026-10-17T09:00", CLOCK_DAY))

    def test_a_dayless_time_authorizes_nothing(self):
        state = _state(("customer", "Em gọi lại chị lúc 9h nhé"))
        self.assertFalse(callback_time_authorized(state, "2026-12-04T09:00", CLOCK_DAY))

    def test_model_sees_the_callback_day(self):
        state = _state(("customer", "Em gọi lại chị lúc 9 giờ ngày mai nhé"))
        self.assertEqual(customer_time(state, CLOCK_DAY), {"at": "2026-12-05T09:00"})
        days = calendar_view(CLOCK_DAY)
        self.assertTrue(days[0].startswith("2026-12-04 thứ Sáu"))
        self.assertEqual(len(days), 14)


class CallbackTodayTests(unittest.TestCase):
    def test_the_clock_wins_and_call_date_is_the_fallback(self):
        from types import SimpleNamespace

        from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_today

        state = {"call_date": BTC_DAY}
        clocked = SimpleNamespace(trust=SimpleNamespace(callback_clock=lambda: datetime(2026, 12, 4, 10, 30)))
        self.assertEqual(callback_today(state, clocked), CLOCK_DAY)
        self.assertEqual(callback_today(state, SimpleNamespace(trust=SimpleNamespace(callback_clock=None))),
                         BTC_DAY)
        self.assertEqual(callback_today(state, SimpleNamespace()), BTC_DAY)


class ContextRoutingTests(unittest.TestCase):
    """A reply that only names a moment goes to the workflow in a callback context."""

    def test_date_only_replies_in_a_callback_context(self):
        previous = "Dạ, em đã đặt lịch gọi lại vào 09:00 ngày 04/12 ạ."
        for text in ("Ngày 5/12/2026 được không em?", "9 giờ tối nhé.", "Vậy 9 giờ sáng nhé",
                     "09:00 ngày 05/12/2026", "thứ 7 nha", "mai 10h"):
            with self.subTest(text=text):
                self.assertTrue(callback_reply_in_context(text, previous, active=False))

    def test_an_active_plan_is_a_callback_context(self):
        self.assertTrue(callback_reply_in_context("ngày 5/12", "Dạ vâng ạ.", active=True))

    def test_no_callback_context_no_routing(self):
        self.assertFalse(callback_reply_in_context(
            "Ngày 5/12/2026 được không em?", "Dạ, đơn của chị đang được giao ạ.", active=False))

    def test_other_business_with_a_date_is_not_a_callback(self):
        previous = "Dạ, em đã đặt lịch gọi lại vào 09:00 ngày 04/12 ạ."
        for text in ("Giao hàng ngày 5/12 được không em?", "Đơn hôm qua ngày 3/12 của chị sao rồi?",
                     "Khuyến mãi tới ngày 20/12 phải không em?", "đổi trả trước ngày 10/12 được không",
                     "cảm ơn em nhé"):
            with self.subTest(text=text):
                self.assertFalse(callback_reply_in_context(text, previous, active=False))


class UnifiedClockFlowTests(unittest.IsolatedAsyncioTestCase):
    """Customer chat → workflow → MCP → temp SQLite, with call_date 15/10 and clock 04/12."""

    asyncSetUp = e2e.RealToolFlowTests.asyncSetUp
    asyncTearDown = e2e.RealToolFlowTests.asyncTearDown
    turn = e2e.RealToolFlowTests.turn
    open_rows = e2e.RealToolFlowTests.open_rows
    events_of = e2e.RealToolFlowTests.events_of

    async def start(self, *, hour: int = 8):
        self.chat.callback_clock = lambda: datetime(2026, 12, 4, hour, 0)
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": BTC_DAY, "identifiers": {"phone": self.phone}})
        self.conversation_id = created.json()["conversation"]["id"]

    async def test_the_audited_conversation_now_books_05_12(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9 giờ thứ Sáu ngày 4/12/2026 nhé.", "original")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-04T09:00"])
        asked = await self.turn("Ngày 5/12/2026 được không em?", "date-question")
        content = asked["agent_message"]["content"]
        self.assertIn("09:00 ngày 05/12", content)
        self.assertNotIn("ngoài lịch", content)
        self.assertEqual(self.model.replies, 0, "the date-only reply must not reach the model")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-04T09:00"])
        await self.turn("Được em.", "agree")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])

    async def test_date_outside_the_14_day_calendar_is_booked(self):
        await self.start()
        reply = await self.turn("Em gọi lại chị lúc 9 giờ ngày 30/12/2026 nhé.", "far")
        self.assertIn("30/12", reply["agent_message"]["content"])
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-30T09:00"])

    async def test_relative_day_and_weekday_follow_the_clock_not_call_date(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9 giờ ngày mai nhé.", "tomorrow")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])
        await self.turn("Đổi lịch gọi lại sang 10 giờ thứ Bảy giúp chị.", "saturday")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T10:00"])

    async def test_a_dayless_time_asks_for_the_day_and_keeps_the_time(self):
        await self.start()
        asked = await self.turn("Em gọi lại chị lúc 9h nhé.", "time-only")
        self.assertIn("ngày nào", asked["agent_message"]["content"])
        self.assertEqual(self.open_rows(), [])
        plan = (await self.runtime.session_state(self.conversation_id))["callback_plan"]
        self.assertEqual(plan["clock_hint"], "09:00")
        await self.turn("ngày mai nhé", "day")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])

    async def test_a_day_then_a_corrected_time_over_several_turns(self):
        await self.start()
        asked = await self.turn("Em gọi lại chị vào ngày 5/12 nhé.", "day-only")
        self.assertIn("mấy giờ", asked["agent_message"]["content"])
        await self.turn("9h30", "time")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:30"])

    async def test_cancel_and_lookup_use_the_clock(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9 giờ ngày mai nhé.", "book")
        status = await self.turn("Lịch gọi lại của chị lúc mấy giờ?", "lookup")
        self.assertIn("09:00 ngày 05/12", status["agent_message"]["content"])
        await self.turn("Hủy lịch gọi lại lúc 9 giờ ngày mai giúp chị.", "cancel")
        self.assertEqual(self.open_rows(), [])

    async def test_a_date_about_another_matter_leaves_the_callback_alone(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9 giờ ngày mai nhé.", "book")
        await self.turn("Giao hàng ngày 10/12 được không em?", "delivery")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])

    async def test_a_recognised_moment_alone_never_books_without_context(self):
        await self.start()
        await self.turn("Ngày 5/12/2026 lúc 9 giờ shop có mở cửa không?", "question")
        self.assertEqual(self.open_rows(), [])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------------------
# Final fix: context gate inside open plans, one consent rule, windows, unaccented periods,
# hotline, a pinned callback day, and the calendar only in a callback conversation.
# ---------------------------------------------------------------------------------------


class UnaccentedPeriodTests(unittest.TestCase):
    def test_a_period_after_the_clock(self):
        self.assertEqual(callback_slot("9h toi mai", CLOCK_DAY),
                         Ambiguous(("2026-12-05T21:00",), "outside_callback_hours"))
        self.assertEqual(callback_slot("8h toi mai nhe", CLOCK_DAY), Slot("2026-12-05T20:00"))
        self.assertEqual(callback_slot("3h chieu mai", CLOCK_DAY), Slot("2026-12-05T15:00"))

    def test_the_pronoun_is_not_a_period(self):
        self.assertEqual(callback_slot("mai 9h toi ranh", CLOCK_DAY), Slot("2026-12-05T09:00"))
        self.assertIsNone(callback_slot("9h toi ban", CLOCK_DAY))


class WindowHintTests(unittest.TestCase):
    def test_both_ends_are_kept_without_a_day(self):
        from ecommerce_callcenter_agent.perception.datetimes import callback_window_hint

        self.assertEqual(callback_window_hint("khoảng 3 tới 5 giờ chiều"), ("15:00", "17:00"))
        self.assertIsNone(callback_slot("khoảng 3 tới 5 giờ chiều", CLOCK_DAY))
        self.assertEqual(callback_slot("2026-12-05 15 tới 17 giờ", CLOCK_DAY),
                         Ambiguous(("2026-12-05T15:00", "2026-12-05T17:00"), "time_window"))


class ConsentTests(unittest.TestCase):
    def test_a_question_never_authorizes_a_write(self):
        for text in ("Gọi lại chị lúc 9 giờ ngày mai được không em?",
                     "gọi lại chị lúc 9 giờ ngày mai được không em",   # spoken: no "?"
                     "gọi lại 9h mai được ko"):
            with self.subTest(text=text):
                self.assertFalse(callback_time_authorized(_state(("customer", text)),
                                                          "2026-12-05T09:00", CLOCK_DAY))
        self.assertTrue(callback_time_authorized(
            _state(("customer", "Gọi lại chị lúc 9 giờ ngày mai nhé")), "2026-12-05T09:00", CLOCK_DAY))


class PinnedDayTests(unittest.TestCase):
    def test_one_day_per_turn_even_across_midnight(self):
        from types import SimpleNamespace

        from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_today

        times = iter([datetime(2026, 12, 4, 23, 59), datetime(2026, 12, 5, 0, 1)])
        trust = SimpleNamespace(callback_clock=lambda: next(times))
        context = SimpleNamespace(trust=trust)
        self.assertEqual(callback_today({"call_date": BTC_DAY, "turn_id": "t1"}, context), CLOCK_DAY)
        self.assertEqual(callback_today({"call_date": BTC_DAY, "turn_id": "t1"}, context), CLOCK_DAY)
        self.assertEqual(callback_today({"call_date": BTC_DAY, "turn_id": "t2"}, context), "2026-12-05")


class CalendarScopeTests(unittest.TestCase):
    def test_only_a_callback_conversation_uses_the_callback_calendar(self):
        from ecommerce_callcenter_agent.agent.request import _callback_conversation

        self.assertTrue(_callback_conversation(_state(("customer", "Em gọi lại chị nhé")), None))
        self.assertTrue(_callback_conversation(_state(("customer", "ok")), {"at": "2026-12-05T09:00"}))
        busy = {**_state(("customer", "ok")), "callback_plan": {"status": "awaiting_time"}}
        self.assertTrue(_callback_conversation(busy, None))
        for text in ("Đơn của chị đổi trả trước ngày 20/10 được không?",
                     "Khuyến mãi tới ngày mai phải không em?"):
            with self.subTest(text=text):
                self.assertFalse(_callback_conversation(_state(("customer", text)), None))


class FinalFixFlowTests(unittest.IsolatedAsyncioTestCase):
    """Plans in awaiting_time / awaiting_confirmation / awaiting_target, chat and hotline."""

    asyncSetUp = e2e.RealToolFlowTests.asyncSetUp
    asyncTearDown = e2e.RealToolFlowTests.asyncTearDown
    turn = e2e.RealToolFlowTests.turn
    open_rows = e2e.RealToolFlowTests.open_rows
    start = UnifiedClockFlowTests.start

    async def plan(self):
        return (await self.runtime.session_state(self.conversation_id))["callback_plan"]

    async def test_awaiting_time_ignores_a_delivery_date_and_keeps_the_plan(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9h nhé.", "time-only")
        before = await self.plan()
        self.assertEqual(before["status"], "awaiting_time")
        await self.turn("Giao hàng ngày 10/12 được không em?", "delivery")
        self.assertEqual(await self.plan(), before)
        self.assertEqual(self.open_rows(), [])
        await self.turn("ngày mai nhé", "day")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])

    async def test_awaiting_confirmation_ignores_an_order_question(self):
        await self.start()
        asked = await self.turn("Gọi lại chị lúc 9 giờ ngày mai được không em?", "question")
        self.assertIn("không ạ", asked["agent_message"]["content"])
        before = await self.plan()
        self.assertEqual(before["status"], "awaiting_confirmation")
        self.assertEqual(self.open_rows(), [])
        await self.turn("Đơn hàng giao ngày 7/12 của chị sao rồi?", "order")
        self.assertEqual(await self.plan(), before)
        self.assertEqual(self.open_rows(), [])

    async def test_a_spoken_question_is_confirmed_before_booking(self):
        await self.start()
        asked = await self.turn("gọi lại chị lúc 9 giờ ngày mai được không em", "spoken-question")
        self.assertIn("có muốn em đặt lịch", asked["agent_message"]["content"])
        self.assertEqual(self.open_rows(), [])
        await self.turn("Được em.", "yes")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])

    async def test_awaiting_target_ignores_a_return_question(self):
        await self.start()
        await self.turn("Em gọi lại chị lúc 9 giờ ngày mai nhé.", "first")
        self.store.record_callback(self.conversation_id, turn_id="other", callback_at="2026-12-07T10:00",
                                   external_callback_id="other-booking", additional=True)
        moved = await self.turn("Đổi lịch gọi lại sang 11 giờ ngày 8/12 giúp chị.", "move")
        self.assertIn("chưa xác định được lịch", moved["agent_message"]["content"])
        before = await self.plan()
        self.assertEqual(before["status"], "awaiting_target")
        await self.turn("Đổi trả trước ngày 20/12 được không em?", "return")
        self.assertEqual(await self.plan(), before)
        self.assertEqual(sorted(r["callback_at"] for r in self.open_rows()),
                         ["2026-12-05T09:00", "2026-12-07T10:00"])
        await self.turn("Lịch cũ lúc 9 giờ ngày mai.", "target")
        self.assertEqual(sorted(r["callback_at"] for r in self.open_rows()),
                         ["2026-12-07T10:00", "2026-12-08T11:00"])

    async def test_a_window_without_a_day_keeps_both_ends(self):
        await self.start()
        asked = await self.turn("Em gọi lại chị khoảng 3 tới 5 giờ chiều nhé.", "window")
        self.assertIn("15:00–17:00", asked["agent_message"]["content"])
        self.assertEqual(self.open_rows(), [])
        await self.turn("ngày mai", "day")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T15:00"])

    async def test_hotline_reads_relative_days_from_the_clock(self):
        self.chat.callback_clock = lambda: datetime(2026, 12, 4, 8, 0)
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": BTC_DAY, "identifiers": {"phone": self.phone}})
        self.conversation_id = created.json()["conversation"]["id"]
        await self.turn("Em gọi lại chị lúc 9 giờ ngày mai nhé.", "hot-book")
        self.assertEqual([r["callback_at"] for r in self.open_rows()], ["2026-12-05T09:00"])
        await self.turn("Hủy lịch gọi lại lúc 9 giờ ngày mai giúp chị.", "hot-cancel")
        self.assertEqual(self.open_rows(), [])
