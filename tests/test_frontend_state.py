from __future__ import annotations

import unittest
from unittest.mock import patch

from apps.contact_center.client import ApiClient, ApiResult
from apps.contact_center.state import create_conversation, finish_turn, prepare_turn


def response(payload, *, status="completed", reply="Đã nhận.", error=None):
    return {
        "session_id": payload["session_id"], "turn_id": payload["turn_id"],
        "status": status, "reply": reply,
        "identity_status": "unresolved", "stop_reason": "final" if status == "completed" else ("error" if status == "failed" else "staff_owned"),
        "tool_calls": [], "error": error,
    }


class FrontendConversationStateTests(unittest.TestCase):
    def setUp(self):
        self.conversation = create_conversation("hotline", "2026-11-06", {"phone": "0901234567"})

    def test_retry_reuses_frozen_payload_after_metadata_edits(self):
        first = prepare_turn(self.conversation, "Xin chào")
        self.conversation.channel = "web_chat"
        self.conversation.call_date = "2026-11-07"
        self.conversation.identifiers["phone"] = "0909999999"
        self.assertEqual(first, self.conversation.pending)
        self.assertEqual(first["channel"], "hotline")
        self.assertEqual(first["identifiers"], {"phone": "0901234567"})

    def test_transport_failure_retains_pending_and_bootstrap_for_retry(self):
        payload = prepare_turn(self.conversation, "Xin chào")
        finish_turn(self.conversation, ApiResult(None, None, "network_error", "Unavailable", True))
        self.assertEqual(self.conversation.pending, payload)
        retry = dict(self.conversation.pending)
        finish_turn(self.conversation, ApiResult(200, response(payload), None, None, False))
        self.assertIsNone(self.conversation.pending)
        self.assertEqual(self.conversation.identifiers, {})
        self.assertEqual(retry, payload)

    def test_definitive_failed_response_clears_bootstrap_and_allows_next_turn(self):
        payload = prepare_turn(self.conversation, "Xin chào")
        failed = response(payload, status="failed", reply=None,
                          error={"code": "backend_unavailable", "message": "Unavailable", "source": "adapter"})
        finish_turn(self.conversation, ApiResult(200, failed, "backend_unavailable", "Unavailable", False))
        self.assertEqual(self.conversation.status, "failed")
        self.assertEqual(self.conversation.identifiers, {})
        self.assertIsNone(self.conversation.pending)
        self.assertEqual(prepare_turn(self.conversation, "Tiếp tục")["identifiers"], {})

    def test_staff_owned_status_does_not_claim_transfer(self):
        payload = prepare_turn(self.conversation, "Gặp nhân viên")
        finish_turn(self.conversation, ApiResult(200, response(payload, status="staff_owned", reply=None), None, None, False))
        self.assertEqual(self.conversation.status, "staff_owned")
        self.assertEqual(len(self.conversation.messages), 1)

    def test_replay_does_not_duplicate_display_messages(self):
        payload = prepare_turn(self.conversation, "Xin chào")
        result = ApiResult(200, response(payload), None, None, False)
        finish_turn(self.conversation, result)
        finish_turn(self.conversation, result)
        self.assertEqual([m["role"] for m in self.conversation.messages], ["user", "assistant"])

    def test_conversation_state_and_vault_are_isolated(self):
        other = create_conversation("hotline", "2026-11-06", {"phone": "0901234567"})
        first = prepare_turn(self.conversation, "Số 0901234567")
        second = prepare_turn(other, "Số khác 0909999999")
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.assertEqual(self.conversation.messages[0]["text"], "Số [[PHONE_1]]")
        self.assertEqual(other.messages[0]["text"], "Số khác [[PHONE_2]]")
        self.assertNotIn("0901234567", self.conversation.messages[0]["text"])

    def test_mismatched_response_does_not_clear_original_pending_turn(self):
        payload = prepare_turn(self.conversation, "Tiếp tục tư vấn")
        wrong = response({**payload, "session_id": "another-session"})
        finish_turn(self.conversation, ApiResult(200, wrong, None, None, False))
        self.assertEqual(self.conversation.pending, payload)
        self.assertEqual([m["role"] for m in self.conversation.messages], ["user"])
        self.assertEqual(self.conversation.status, "unavailable")



class FrontendApiClientTests(unittest.TestCase):
    @patch("apps.contact_center.client.httpx.post")
    def test_http_error_uses_safe_api_code_without_backend_message(self, post):
        class FakeResponse:
            status_code = 503

            @staticmethod
            def json():
                return {"error": {"code": "audio_pipeline_unavailable", "message": "raw provider diagnostics"}}

        post.return_value = FakeResponse()
        result = ApiClient("http://127.0.0.1:8000", 10).audio(b"audio", "sample.wav", {})
        self.assertEqual(result.error_code, "audio_pipeline_unavailable")
        self.assertNotIn("raw provider diagnostics", result.error_message or "")
        self.assertEqual(result.error_message, "Xử lý âm thanh chưa khả dụng.")

    @patch("apps.contact_center.client.httpx.post")
    def test_message_http_error_not_misclassified_as_malformed_response(self, post):
        class FakeResponse:
            status_code = 503

            @staticmethod
            def json():
                return {"error": {"code": "backend_unavailable", "message": "unsafe backend detail"}}

        post.return_value = FakeResponse()
        result = ApiClient("http://127.0.0.1:8000", 10).message({})
        self.assertEqual(result.error_code, "backend_unavailable")
        self.assertEqual(result.error_message, "Dịch vụ chưa sẵn sàng.")
        self.assertNotIn("unsafe backend detail", result.error_message or "")

    @patch("apps.contact_center.client.httpx.post")
    def test_failed_http_status_cannot_commit_a_completed_body(self, post):
        conversation = create_conversation("web_chat", "2026-11-06", {})
        payload = prepare_turn(conversation, "Xin chào")
        class FailedHttpResponse:
            status_code = 503
            def json(self):
                return response(payload, reply="This is not an accepted response")
        post.return_value = FailedHttpResponse()
        result = ApiClient("http://127.0.0.1:8000", 10).message(payload)
        finish_turn(conversation, result)
        self.assertFalse(result.ok)
        self.assertEqual(conversation.pending, payload)
        self.assertEqual([m["role"] for m in conversation.messages], ["user"])

if __name__ == "__main__":
    unittest.main()
