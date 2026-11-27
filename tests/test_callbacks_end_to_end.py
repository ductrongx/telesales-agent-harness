"""Lịch hẹn gọi lại, từ tool của Agent tới sổ lịch mà nhân viên đọc.

Ba lớp, kiểm riêng từng lớp rồi kiểm cả đường: contract của tool thật (cùng hình dạng với
tool mock của BTC nhưng áp luật giờ gọi của tổng đài), việc tách môi trường đánh giá, và
đường từ state của Agent → SQLite → HTTP. Lớp giữa dùng đúng cách mà handoff đã được kiểm:
công bố vào checkpoint rồi để host tiêu thụ.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastmcp.exceptions import ToolError

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.callback_rules import rules_summary, shift_into_hours
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs
from tests.test_harness import ScriptedClient


class CallHoursTests(unittest.TestCase):
    """LN-01 và LN-02, ở một chỗ duy nhất cho đường chạy thật."""

    def test_a_time_inside_call_hours_is_kept_as_asked(self):
        at, moved_from, reasons = shift_into_hours("2026-11-26T15:00")
        self.assertEqual((at, moved_from, reasons), ("2026-11-26T15:00", None, []))

    def test_before_opening_moves_up_to_opening_the_same_day(self):
        at, moved_from, reasons = shift_into_hours("2026-11-26T07:30")
        self.assertEqual(at, "2026-11-26T08:00")
        self.assertEqual(moved_from, "2026-11-26T07:30")
        self.assertIn("ngoài giờ làm việc", reasons[0])

    def test_after_closing_moves_to_the_next_morning_never_into_the_past(self):
        # Thứ Năm 21:30 → Thứ Sáu 08:00. Dời về 08:00 cùng ngày sẽ là một giờ đã qua.
        at, moved_from, _ = shift_into_hours("2026-11-26T21:30")
        self.assertEqual(at, "2026-11-27T08:00")
        self.assertEqual(moved_from, "2026-11-26T21:30")

    def test_sunday_keeps_its_own_window(self):
        self.assertEqual(shift_into_hours("2026-11-29T12:00")[0], "2026-11-29T12:00")
        at, _, reasons = shift_into_hours("2026-11-29T08:00")
        self.assertEqual(at, "2026-11-29T09:00")
        self.assertIn("Chủ nhật", reasons[0])
        self.assertEqual(shift_into_hours("2026-11-29T22:00")[0], "2026-11-30T08:00")

    def test_a_holiday_moves_to_the_next_working_day(self):
        at, _, reasons = shift_into_hours("2027-01-01T10:00")
        self.assertEqual(at, "2027-01-02T08:00")
        self.assertIn("ngày nghỉ 01/01/2027", reasons)

    def test_a_moment_with_a_timezone_is_refused_not_guessed(self):
        with self.assertRaises(ValueError):
            shift_into_hours("2026-11-26T15:00+07:00")

    def test_the_rules_are_published_for_the_ui(self):
        rules = rules_summary()
        self.assertEqual(rules["week"], {"open": "08:00", "close": "21:00"})
        self.assertEqual(rules["sunday"], {"open": "09:00", "close": "18:00"})
        self.assertIn("2027-01-01", rules["holidays"])

    def test_sale_day_uses_extended_hours(self):
        self.assertEqual(shift_into_hours("2026-11-11T07:30")[0], "2026-11-11T07:30")
        self.assertEqual(shift_into_hours("2026-11-11T22:00")[0], "2026-11-11T22:00")
        self.assertEqual(shift_into_hours("2026-11-10T22:00")[0], "2026-11-11T07:00")


class ProductionToolTests(unittest.TestCase):
    """Tool thật: cùng contract với bản của BTC, id riêng, luật giờ của tổng đài."""

    def test_the_live_booking_has_the_btc_shape(self):
        result = cs.callback_live(customer_phone="0901234567",
                                  callback_at="2026-11-27T15:00", note="Khách hẹn gọi lại")
        self.assertEqual(set(result), {"callback_id", "customer_phone", "callback_at",
                                       "moved_from", "move_reason", "note"})
        self.assertTrue(result["callback_id"].startswith("CB-"))
        self.assertEqual(result["callback_at"], "2026-11-27T15:00")
        self.assertIsNone(result["moved_from"])

    def test_an_out_of_hours_booking_reports_the_time_it_really_got(self):
        result = cs.callback_live(customer_phone="0901234567",
                                  callback_at="2026-11-27T07:30", note=None)
        self.assertEqual(result["callback_at"], "2026-11-27T08:00")
        self.assertEqual(result["moved_from"], "2026-11-27T07:30")
        self.assertIn("ngoài giờ", result["move_reason"])

    def test_two_bookings_never_share_an_id(self):
        first = cs.callback_live(customer_phone="0901234567", callback_at="2026-11-27T15:00", note=None)
        second = cs.callback_live(customer_phone="0901234567", callback_at="2026-11-27T16:00", note=None)
        self.assertNotEqual(first["callback_id"], second["callback_id"])

    def test_an_unreachable_time_is_refused(self):
        with self.assertRaises(ToolError):
            cs.callback_live(customer_phone="0901234567", callback_at="not-a-date", note=None)


class ToolNoticeTests(unittest.TestCase):
    """Buoc noi giua tool va host: ket qua cua tool thanh mot muc lich cho host doc."""

    @staticmethod
    def notice(ok=True, data=None, error=None, args=None):
        from types import SimpleNamespace

        from ecommerce_callcenter_agent.agent.nodes.tool import _callback_notice

        result = SimpleNamespace(ok=ok, data=data, error=error)
        return _callback_notice({"turn_id": "t7"}, args or {"note": "Goi lai theo hen"}, result)

    def test_a_confirmed_booking_is_published_with_the_time_the_tool_gave(self):
        published = self.notice(data={"callback_id": "CB-abc", "callback_at": "2026-11-27T08:00",
                                      "moved_from": "2026-11-27T07:30",
                                      "move_reason": "ngoài giờ làm việc"})
        self.assertEqual(published, {
            "turn_id": "t7", "callback_at": "2026-11-27T08:00",
            "moved_from": "2026-11-27T07:30", "move_reason": "ngoài giờ làm việc",
            "external_callback_id": "CB-abc", "note": "Goi lai theo hen",
            # Mặc định không phải "thêm một cuộc nữa": một hội thoại có một lịch đang mở.
            "additional": False})

    def test_the_customer_phone_never_enters_the_notice(self):
        published = self.notice(data={"callback_id": "CB-abc", "callback_at": "2026-11-27T15:00",
                                      "customer_phone": "0901234567"},
                                args={"note": "x", "customer_phone": "0901234567"})
        self.assertNotIn("customer_phone", published)
        self.assertNotIn("0901234567", str(published))

    def test_an_uncertain_or_refused_booking_publishes_nothing(self):
        from types import SimpleNamespace

        cases = {
            "refused": dict(ok=False, error=SimpleNamespace(kind="validation", code="x")),
            "timeout": dict(ok=False, error=SimpleNamespace(kind="timeout", code=None)),
            "tool error": dict(ok=True, data={"error": "invalid_argument"}),
            "no time back": dict(ok=True, data={"callback_id": "CB-abc"}),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(self.notice(**kwargs))


class EnvironmentSplitTests(unittest.IsolatedAsyncioTestCase):
    """Đánh giá dùng mock của BTC; vận hành dùng tool thật. Không bên nào chạm bên kia."""

    async def asyncSetUp(self):
        # Mot ban BTC rieng cua test, nhu test_commerce_mutations: khong dung chung trang thai.
        self.btc = cs.load_btc()
        replacement = patch.object(cs, "BTC", self.btc)
        replacement.start()
        self.addCleanup(replacement.stop)

    async def call(self, **kwargs):
        from fastmcp import Client

        async with Client(cs.mcp) as client:
            result = await client.call_tool("schedule_callback", kwargs)
            return result.data if result.data is not None else result.structured_content

    async def test_evaluation_uses_the_btc_reference_module(self):
        with patch.object(cs, "EVAL_FIXTURES", True):
            result = await self.call(customer_phone="0901234567",
                                     callback_at="2026-10-25T07:30", note="Goi lai")
        self.assertEqual(len(self.btc._CALLBACKS), 1)
        self.assertEqual(result["callback_id"], self.btc._CALLBACKS[0]["callback_id"])
        self.assertTrue(result["callback_id"].startswith("CB0"))

    async def test_production_never_writes_into_the_reference_module(self):
        with patch.object(cs, "EVAL_FIXTURES", False):
            result = await self.call(customer_phone="0901234567",
                                     callback_at="2026-11-27T15:00", note="Goi lai")
        self.assertEqual(self.btc._CALLBACKS, [],
                         "tool thật không được ghi vào module tham chiếu")
        self.assertTrue(result["callback_id"].startswith("CB-"))


class CallbackFlowTests(unittest.IsolatedAsyncioTestCase):
    """Khách hẹn gọi lại → Agent chốt → SQLite lưu → nhân viên đọc qua HTTP."""

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "chat.sqlite3"
        store = ChatStore(self.path)
        store.migrate()
        self.store = store
        self.model = ScriptedClient("Dạ em đã đặt lịch gọi lại ạ.", "Dạ vâng ạ.", "Dạ ạ.")
        self.runtime = AgentRuntime(self.model)
        self.chat = ChatService(store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=self.chat)
            finally:
                store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26",
            "identifiers": {"phone": "0901234567"}})
        self.assertEqual(created.status_code, 201)
        self.conversation = created.json()["conversation"]

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def book(self, *, callback_at="2026-11-27T15:00", moved_from=None,
                   note="Gọi lại theo hẹn: khách hỏi ý kiến người nhà. SĐT 0901234567",
                   content="3 giờ chiều mai gọi chị nhé"):
        """Một lượt có khách hẹn gọi lại, với lịch mà tool node công bố vào checkpoint."""
        conversation_id = self.conversation["id"]
        sent = await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": f"cid-{len(self.store.list_callbacks(status='all'))}-{callback_at}",
            "content": content})
        self.assertIn(sent.status_code, {200, 202})
        config = {"configurable": {"thread_id": conversation_id}}
        state = (await self.runtime.graph.aget_state(config)).values
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": state["turn_id"], "callback_at": callback_at,
            "moved_from": moved_from, "move_reason": "ngoài giờ làm việc" if moved_from else None,
            "external_callback_id": "CB-abc123", "note": note}]}, as_node="orchestrator")
        # Chính lần đọc hội thoại này là lúc host tiêu thụ notice, như với handoff.
        view = await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual(view.status_code, 200)

    async def listed(self, status="open"):
        response = await self.http.get("/staff/callbacks", params={"status": status})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def stored_notes(self):
        raw = sqlite3.connect(self.path)
        try:
            return [row[0] for row in raw.execute("SELECT note FROM callbacks").fetchall()]
        finally:
            raw.close()

    async def test_a_booked_callback_reaches_the_staff_list(self):
        await self.book()
        body = await self.listed()
        self.assertEqual(len(body["callbacks"]), 1)
        row = body["callbacks"][0]
        self.assertEqual(row["callback_at"], "2026-11-27T15:00")
        self.assertEqual(row["status"], "scheduled")
        self.assertEqual(row["attempts"], 0)
        self.assertEqual(row["source"], "agent")
        self.assertEqual(row["conversation_id"], self.conversation["id"])
        self.assertEqual(row["channel"], "hotline")
        self.assertEqual(body["rules"]["week"], {"open": "08:00", "close": "21:00"})

    async def test_the_reason_is_tokenised_on_disk_and_masked_on_the_api(self):
        await self.book()
        self.assertNotIn("0901234567", self.stored_notes()[0])
        self.assertIn("[[PHONE", self.stored_notes()[0])
        row = (await self.listed())["callbacks"][0]
        self.assertNotIn("0901234567", row["note"])
        self.assertIn("4567", row["note"], "người gọi vẫn cần 4 số cuối để nhận ra khách")
        self.assertNotIn("0901234567", str(row["identifiers"]))

    async def test_a_shifted_time_keeps_what_the_customer_asked_for(self):
        await self.book(callback_at="2026-11-27T08:00", moved_from="2026-11-27T07:30")
        row = (await self.listed())["callbacks"][0]
        self.assertEqual(row["moved_from"], "2026-11-27T07:30")
        self.assertIn("ngoài giờ", row["move_reason"])

    async def test_consuming_the_same_notice_again_books_nothing_new(self):
        await self.book()
        for _ in range(3):
            await self.http.get(f"/conversations/{self.conversation['id']}")
        self.assertEqual(len((await self.listed())["callbacks"]), 1)
        events = [event["type"] for event in self.store.list_events(self.conversation["id"])]
        self.assertEqual(events.count("callback.scheduled"), 1,
                         "một cuộc hẹn chỉ phát một sự kiện")

    async def test_a_second_agreed_moment_moves_the_one_appointment(self):
        """Khách chốt một giờ khác là dời lịch, không phải thêm việc cho nhân viên.

        Đây là hợp đồng đã sửa sau lỗi thật: sổ lịch từng hiện hai cuộc cùng chờ gọi khi
        khách đổi giờ, và một trong hai cuộc đó khách đã bỏ.
        """
        first = await self.book(callback_at="2026-11-27T15:00")
        await self.book(callback_at="2026-11-28T10:00", content="Thôi mai mốt gọi lại chị nhé")
        rows = (await self.listed())["callbacks"]
        self.assertEqual([row["callback_at"] for row in rows], ["2026-11-28T10:00"])
        self.assertEqual(rows[0]["moved_from"], "2026-11-27T15:00")
        del first

    async def test_an_explicitly_extra_appointment_is_a_second_row(self):
        cid = self.conversation["id"]
        self.store.record_callback(cid, turn_id="one", callback_at="2026-11-27T15:00",
                                   note="Lịch đầu")
        self.store.record_callback(cid, turn_id="two", callback_at="2026-11-28T10:00",
                                   note="Khách xin thêm một cuộc nữa", additional=True)
        self.assertEqual(sorted(row["callback_at"] for row in self.store.list_callbacks()),
                         ["2026-11-27T15:00", "2026-11-28T10:00"])

    async def test_two_open_appointments_refuse_an_unidentified_change(self):
        """Nhiều lịch đang mở thì có đoán cũng sai: dừng lại để người làm rõ."""
        from ecommerce_callcenter_agent.chat.errors import ChatError

        cid = self.conversation["id"]
        self.store.record_callback(cid, turn_id="a", callback_at="2026-12-31T10:00", note="Một")
        self.store.record_callback(cid, turn_id="b", callback_at="2027-01-04T10:00", note="Hai",
                                   additional=True)
        with self.assertRaises(ChatError) as caught:
            self.store.record_callback(cid, turn_id="c", callback_at="2027-01-05T10:00",
                                       note="Đổi cái nào?")
        self.assertEqual(caught.exception.code, "callback_change_unidentified")
        self.assertEqual(sorted(row["callback_at"] for row in self.store.list_callbacks()),
                         ["2026-12-31T10:00", "2027-01-04T10:00"])

    async def test_rebooking_the_same_moment_changes_nothing(self):
        cid = self.conversation["id"]
        first = self.store.record_callback(cid, turn_id="a", callback_at="2026-12-31T10:00",
                                           note="Lịch")
        again = self.store.record_callback(cid, turn_id="b", callback_at="2026-12-31T10:00",
                                           note="Lịch")
        self.assertEqual((first["id"], again["moved_from"]), (again["id"], None))
        self.assertEqual(len(self.store.list_callbacks()), 1)

    async def test_change_targets_only_the_named_previous_booking_and_is_idempotent(self):
        cid = self.conversation["id"]
        first = self.store.record_callback(cid, turn_id="one", callback_at="2026-11-27T15:00",
                                           external_callback_id="CB-one")
        second = self.store.record_callback(cid, turn_id="two", callback_at="2026-11-28T10:00",
                                            external_callback_id="CB-two", additional=True)
        kwargs = dict(turn_id="change", callback_at="2026-11-30T10:00",
                      external_callback_id="CB-new", replaces_external_id="CB-two")
        from ecommerce_callcenter_agent.chat.errors import ChatError
        with self.assertRaises(ChatError):
            self.store.record_callback(cid, **kwargs)
        self.assertEqual(self.store.get_callback(second["id"])["callback_at"], "2026-11-28T10:00")
        self.store.resolve_callback(first["id"], outcome="cancelled", staff_id="sale-01")
        updated = self.store.record_callback(cid, **kwargs)
        self.assertEqual(updated["id"], second["id"])
        self.assertEqual(updated["moved_from"], "2026-11-28T10:00")
        self.assertEqual(self.store.record_callback(cid, **kwargs)["id"], second["id"])
        self.assertEqual(self.store.get_callback(first["id"])["callback_at"], "2026-11-27T15:00")
        self.assertEqual(len(self.store.list_callbacks(status="all")), 2)

    async def test_the_detail_view_reads_the_same_row(self):
        await self.book()
        listed = (await self.listed())["callbacks"][0]
        detail = await self.http.get(f"/staff/callbacks/{listed['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["callback_at"], listed["callback_at"])
        missing = await self.http.get("/staff/callbacks/nope")
        self.assertEqual(missing.status_code, 404)

    async def test_no_answer_counts_an_attempt_and_keeps_the_work_open(self):
        await self.book()
        callback_id = (await self.listed())["callbacks"][0]["id"]
        response = await self.http.post(f"/staff/callbacks/{callback_id}/outcome",
                                        json={"staff_id": "sale-01", "outcome": "noanswer"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["attempts"], 1)
        self.assertEqual(response.json()["status"], "noanswer")
        self.assertEqual(len((await self.listed())["callbacks"]), 1)

    async def test_marking_it_done_takes_it_off_the_list(self):
        await self.book()
        callback_id = (await self.listed())["callbacks"][0]["id"]
        done = await self.http.post(f"/staff/callbacks/{callback_id}/outcome", json={
            "staff_id": "sale-01", "outcome": "done", "note": "Khách đã chốt đơn."})
        self.assertEqual(done.json()["status"], "done")
        self.assertEqual(done.json()["assigned_staff_id"], "sale-01")
        self.assertEqual((await self.listed())["callbacks"], [])
        self.assertEqual(len((await self.listed("all"))["callbacks"]), 1)
        again = await self.http.post(f"/staff/callbacks/{callback_id}/outcome",
                                     json={"staff_id": "sale-01", "outcome": "done"})
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["error"]["code"], "callback_already_resolved")

    async def test_rescheduling_applies_the_same_call_hours(self):
        await self.book()
        callback_id = (await self.listed())["callbacks"][0]["id"]
        moved = await self.http.post(f"/staff/callbacks/{callback_id}/outcome", json={
            "staff_id": "sale-01", "outcome": "rescheduled", "callback_at": "2027-01-01T10:00"})
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["callback_at"], "2027-01-02T08:00")
        self.assertIn("ngày nghỉ 01/01/2027", moved.json()["move_reason"])
        self.assertEqual(moved.json()["status"], "scheduled")

    async def test_rescheduling_into_the_past_is_refused(self):
        await self.book()
        callback_id = (await self.listed())["callbacks"][0]["id"]
        response = await self.http.post(f"/staff/callbacks/{callback_id}/outcome", json={
            "staff_id": "sale-01", "outcome": "rescheduled", "callback_at": "2020-01-02T10:00"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "callback_in_past")

    async def test_a_malformed_outcome_changes_nothing(self):
        await self.book()
        callback_id = (await self.listed())["callbacks"][0]["id"]
        for body in ({"staff_id": "sale-01", "outcome": "maybe"},
                     {"staff_id": "sale-01", "outcome": "rescheduled"},
                     {"outcome": "done"}):
            with self.subTest(body=body):
                response = await self.http.post(
                    f"/staff/callbacks/{callback_id}/outcome", json=body)
                self.assertIn(response.status_code, {409, 422})
        self.assertEqual((await self.listed())["callbacks"][0]["status"], "scheduled")

    async def test_a_turn_that_failed_leaves_no_callback(self):
        """Agent chưa kịp nói gì với khách thì chưa có cuộc hẹn nào để nhân viên gọi."""
        conversation_id = self.conversation["id"]
        config = {"configurable": {"thread_id": conversation_id}}
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "cid-x", "content": "Chị hỏi máy lọc"})
        state = (await self.runtime.graph.aget_state(config)).values
        # Notice của một lượt khác: host không được coi đó là lịch của lượt này.
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": "turn-khac", "callback_at": "2026-11-27T15:00", "moved_from": None,
            "move_reason": None, "external_callback_id": None, "note": "x"}]},
            as_node="orchestrator")
        del state
        await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual((await self.listed())["callbacks"], [])

    async def test_a_notice_that_is_not_a_bookable_moment_is_refused(self):
        conversation_id = self.conversation["id"]
        config = {"configurable": {"thread_id": conversation_id}}
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "cid-y", "content": "Chị hỏi máy lọc"})
        state = (await self.runtime.graph.aget_state(config)).values
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": state["turn_id"], "callback_at": "2026-11-27T15:00:00+07:00",
            "moved_from": None, "move_reason": None, "external_callback_id": None,
            "note": "x"}]}, as_node="orchestrator")
        response = await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "invalid_callback_state")


class WriteFailureTests(CallbackFlowTests):
    """Tool đã đặt được lịch nhưng SQLite ghi thất bại.

    Điều không được phép xảy ra: khách nghe "em đã đặt lịch" trong khi sổ lịch trống.
    """

    async def test_a_failed_write_never_becomes_a_confirmed_turn(self):
        conversation_id = self.conversation["id"]
        # Một lượt trước để checkpoint tồn tại, rồi gieo lịch cho lượt sắp tới.
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "warmup", "content": "Chị hỏi máy lọc không khí"})
        config = {"configurable": {"thread_id": conversation_id}}
        # turn_id của một lượt chat chính là client_message_id, nên biết trước được.
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": "cid-fail", "callback_at": "2026-11-27T15:00", "moved_from": None,
            "move_reason": None, "external_callback_id": "CB-x", "note": "Gọi lại theo hẹn"}]},
            as_node="orchestrator")

        from ecommerce_callcenter_agent.chat.errors import ChatError

        def refuse(*args, **kwargs):
            raise ChatError("conversation_not_found")

        with patch.object(self.store, "record_callback", side_effect=refuse):
            sent = await self.http.post(f"/conversations/{conversation_id}/messages", json={
                "client_message_id": "cid-fail", "content": "3 giờ chiều mai gọi chị nhé"})
        receipt = sent.json()
        self.assertEqual(receipt["status"], "failed", receipt)
        self.assertIsNone(receipt.get("agent_message"),
                          "câu xác nhận của Agent không được giao khi lịch chưa lưu được")
        messages = (await self.http.get(f"/conversations/{conversation_id}/messages")).json()
        self.assertFalse([m for m in messages["messages"]
                          if m["sender_type"] == "agent" and "đặt lịch" in m["content"]])
        self.assertEqual((await self.listed())["callbacks"], [])

    async def test_the_booking_is_not_lost_once_the_store_works_again(self):
        """Lần đọc hội thoại sau đó ghi lại được: lịch thật không bị bỏ rơi."""
        conversation_id = self.conversation["id"]
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "warmup2", "content": "Chị hỏi máy lọc không khí"})
        config = {"configurable": {"thread_id": conversation_id}}
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": "cid-retry-write", "callback_at": "2026-11-27T16:00", "moved_from": None,
            "move_reason": None, "external_callback_id": "CB-y", "note": "Gọi lại theo hẹn"}]},
            as_node="orchestrator")

        from ecommerce_callcenter_agent.chat.errors import ChatError

        with patch.object(self.store, "record_callback",
                          side_effect=ChatError("conversation_not_found")):
            await self.http.post(f"/conversations/{conversation_id}/messages", json={
                "client_message_id": "cid-retry-write", "content": "4 giờ chiều mai nhé"})
        self.assertEqual((await self.listed())["callbacks"], [])
        # Không vá gì thêm: chính lần refresh kế tiếp của host ghi lại.
        await self.http.get(f"/conversations/{conversation_id}")
        booked = (await self.listed())["callbacks"]
        self.assertEqual([row["callback_at"] for row in booked], ["2026-11-27T16:00"])


class RestartAndRetryTests(CallbackFlowTests):
    """Retry, refresh và khởi động lại: không trùng lịch, không mất lịch."""

    async def test_a_restarted_process_reads_the_same_book(self):
        await self.book()
        before = (await self.listed())["callbacks"][0]
        self.store.close()
        reopened = ChatStore(self.path)
        self.assertEqual(reopened.migrate(), 4)
        rows = reopened.list_callbacks()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["callback_at"], before["callback_at"])
        self.assertEqual(rows[0]["status"], "scheduled")
        # Tiến trình mới không có checkpoint nào, nên không có notice nào để ghi lại.
        restarted = ChatService(reopened, AgentRuntime(ScriptedClient()))
        self.assertEqual(len(await restarted.list_callbacks()), 1)
        reopened.close()

    async def test_resending_the_same_customer_message_books_once(self):
        """Khách bấm gửi lại: cùng client_message_id, cùng lượt, một lịch duy nhất."""
        conversation_id = self.conversation["id"]
        for _ in range(3):
            await self.http.post(f"/conversations/{conversation_id}/messages", json={
                "client_message_id": "cid-same", "content": "3 giờ chiều mai gọi chị nhé"})
        config = {"configurable": {"thread_id": conversation_id}}
        await self.runtime.graph.aupdate_state(config, {"callback_notices": [{
            "turn_id": "cid-same", "callback_at": "2026-11-27T15:00", "moved_from": None,
            "move_reason": None, "external_callback_id": "CB-z", "note": "Gọi lại theo hẹn"}]},
            as_node="orchestrator")
        for _ in range(4):
            await self.http.get(f"/conversations/{conversation_id}")
            await self.http.get(f"/staff/callbacks")
        self.assertEqual(len((await self.listed())["callbacks"]), 1)

    async def test_the_same_moment_booked_in_a_later_turn_is_still_one_piece_of_work(self):
        await self.book(callback_at="2026-11-27T15:00")
        await self.book(callback_at="2026-11-27T15:00", content="Nhắc lại giờ đó nha em")
        self.assertEqual(len((await self.listed())["callbacks"]), 1)


class ErasureTests(CallbackFlowTests):
    """M2: xóa khách phải xóa cả sổ lịch, lý do hẹn và sự kiện của khách đó."""

    async def erase(self):
        return await self.chat.erase_customer(
            "KH-ERASE-1", "khách yêu cầu xóa dữ liệu", verified_by="dpo-01")

    async def test_erasure_covers_callbacks_notes_and_events(self):
        conversation_id = self.conversation["id"]
        await self.book(note="Gọi lại theo hẹn: khách tên Nguyễn Thị Lan, số 0901234567")
        self.assertEqual(len((await self.listed())["callbacks"]), 1)
        # Danh tính được chốt trong lượt gọi thật; ở đây gán sau khi lượt đã xong để
        # coordinator không đối chiếu lại từ state rỗng của model giả.
        self.store.set_identity(conversation_id, identity_status="resolved",
                                customer_ref="KH-ERASE-1")

        report = await self.erase()
        self.assertEqual(report["state"], "verified_complete", report)
        self.assertEqual(report["remaining"], 0)
        self.assertEqual((await self.listed("all"))["callbacks"], [])
        raw = sqlite3.connect(self.path)
        try:
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM callbacks").fetchone()[0], 0)
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM pii_tokens").fetchone()[0], 0)
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM pii_subjects").fetchone()[0], 0)
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 0)
        finally:
            raw.close()
        # Số điện thoại đã qua vault, khóa của khách đã bị xóa, nên trên đĩa không còn byte
        # nào của nó. Phải đóng store trước khi đọc tệp: VACUUM của lần xóa còn nằm trong
        # WAL cho tới lúc tiến trình nhả tệp.
        self.store.close()
        self.assertNotIn(b"0901234567", self.path.read_bytes())

    async def test_the_staff_list_survives_an_erasure(self):
        """Một cuộc hẹn của khách khác vẫn đọc được sau khi xóa khách này."""
        other = (await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-11-26",
            "identifiers": {"phone": "0912345678"}})).json()["conversation"]
        self.store.record_callback(other["id"], turn_id="t-other",
                                   callback_at="2026-11-28T10:00", note="Khách khác")
        conversation_id = self.conversation["id"]
        await self.book()
        self.store.set_identity(conversation_id, identity_status="resolved",
                                customer_ref="KH-ERASE-1")
        await self.erase()
        rows = (await self.listed("all"))["callbacks"]
        self.assertEqual([row["conversation_id"] for row in rows], [other["id"]])


class _CallbackConversation:
    """Model tối giản như test_btc_order_integration: không quyết định gì về nghiệp vụ.

    Lịch hẹn do host đặt (orchestrator._host_callback) từ chính câu của khách, nên model
    chỉ cần trả lời và trả về JSON đúng dạng cho hai lần trích xuất.
    """

    def __init__(self):
        self.replies = 0
        #: Đặt trước một lượt để model gọi schedule_callback với giờ đó, như model thật làm
        #: khi khách xin đổi lịch. Để None thì model chỉ trả lời.
        self.book_at = None
        self.calls = 0

    async def acompletion(self, *, messages, **kwargs):
        from litellm import ModelResponse

        schema = ((kwargs.get("response_format") or {}).get("json_schema") or {}).get("name")
        if not kwargs.get("response_format") and self.book_at:
            at, self.book_at = self.book_at, None
            self.calls += 1
            return ModelResponse(choices=[{"message": {"role": "assistant", "tool_calls": [{
                "id": f"provider-{self.calls}", "type": "function",
                "function": {"name": "schedule_callback",
                             "arguments": json.dumps({"callback_at": at,
                                                      "note": "Khách đổi lịch"})}}]}}])
        if schema == "advice":
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "recommended_sku": None, "alternative_skus": [], "customer_chose_sku": None})}}])
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "callback_request", "entities": [], "uncertainties": []})}}])
        self.replies += 1
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": "Dạ vâng, em cảm ơn chị ạ."}}])


class RealToolFlowTests(unittest.IsolatedAsyncioTestCase):
    """Customer Chat → Agent → MCP schedule_callback thật → Coordinator → SQLite → API."""

    DAY = "2026-10-15"

    async def asyncSetUp(self):
        from ecommerce_callcenter_agent.rag.schemas import SearchResult
        from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

        root = Path(__file__).resolve().parents[1]
        customers = json.loads((root / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        self.phone = next(row["phone"] for row in customers if row["customer_id"] == "C001")
        self.btc = cs.load_btc()
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "chat.sqlite3"
        self.store = ChatStore(self.path)
        self.store.migrate()
        self.commerce = await CommerceMCPClient.from_config(root / "configs/mcp.json").__aenter__()
        self.model = _CallbackConversation()
        self.runtime = AgentRuntime(self.model, crm_client=self.commerce, turn_timeout=90,
                                    policy_search=lambda *a, **k: SearchResult("no_result"))
        self.chat = ChatService(self.store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=self.runtime, chat=self.chat)

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        await self.commerce.__aexit__(None, None, None)
        self.store.close()
        self.temp.cleanup()


    async def turn(self, content, client_message_id, *, book_at=None):
        self.model.book_at = book_at
        response = await self.http.post(
            f"/conversations/{self.conversation_id}/messages",
            json={"client_message_id": client_message_id, "content": content})
        self.assertIn(response.status_code, {200, 202}, response.text)
        return response.json()

    def open_rows(self):
        raw = sqlite3.connect(self.path)
        try:
            return [dict(zip(("id", "callback_at", "moved_from", "status", "external"), row))
                    for row in raw.execute(
                        "SELECT id, callback_at, moved_from, status, external_callback_id "
                        "FROM callbacks WHERE status IN ('scheduled','noanswer') ORDER BY cursor")]
        finally:
            raw.close()

    def events_of(self, conversation_id, kind):
        return [event for event in self.store.list_events(conversation_id)
                if event["type"] == kind]

    async def test_a_customer_moving_their_appointment_updates_the_one_row(self):
        """Lỗi thật: khách đổi giờ trong chat, Workspace hiện hai cuộc cùng chờ gọi.

        Giờ khách nêu nhập nhằng ("8 giờ" là 08:00 hay 20:00) và khách không dùng chữ
        "dời lịch", nên lớp nhận diện ý không coi đó là một lần đổi và host ghi thêm một
        hàng. Ca này đi đúng đường Customer Chat → Agent → MCP thật.
        """
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": self.DAY,
            "identifiers": {"phone": self.phone}})
        self.assertEqual(created.status_code, 201, created.text)
        self.conversation_id = created.json()["conversation"]["id"]
        other = (await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": self.DAY, "identifiers": {}})).json()["conversation"]
        self.store.record_callback(other["id"], turn_id="other-1",
                                   callback_at="2027-01-05T09:00", note="Khách khác")

        await self.turn("Em gọi lại cho chị 10 giờ ngày 31/12 nhé.", "turn-1")
        mine = [row for row in self.open_rows() if row["callback_at"] == "2026-12-31T10:00"]
        self.assertEqual(len(mine), 1, self.open_rows())
        booked_id, booked_external = mine[0]["id"], mine[0]["external"]
        self.assertEqual(len(self.events_of(self.conversation_id, "callback.scheduled")), 1)

        # Lượt đổi lịch với mốc nhập nhằng và không có chữ "dời".
        await self.turn("Thôi 8 giờ sáng ngày 2/1/2027 gọi chị nha.", "turn-2",
                        book_at="2027-01-02T08:00")
        moved = [row for row in self.open_rows() if row["id"] == booked_id]
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0]["callback_at"], "2027-01-02T08:00")
        self.assertEqual(moved[0]["moved_from"], "2026-12-31T10:00")
        self.assertEqual(moved[0]["status"], "scheduled")
        self.assertNotEqual(moved[0]["external"], booked_external,
                            "mã của lần đổi là mã mới; id nội bộ thì không đổi")
        listed = [row for row in (await self.http.get("/staff/callbacks")).json()["callbacks"]
                  if row["conversation_id"] == self.conversation_id]
        self.assertEqual([row["callback_at"] for row in listed], ["2027-01-02T08:00"])
        self.assertEqual(len(self.events_of(self.conversation_id, "callback.scheduled")), 1,
                         "một lần dời không phải một lần đặt mới")
        self.assertEqual(len(self.events_of(self.conversation_id, "callback.updated")), 1)

        await self.turn("Chị dời lịch sang 2 giờ chiều ngày 2/1/2027 nha.", "turn-3",
                        book_at="2027-01-02T14:00")
        again = [row for row in self.open_rows() if row["id"] == booked_id]
        self.assertEqual([again[0]["callback_at"], again[0]["moved_from"]],
                         ["2027-01-02T14:00", "2027-01-02T08:00"])
        updates = len(self.events_of(self.conversation_id, "callback.updated"))
        self.assertEqual(updates, 2)

        await self.turn("Chị dời lịch sang 2 giờ chiều ngày 2/1/2027 nha.", "turn-3",
                        book_at="2027-01-02T14:00")
        self.assertEqual(len([row for row in self.open_rows() if row["id"] == booked_id]), 1)
        self.assertEqual(len(self.events_of(self.conversation_id, "callback.updated")), updates,
                         "retry không phát thêm sự kiện")
        self.assertEqual([row["callback_at"] for row in self.open_rows()
                          if row["id"] != booked_id], ["2027-01-05T09:00"],
                         "lịch của khách khác không bị ảnh hưởng")

        self.store.close()
        reopened = ChatStore(self.path)
        try:
            self.assertEqual(reopened.migrate(), 4)
            survived = [row for row in reopened.list_callbacks()
                        if row["conversation_id"] == self.conversation_id]
            self.assertEqual(len(survived), 1)
            self.assertEqual([survived[0]["id"], survived[0]["callback_at"],
                              survived[0]["moved_from"]],
                             [booked_id, "2027-01-02T14:00", "2027-01-02T08:00"])
        finally:
            reopened.close()

    async def test_an_explicit_extra_appointment_is_still_two_rows(self):
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": self.DAY,
            "identifiers": {"phone": self.phone}})
        self.conversation_id = created.json()["conversation"]["id"]
        await self.turn("Em gọi lại cho chị 10 giờ ngày 31/12 nhé.", "add-1")
        await self.turn("Gọi thêm cho chị một lần nữa 10 giờ ngày 4/1/2027 nha.", "add-2",
                        book_at="2027-01-04T10:00")
        self.assertEqual(sorted(row["callback_at"] for row in self.open_rows()),
                         ["2026-12-31T10:00", "2027-01-04T10:00"])

    async def test_the_whole_way_from_a_customer_message_to_the_staff_list(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": self.DAY,
            "identifiers": {"phone": self.phone}})
        self.assertEqual(created.status_code, 201)
        conversation_id = created.json()["conversation"]["id"]

        sent = await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "turn-1",
            "content": "Ok em, 3 giờ chiều mai gọi lại chị nhé."})
        self.assertIn(sent.status_code, {200, 202}, sent.text)
        self.assertEqual(sent.json()["status"], "completed", sent.json())

        # 1 · Tool thật đã chạy, không phải bản mock của BTC.
        state = await self.runtime.session_state(conversation_id)
        booked = [call for call in (state.get("tool_calls") or [])
                  if call["name"] == "schedule.callback"]
        self.assertEqual(len(booked), 1, state.get("tool_calls"))
        self.assertEqual(booked[0]["result"]["callback_at"], "2026-10-16T15:00")
        self.assertTrue(booked[0]["result"]["callback_id"].startswith("CB-"),
                        booked[0]["result"])
        self.assertEqual(self.btc._CALLBACKS, [], "lượt vận hành không chạm module BTC")
        self.assertEqual(state["identity"]["status"], "resolved")

        # 2 · Agent nói đúng giờ đã đặt với khách.
        reply = sent.json()["agent_message"]["content"]
        self.assertIn("15:00", reply.replace("15 giờ", "15:00"))
        self.assertRegex(reply, r"(?i)gọi\s+lại|đặt\s+lịch|hẹn\s+gọi")

        # 3 · SQLite của host đã có việc cho nhân viên, qua đúng API của trang.
        listed = await self.http.get("/staff/callbacks")
        self.assertEqual(listed.status_code, 200)
        rows = listed.json()["callbacks"]
        self.assertEqual(len(rows), 1, rows)
        row = rows[0]
        self.assertEqual(row["conversation_id"], conversation_id)
        self.assertEqual(row["callback_at"], "2026-10-16T15:00")
        self.assertEqual((row["status"], row["attempts"], row["source"]),
                         ("scheduled", 0, "agent"))
        self.assertTrue(row["note"], "lý do hẹn phải được ghi cho người gọi")
        self.assertEqual(row["identity_status"], "resolved")

        # 4 · PII: trên đĩa là token, trên API chỉ còn 4 số cuối.
        raw = sqlite3.connect(self.path)
        try:
            stored = raw.execute("SELECT note FROM callbacks").fetchone()[0]
        finally:
            raw.close()
        self.assertNotIn(self.phone, stored)
        self.assertNotIn(self.phone, json.dumps(row, ensure_ascii=False))
        self.assertIn(self.phone[-4:], str(row["identifiers"]))

        # 5 · Nhân viên ghi kết quả, cùng một hàng đó.
        done = await self.http.post(f"/staff/callbacks/{row['id']}/outcome", json={
            "staff_id": "sale-01", "outcome": "done", "note": "Đã gọi, khách hẹn cuối tuần."})
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.json()["status"], "done")
        self.assertEqual((await self.http.get("/staff/callbacks")).json()["callbacks"], [])

        # 6 · Lượt sau không đặt lại lịch cũ.
        again = await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "turn-2", "content": "Ok em, 3 giờ chiều mai gọi lại chị nhé."})
        self.assertIn(again.status_code, {200, 202})
        self.assertEqual(len((await self.http.get("/staff/callbacks?status=all")).json()["callbacks"]), 1)

    async def test_customer_changes_the_existing_callback(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26",
            "identifiers": {"phone": self.phone}})
        conversation_id = created.json()["conversation"]["id"]
        first = await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "change-first",
            "content": "Em hẹn gọi lại cho chị lúc 10 giờ sáng ngày 2 tháng 12 năm 2026 nhé."})
        self.assertEqual(first.json()["status"], "completed", first.text)
        original = (await self.http.get("/staff/callbacks")).json()["callbacks"][0]
        changed = await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "change-second",
            "content": "Em đổi lịch gọi lại sang 3 giờ chiều ngày 3 tháng 12 năm 2026 giúp chị nhé."})
        self.assertEqual(changed.json()["status"], "completed", changed.text)
        rows = (await self.http.get("/staff/callbacks?status=all")).json()["callbacks"]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["id"], original["id"])
        self.assertEqual(rows[0]["callback_at"], "2026-12-03T15:00")
        self.assertEqual(original["callback_at"], "2026-12-02T10:00")
        self.assertEqual(rows[0]["moved_from"], original["callback_at"])
        self.assertEqual((await self.http.get(f"/staff/callbacks/{original['id']}")).json()["callback_at"], "2026-12-03T15:00")
        events = self.store.list_events(conversation_id)
        self.assertTrue(any(e["type"] == "callback.updated" for e in events))
        raw = sqlite3.connect(self.path)
        try:
            self.assertEqual(raw.execute("SELECT id,callback_at,moved_from FROM callbacks").fetchall(),
                             [(original["id"], "2026-12-03T15:00", "2026-12-02T10:00")])
        finally:
            raw.close()
        state = await self.runtime.session_state(conversation_id)
        calls = [c for c in state.get("tool_calls", []) if c["name"] == "schedule.callback"]
        self.assertEqual(calls[-1]["result"]["callback_at"], "2026-12-03T15:00")

    async def test_ambiguous_open_callbacks_do_not_change_or_stream_confirmation(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26", "identifiers": {"phone": self.phone}})
        cid = created.json()["conversation"]["id"]
        first = await self.http.post(f"/conversations/{cid}/messages", json={
            "client_message_id": "amb-first", "content": "Gọi lại chị lúc 10 giờ sáng ngày 2 tháng 12 nhé."})
        self.assertEqual(first.json()["status"], "completed", first.text)
        # Dựng cố ý hai lịch cùng mở: từ đây một lần đổi không xác định được phải dừng lại.
        self.store.record_callback(cid, turn_id="other", callback_at="2026-12-04T10:00",
                                   external_callback_id="other-booking", additional=True)
        prior_events = len(self.store.list_events(cid))
        changed = await self.http.post(f"/conversations/{cid}/messages", json={
            "client_message_id": "amb-change",
            "content": "Em đổi lịch gọi lại sang 3 giờ chiều ngày 3 tháng 12 năm 2026 giúp chị nhé."})
        self.assertEqual(changed.json()["status"], "completed", changed.text)
        self.assertIn("chưa xác định được lịch", changed.json()["agent_message"]["content"])
        self.assertFalse(any(e["type"] == "message_delta" for e in self.store.list_events(cid)[prior_events:]))
        self.assertEqual([r["callback_at"] for r in self.store.list_callbacks(status="open")],
                         ["2026-12-02T10:00", "2026-12-04T10:00"])

    async def test_store_failure_does_not_expose_a_change_confirmation(self):
        from ecommerce_callcenter_agent.chat.errors import ChatError
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26", "identifiers": {"phone": self.phone}})
        cid = created.json()["conversation"]["id"]
        await self.http.post(f"/conversations/{cid}/messages", json={
            "client_message_id": "write-first", "content": "Gọi lại chị lúc 10 giờ sáng ngày 2 tháng 12 nhé."})
        before = len(self.store.list_events(cid))
        original = self.store.record_callback
        def fail_change(*args, **kwargs):
            if kwargs.get("turn_id") == "write-change":
                raise ChatError("invalid_callback_state")
            return original(*args, **kwargs)
        with patch.object(self.store, "record_callback", side_effect=fail_change):
            result = await self.http.post(f"/conversations/{cid}/messages", json={
                "client_message_id": "write-change",
                "content": "Em đổi lịch gọi lại sang 3 giờ chiều ngày 3 tháng 12 năm 2026 giúp chị nhé."})
        self.assertEqual(result.json()["status"], "failed")
        self.assertIsNone(result.json().get("agent_message"))
        self.assertFalse(any(e["type"] == "message_delta" for e in self.store.list_events(cid)[before:]))
        self.assertEqual(self.store.list_callbacks(status="open")[0]["callback_at"], "2026-12-02T10:00")

    async def test_three_customer_turns_retry_and_restart(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26", "identifiers": {"phone": self.phone}})
        cid = created.json()["conversation"]["id"]
        other = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26", "identifiers": {"phone": "0900000002"}})
        other_id = other.json()["conversation"]["id"]
        other_row = self.store.record_callback(other_id, turn_id="other-turn", callback_at="2027-01-05T10:00")
        async def turn(mid, content):
            response = await self.http.post(f"/conversations/{cid}/messages", json={
                "client_message_id": mid, "content": content})
            self.assertEqual(response.json()["status"], "completed", response.text)
            return response.json()
        await turn("accept-1", "Em hẹn gọi lại cho chị lúc 10 giờ sáng ngày 31 tháng 12 năm 2026 nhé.")
        rows = (await self.http.get("/staff/callbacks?status=all")).json()["callbacks"]
        mine = [r for r in rows if r["conversation_id"] == cid]
        self.assertEqual(len(mine), 1)
        callback_id = mine[0]["id"]
        self.assertEqual(mine[0]["callback_at"], "2026-12-31T10:00")
        await turn("accept-2", "dời lịch sang 08:00 ngày 02/01/2027")
        state = await self.runtime.session_state(cid)
        call = [c for c in state.get("tool_calls", []) if c["name"] == "schedule.callback"][-1]
        self.assertEqual(call["result"]["callback_at"], "2027-01-02T08:00")
        self.assertTrue(any(n.get("replaces_external_id") for n in state.get("callback_notices", [])))
        second = (await self.http.get(f"/staff/callbacks/{callback_id}")).json()
        self.assertEqual((second["callback_at"], second["moved_from"]),
                         ("2027-01-02T08:00", "2026-12-31T10:00"))
        third_text = "Em chuyển lịch sang 10:00 ngày 04/01/2027 nhé."
        await turn("accept-3", third_text)
        state = await self.runtime.session_state(cid)
        call = [c for c in state.get("tool_calls", []) if c["name"] == "schedule.callback"][-1]
        self.assertEqual(call["result"]["callback_at"], "2027-01-04T10:00")
        events_before = self.store.list_events(cid)
        await turn("accept-3", third_text)
        self.assertEqual(len(self.store.list_events(cid)), len(events_before))
        final = (await self.http.get(f"/staff/callbacks/{callback_id}")).json()
        self.assertEqual((final["callback_at"], final["moved_from"]),
                         ("2027-01-04T10:00", "2027-01-02T08:00"))
        self.assertEqual(len([r for r in self.store.list_callbacks(status="open") if r["conversation_id"] == cid]), 1)
        self.assertEqual(self.store.get_callback(other_row["id"])["callback_at"], "2027-01-05T10:00")
        self.assertEqual(sum(e["type"] == "callback.updated" for e in events_before), 2)
        self.store.close()
        self.store = ChatStore(self.path)
        self.store.migrate()
        self.chat.store = self.store
        self.chat.coordinator.store = self.store
        restarted = (await self.http.get(f"/staff/callbacks/{callback_id}")).json()
        self.assertEqual(restarted["callback_at"], "2027-01-04T10:00")

    async def test_last_customer_time_replaces_holiday_shift(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-11-26", "identifiers": {"phone": self.phone}})
        cid = created.json()["conversation"]["id"]
        async def send(mid, content):
            response = await self.http.post(f"/conversations/{cid}/messages", json={
                "client_message_id": mid, "content": content})
            self.assertEqual(response.json()["status"], "completed", response.text)
        await send("last-1", "Em hẹn gọi lại cho chị lúc 14 giờ ngày 7 tháng 12 năm 2026 nhé.")
        initial = (await self.http.get("/staff/callbacks")).json()["callbacks"][0]
        await send("last-2", "Chị bận hôm đó rồi. Em dời lịch sang 09:30 ngày 1/1/2027 giúp chị nhé.")
        unchanged = (await self.http.get(f"/staff/callbacks/{initial['id']}")).json()
        self.assertEqual(unchanged["callback_at"], initial["callback_at"])
        await send("last-2-confirm", "Chị đồng ý dời lịch sang 08:00 ngày 2/1/2027 nhé.")
        after_holiday = (await self.http.get(f"/staff/callbacks/{initial['id']}")).json()
        self.assertEqual(after_holiday["callback_at"], "2027-01-02T08:00")
        await send("last-3", "08:00 ngày 31/12 gọi lại hỗ trợ chị nhé")
        await send("last-4", "oke chốt nhé")
        rows = (await self.http.get("/staff/callbacks?status=all")).json()["callbacks"]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["id"], initial["id"])
        self.assertEqual(rows[0]["callback_at"], "2026-12-31T08:00")
        self.assertEqual(rows[0]["moved_from"], "2027-01-02T08:00")


if __name__ == "__main__":
    unittest.main()
