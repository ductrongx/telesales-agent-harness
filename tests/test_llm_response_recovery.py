"""Broken provider responses must not become invented or partially accepted dialogue."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset/genaration"))
from llm import JsonLLM, LLMConfig
from schemas import HotlineReply


def response(content, finish_reason="stop", refusal=None):
    return SimpleNamespace(
        id="response-test", _request_id="request-test", usage=SimpleNamespace(completion_tokens=123),
        choices=[SimpleNamespace(finish_reason=finish_reason,
                                 message=SimpleNamespace(content=content, refusal=refusal))],
    )


class ResponseRecoveryTests(unittest.TestCase):
    config = LLMConfig("customer", "deepseek", "test-model", "dummy", "https://provider.example/v1", 20, 0)

    def test_whitespace_and_eof_recover_to_complete_valid_dialogue(self):
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.side_effect = [
                response("  \n  "), response('{"text":"Chị muốn hỏi'),
                response('{"text":"Chị muốn hỏi phí đổi size.","done":false}'),
            ]
            result = JsonLLM(self.config).complete_json("Speak Vietnamese", {}, HotlineReply)
            self.assertEqual(result.text, "Chị muốn hỏi phí đổi size.")
            self.assertFalse(result.done)
            self.assertEqual(sdk.return_value.chat.completions.create.call_count, 3)

    def test_length_finish_does_not_accept_valid_but_premature_dialogue(self):
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.side_effect = [
                response('{"text":"Chị hỏi.","done":true}', "length"),
                response('{"text":"Chị hỏi phí đổi size bao nhiêu em?","done":false}'),
            ]
            result = JsonLLM(self.config).complete_json("Speak Vietnamese", {}, HotlineReply)
            self.assertEqual(result.text, "Chị hỏi phí đổi size bao nhiêu em?")
            self.assertFalse(result.done)

    def test_repeated_eof_fails_with_provider_metadata_without_fabricating_fields(self):
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.return_value = response('{"text":"Chị muốn')
            with self.assertRaises(ValueError) as caught:
                JsonLLM(self.config).complete_json("Speak Vietnamese", {}, HotlineReply)
            message = str(caught.exception)
            metadata, _ = json.JSONDecoder().raw_decode(message[message.index("{"):])
            self.assertEqual(metadata["kind"], "invalid_json")
            self.assertEqual(metadata["model"], "test-model")
            self.assertEqual(metadata["provider"], "deepseek")
            self.assertEqual(metadata["finish_reason"], "stop")
            self.assertEqual(metadata["chars"], len('{"text":"Chị muốn'))
            self.assertEqual(metadata["request_id"], "request-test")
            self.assertEqual(metadata["completion_tokens"], 123)
            self.assertEqual(sdk.return_value.chat.completions.create.call_count, 3)

    def test_explicit_refusal_is_not_retried_as_empty_json(self):
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.return_value = response(None, refusal="Cannot comply")
            with self.assertRaises(ValueError):
                JsonLLM(self.config).complete_json("Speak Vietnamese", {}, HotlineReply)
            sdk.return_value.chat.completions.create.assert_called_once()


if __name__ == "__main__":
    unittest.main()
