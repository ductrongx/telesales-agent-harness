"""``output_mode``: the reply of a voice call is worded for the ear; chat is untouched."""
import hashlib
import json
import unittest

from pydantic import ValidationError

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.request import SPEECH_NOTE
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.guardrails.input import prepare_request
from tests.test_agent_loop import Model


def make(turn="t1", **kwargs):
    return AgentRequest(session_id="om", turn_id=turn, message="Em tra giúp chị với",
                        channel="hotline", call_date="2026-10-15", identifiers={}, **kwargs)


class ContractTests(unittest.TestCase):
    def test_the_default_is_text(self):
        self.assertEqual(make().output_mode, "text")

    def test_only_the_two_modes_exist(self):
        make(output_mode="speech")
        with self.assertRaises(ValidationError):
            make(output_mode="braille")

    def test_a_text_request_keeps_the_fingerprint_it_had_before_the_field_existed(self):
        request, fingerprint = prepare_request(make())
        legacy = request.model_dump(mode="json")
        del legacy["output_mode"]
        expected = hashlib.sha256(json.dumps(
            legacy, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        self.assertEqual(fingerprint, expected)

    def test_a_spoken_reply_makes_the_request_a_different_one(self):
        self.assertNotEqual(prepare_request(make())[1], prepare_request(make(output_mode="speech"))[1])


class PromptTests(unittest.IsolatedAsyncioTestCase):
    async def sent(self, **kwargs):
        model = Model("Dạ em xem ngay ạ.")
        response = await AgentRuntime(model, turn_timeout=30).run(make(**kwargs))
        self.assertEqual(response.status, "completed")
        return [m["content"] for m in model.requests[0]["messages"] if isinstance(m.get("content"), str)]

    async def test_text_requests_never_carry_the_speech_note(self):
        self.assertFalse(any(SPEECH_NOTE in content for content in await self.sent()))
        self.assertFalse(any(SPEECH_NOTE in content for content in await self.sent(output_mode="text")))

    async def test_a_spoken_reply_is_worded_for_the_ear(self):
        contents = await self.sent(output_mode="speech")
        self.assertEqual(sum(SPEECH_NOTE in content for content in contents), 1)

    async def test_the_rest_of_the_request_is_unchanged(self):
        text, speech = await self.sent(), await self.sent(output_mode="speech")
        # The note joins the turn's other notes in one message, or stands alone when there are none.
        stripped = [c.replace(" " + SPEECH_NOTE, "") for c in speech if c != SPEECH_NOTE]
        self.assertEqual(stripped, text)

    async def test_the_note_asks_for_the_ear_not_for_new_facts(self):
        for forbidden in ("giá là", "còn hàng", "miễn phí"):
            self.assertNotIn(forbidden, SPEECH_NOTE)


if __name__ == "__main__":
    unittest.main()
