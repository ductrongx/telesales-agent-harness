"""Exercise the LLM gateway against a local OpenAI-compatible HTTP server."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import litellm

from ecommerce_callcenter_agent.llm.client import LLMClient


class LLMTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.primary_status = 429
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.requests.append(request)
                status = test.primary_status if request["model"] == "primary" else 200
                if status != 200:
                    payload = {"error": {"message": "provider rejected request", "type": "invalid_request_error", "code": str(status)}}
                else:
                    payload = {
                        "id": "chatcmpl-local", "object": "chat.completion", "created": 1,
                        "model": request["model"],
                        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "backup answer"}}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                    }
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        environment = patch.dict(os.environ, {"TEST_LLM_API_KEY": "local-test-key"})
        environment.start()
        self.addCleanup(environment.stop)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def client(self, *, fallback):
        base = f"http://127.0.0.1:{self.server.server_port}/v1"
        config = {
            "model_list": [
                {"model_name": alias, "litellm_params": {
                    "model": f"openai/{model}", "api_key": "TEST_LLM_API_KEY",
                    "api_base": base, "timeout": 2,
                }}
                for alias, model in [("fast", "primary"), ("backup", "backup")]
            ],
            "router_settings": {"num_retries": 0},
        }
        if fallback:
            config["router_settings"]["fallbacks"] = [{"fast": ["backup"]}]
        path = Path(self.directory.name) / "model.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return LLMClient(path)

    async def test_async_rate_limit_uses_yaml_fallback_and_preserves_usage(self):
        client = self.client(fallback=True)
        response = await client.acompletion(
            model="fast", messages=[{"role": "user", "content": "hello"}],
        )
        self.assertEqual([request["model"] for request in self.requests], ["primary", "backup"])
        self.assertEqual(response.choices[0].message.content, "backup answer")
        self.assertEqual(response.usage.total_tokens, 7)

    async def test_deepseek_base_url_routes_completion_to_the_environment_endpoint(self):
        from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH

        endpoint = f"http://127.0.0.1:{self.server.server_port}/v1"
        with patch.dict(os.environ, {"DEEPSEEK_BASE_URL": endpoint,
                                     "DEEPSEEK_API_KEY": "local-test-key"}):
            client = LLMClient(DEFAULT_CONFIG_PATH)
            response = await client.acompletion(
                model="fast", messages=[{"role": "user", "content": "hello"}])
        self.assertEqual([request["model"] for request in self.requests], ["deepseek-flash"])
        self.assertEqual(response.choices[0].message.content, "backup answer")

    def test_sync_provider_error_is_not_replaced_with_empty_success(self):
        self.primary_status = 400
        client = self.client(fallback=False)
        with self.assertRaises(litellm.BadRequestError):
            client.completion(model="fast", messages=[{"role": "user", "content": "hello"}])
        self.assertEqual([request["model"] for request in self.requests], ["primary"])


if __name__ == "__main__":
    unittest.main()


class ModelKeyTests(unittest.TestCase):
    """A fallback provider without a key must not stop the system from starting."""

    def write(self, directory):
        config = {
            "model_list": [
                {"model_name": "fast", "litellm_params": {"model": "openai/a", "api_key": "KEY_A"}},
                {"model_name": "fast-fallback", "litellm_params": {"model": "deepseek/b", "api_key": "KEY_B"}},
            ],
            "router_settings": {"num_retries": 0, "fallbacks": [{"fast": ["fast-fallback"]}]},
        }
        path = Path(directory) / "model.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return path

    def test_a_deployment_without_a_key_is_skipped_with_its_fallback_route(self):
        from ecommerce_callcenter_agent.llm.router import available_router_settings, load_model_list

        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"KEY_A": "set"}, clear=False):
            os.environ.pop("KEY_B", None)
            path = self.write(directory)
            models = load_model_list(path)
            self.assertEqual([m["model_name"] for m in models], ["fast"])
            settings = available_router_settings(
                yaml.safe_load(path.read_text(encoding="utf-8"))["router_settings"], models)
            self.assertEqual(settings["fallbacks"], [])
            LLMClient(path)  # constructs without KEY_B

    def test_no_key_at_all_is_an_error_naming_the_variables(self):
        from ecommerce_callcenter_agent.llm.router import load_model_list

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KEY_A", None)
            os.environ.pop("KEY_B", None)
            with self.assertRaises(KeyError) as raised:
                load_model_list(self.write(directory))
            self.assertIn("KEY_A", str(raised.exception))
