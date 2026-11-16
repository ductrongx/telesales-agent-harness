"""Startup configuration boundaries use the same environment as the server."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from ecommerce_callcenter_agent.api.settings import Settings


class ApiSettingsTests(unittest.TestCase):
    def test_explicit_environment_controls_bind_limits_and_frontend_origins(self):
        with patch.dict(os.environ, {
            "API_HOST": "0.0.0.0", "API_PORT": "9001", "API_AGENT_TIMEOUT": "2.5",
            "API_UPLOAD_MAX_BYTES": "1234", "API_CORS_ORIGINS": "https://one.example, https://two.example",
        }), patch("ecommerce_callcenter_agent.api.settings.load_dotenv"):
            settings = Settings.from_env()
        self.assertEqual(settings.host, "0.0.0.0")
        self.assertEqual(settings.port, 9001)
        self.assertEqual(settings.agent_timeout, 2.5)
        self.assertEqual(settings.upload_max_bytes, 1234)
        self.assertEqual(settings.cors_origins, ["https://one.example", "https://two.example"])

    def test_memory_environment_path_and_empty_value_toggle_memory(self):
        for value, expected in (("data/customer.sqlite3", Path("data/customer.sqlite3")),
                                ("", None), ("   ", None)):
            with self.subTest(value=value), \
                 patch.dict(os.environ, {"API_MEMORY_DB": value}), \
                 patch("ecommerce_callcenter_agent.api.settings.load_dotenv"):
                self.assertEqual(Settings.from_env().memory_db, expected)

    def test_chat_database_must_not_share_memory_database(self):
        with self.assertRaises(ValidationError):
            Settings(chat_db=Path("data/chat.sqlite3"), memory_db=Path("data/../data/chat.sqlite3"))
        for value, expected in (("data/chat.sqlite3", Path("data/chat.sqlite3")), (" ", None)):
            with self.subTest(value=value), \
                 patch.dict(os.environ, {"API_CHAT_DB": value}), \
                 patch("ecommerce_callcenter_agent.api.settings.load_dotenv"):
                self.assertEqual(Settings.from_env().chat_db, expected)

    def test_improvement_database_is_optional_and_separate_from_customer_memory(self):
        with patch.dict(os.environ, {"API_IMPROVEMENT_DB": "data/c5.sqlite3"}), \
             patch("ecommerce_callcenter_agent.api.settings.load_dotenv"):
            self.assertEqual(Settings.from_env().improvement_db, Path("data/c5.sqlite3"))
        with self.assertRaises(ValidationError):
            Settings(memory_db=Path("data/customer.sqlite3"),
                     improvement_db=Path("data/../data/customer.sqlite3"))

    def test_rejects_unbounded_limits_invalid_bind_and_wildcard_origins(self):
        for field, value in (("agent_timeout", 0), ("audio_timeout", float("inf")),
                             ("upload_max_bytes", 0), ("json_max_bytes", -1),
                             ("port", 65536), ("host", " "), ("model", ""),
                             ("cors_origins", ["*"]), ("diarization_backend", "unsupported"),
                             ("diarization_num_speakers", 0), ("diarization_num_threads", 0),
                             ("extraction_batch_size", 0), ("diarization_device", " ")):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Settings(**{field: value})
