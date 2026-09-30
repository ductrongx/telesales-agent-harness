"""Environment settings and a small JSON client for the three LLM roles."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)
BASE_URLS = {"openai": "https://api.openai.com/v1", "deepseek": "https://api.deepseek.com"}
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class LLMConfig:
    role: str
    provider: str
    model: str
    api_key: str
    base_url: str
    timeout_seconds: float = 90
    max_retries: int = 3


def get_llm_config(role: str) -> LLMConfig:
    if role not in {"CUSTOMER", "SALES", "JUDGE"}:
        raise ValueError(f"Unknown role: {role}")
    fallback = os.getenv("SALES_LLM_PROVIDER", "openai") if role == "JUDGE" else "deepseek" if role == "CUSTOMER" else "openai"
    provider = os.getenv(f"{role}_LLM_PROVIDER", fallback).strip().lower()
    if provider not in BASE_URLS:
        raise ValueError(f"{role}_LLM_PROVIDER must be openai or deepseek")
    same_as_sales = provider == os.getenv("SALES_LLM_PROVIDER", "openai").strip().lower()
    fallback_model = os.getenv("SALES_LLM_MODEL", "") if role == "JUDGE" and same_as_sales else ""
    model = os.getenv(f"{role}_LLM_MODEL", fallback_model).strip()
    key_name = "OPENAI_API_KEY" if provider == "openai" else "DEEPSEEK_API_KEY"
    key = os.getenv(key_name, "").strip()
    if not model or not key:
        raise ValueError(f"Set {role}_LLM_MODEL and {key_name} in .env")
    return LLMConfig(
        role.lower(), provider, model, key,
        os.getenv(f"{provider.upper()}_BASE_URL", BASE_URLS[provider]).rstrip("/"),
        float(os.getenv("LLM_TIMEOUT_SECONDS", "90")),
        int(os.getenv("LLM_MAX_RETRIES", "3")),
    )


def get_agent_voice_metadata() -> tuple[str, str]:
    gender, region = os.getenv("AGENT_GENDER", "f"), os.getenv("AGENT_REGION", "bac")
    if gender not in {"f", "m"} or region not in {"bac", "trung", "nam"}:
        raise ValueError("AGENT_GENDER must be f/m; AGENT_REGION must be bac/trung/nam")
    return gender, region


class JsonLLM:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.client = OpenAI(api_key=config.api_key, base_url=config.base_url,
                             timeout=config.timeout_seconds, max_retries=config.max_retries)

    def close(self) -> None:
        self.client.close()

    def complete_json(self, system: str, payload: dict[str, Any], schema: type[T]) -> T:
        messages = [
            {"role": "system", "content": system + "\nChỉ trả JSON theo output_schema."},
            {"role": "user", "content": json.dumps(
                {**payload, "output_schema": schema.model_json_schema()}, ensure_ascii=False)},
        ]
        for attempt in range(3):
            response = self.client.chat.completions.create(
                model=self.config.model, messages=messages, response_format={"type": "json_object"})
            content = response.choices[0].message.content or ""
            try:
                return schema.model_validate_json(content)
            except ValidationError as error:
                if attempt == 2:
                    raise ValueError(f"{self.config.role}: invalid {schema.__name__} after 3 attempts") from error
                details = json.dumps(error.errors(include_input=False, include_context=False), ensure_ascii=False)
                messages.extend([
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": f"Sửa định dạng JSON, giữ nguyên nội dung. Lỗi: {details}"},
                ])
        raise RuntimeError("No JSON response")
