"""Consumer-visible UI boundaries: receipts, incremental history and truthful estimates."""
import unittest
from unittest.mock import patch

import httpx

from apps.contact_center.client import ApiClient, ApiResult
from apps.contact_center.insights import estimate_impact, report_rows
from apps.contact_center.state import merge_messages, new_message, receipt_final, refresh_messages


def message(sequence, content="hello", identifier=None):
    return {"id": identifier or f"message-{sequence}", "conversation_id": "conversation-a",
            "sequence": sequence, "sender_type": "customer", "sender_id": "conversation-a",
            "content": content, "client_message_id": "turn-a", "in_reply_to": None}


class FrontendStateTests(unittest.TestCase):
    def test_receipt_requires_definitive_status_and_matching_http_semantics(self):
        for status, code, expected in (("processing", 202, False), ("completed", 200, True),
                                       ("completed", 503, False), ("failed", 502, True),
                                       ("failed", 200, False), ("queued", 200, True),
                                       ("staff_owned", 200, True), ("interrupted", 409, True)):
            with self.subTest(status=status, code=code):
                result = ApiResult(code, {"message": message(1), "status": status}, None, None, False)
                self.assertEqual(receipt_final(result), expected)
        self.assertFalse(receipt_final(ApiResult(None, None, "network_error", "Unavailable", True)))

    def test_replay_merge_keeps_one_row_per_message_in_chronological_order(self):
        rows = merge_messages([message(2), message(1)], [message(2), message(3, "new")])
        self.assertEqual([(row["sequence"], row["content"]) for row in rows], [(1, "hello"), (2, "hello"), (3, "new")])

    def test_incremental_history_keeps_earlier_page_if_next_poll_fails(self):
        class History:
            def messages(self, cid, *, after_sequence, limit):
                if after_sequence == 1:
                    return ApiResult(200, {"messages": [message(n) for n in range(2, 102)]}, None, None, False)
                return ApiResult(None, None, "network_error", "Disconnected", True)
        rows, error = refresh_messages(History(), "conversation-a", [message(1)])
        self.assertEqual([row["sequence"] for row in rows], list(range(1, 102)))
        self.assertEqual(error, "Disconnected")

    def test_blank_and_oversize_messages_do_not_create_sends(self):
        for text in (" ", "x" * 16001):
            with self.subTest(size=len(text)), self.assertRaises(ValueError):
                new_message(text)


class FrontendTransportTests(unittest.TestCase):
    @patch("apps.contact_center.client.httpx.request")
    def test_cross_conversation_receipt_cannot_release_pending_send(self, request):
        row = {**message(1), "conversation_id": "conversation-b"}
        request.return_value = httpx.Response(200, json={"message": row, "agent_message": None, "status": "completed"})
        result = ApiClient("http://localhost:8000", 10).send_customer(
            "conversation-a", {"client_message_id": "turn-a", "content": "hello"})
        self.assertFalse(result.ok)
        self.assertFalse(receipt_final(result))

    @patch("apps.contact_center.client.httpx.request")
    def test_failed_proxy_status_cannot_turn_completed_body_into_success(self, request):
        reply = {**message(2, "Unconfirmed assistant reply"), "sender_type": "agent",
                 "client_message_id": None, "in_reply_to": "message-1"}
        request.return_value = httpx.Response(503, json={"message": message(1), "agent_message": reply, "status": "completed"})
        result = ApiClient("http://localhost:8000", 10).send_customer(
            "conversation-a", {"client_message_id": "turn-a", "content": "hello"})
        self.assertFalse(result.ok)
        self.assertFalse(receipt_final(result))
        self.assertIsNone(result.data)

    @patch("apps.contact_center.client.httpx.request")
    def test_provider_diagnostic_is_not_shown_as_user_error(self, request):
        request.return_value = httpx.Response(503, json={"error": {
            "code": "audio_pipeline_unavailable", "message": "private provider sentinel"}})
        result = ApiClient("http://localhost:8000", 10).audio(b"audio", "audio.wav", {})
        self.assertEqual(result.error_code, "audio_pipeline_unavailable")
        self.assertNotIn("sentinel", result.error_message)


class ImpactEvidenceTests(unittest.TestCase):
    def test_assumptions_can_show_negative_value_and_do_not_clamp_loss(self):
        result = estimate_impact(monthly_volume=60, baseline_minutes=5, autonomous_pct=0,
                                 assisted_minutes=10, hourly_cost=100, monthly_ai_cost=200)
        self.assertEqual(result["capacity_hours"], -5)
        self.assertEqual(result["net_capacity_value"], -700)

    def test_report_zero_and_missing_baseline_remain_distinct(self):
        count, rows = report_rows({"n_scenarios": 2, "system": {
            "task_success_rate": {"value": 0}, "repeat_question_rate": {"value": None}}})
        success = next(row for row in rows if "TSR" in row["Chỉ số"])
        self.assertEqual(count, 2)
        self.assertEqual(success["Hệ thống"], 0)
        self.assertIsNone(success["Baseline"])
        self.assertIsNone(success["Chênh lệch"])

    def test_reports_reject_non_numeric_and_impossible_metric_values(self):
        for value in (True, "99", float("nan"), 101, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                report_rows({"n_scenarios": 1, "system": {"task_success_rate": {"value": value}}})
