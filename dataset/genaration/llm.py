"""Environment settings and a small JSON client for the three LLM roles."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv
from openai import APIError, OpenAI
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
    reasoning_effort: str | None = None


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


def get_label_retry_config(model: str | None = None, reasoning_effort: str | None = None) -> LLMConfig:
    """Label repairs share the judge endpoint, without changing other generation roles."""
    config = get_llm_config("JUDGE")
    effort = reasoning_effort or os.getenv("LABEL_RETRY_REASONING_EFFORT", "high").strip()
    if effort not in {"low", "medium", "high", "xhigh"}:
        raise ValueError("LABEL_RETRY_REASONING_EFFORT must be low, medium, high or xhigh")
    return replace(config, role="label_retry",
                   model=model or os.getenv("LABEL_RETRY_LLM_MODEL", "").strip()
                   or ("gpt-6.1-sol" if config.provider == "openai" else config.model),
                   reasoning_effort=effort)


def get_agent_voice_metadata() -> tuple[str, str]:
    """The agent is always female/Southern; customer voice comes from the dataset."""
    return "f", "nam"


class JsonLLM:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.client = OpenAI(api_key=config.api_key, base_url=config.base_url,
                             timeout=config.timeout_seconds, max_retries=config.max_retries)

    def close(self) -> None:
        self.client.close()

    def complete_json(self, system: str, payload: dict[str, Any], schema: type[T]) -> T:
        base_messages = [
            {"role": "system", "content": system + (
                "\nTrả đúng một JSON object đầy đủ khớp output_schema. Không Markdown, "
                "không văn bản ngoài JSON, không trả toàn khoảng trắng. "
                "Đóng đầy đủ chuỗi và dấu ngoặc trước khi kết thúc."
            )},
            {"role": "user", "content": json.dumps(
                {**payload, "output_schema": schema.model_json_schema()}, ensure_ascii=False)},
        ]
        messages = base_messages
        for attempt in range(3):
            try:
                options = {"reasoning_effort": self.config.reasoning_effort} if self.config.reasoning_effort else {}
                response = self.client.chat.completions.create(
                    model=self.config.model, messages=messages, response_format={"type": "json_object"}, **options)
            except APIError as error:
                url = urlsplit(self.config.base_url)
                endpoint = urlunsplit((url.scheme, url.netloc.rsplit("@", 1)[-1], url.path, "", ""))
                detail = str(error).replace(self.config.base_url, endpoint)
                if self.config.api_key:
                    detail = detail.replace(self.config.api_key, "[REDACTED]")
                raise RuntimeError(
                    f"LLM request failed: role={self.config.role} provider={self.config.provider} "
                    f"model={self.config.model} endpoint={endpoint} schema={schema.__name__} "
                    f"status={getattr(error, 'status_code', None)} "
                    f"request_id={getattr(error, 'request_id', None)}: {detail}"
                ) from error
            choice = response.choices[0] if response.choices else None
            message = getattr(choice, "message", None)
            content = getattr(message, "content", None) or ""
            finish_reason = getattr(choice, "finish_reason", None)
            metadata = {
                "role": self.config.role, "provider": self.config.provider,
                "model": self.config.model, "schema": schema.__name__,
                "response_id": getattr(response, "id", None),
                "request_id": getattr(response, "_request_id", None),
                "finish_reason": finish_reason, "chars": len(content),
                "completion_tokens": getattr(getattr(response, "usage", None), "completion_tokens", None),
            }
            if getattr(message, "refusal", None) or finish_reason == "content_filter":
                raise ValueError(f"LLM response refused: {json.dumps(metadata, ensure_ascii=False)}")
            validation_error = None
            if not content.strip():
                kind = "empty_response"
                errors = [{"type": kind, "msg": "Response contains no JSON content"}]
            elif finish_reason == "length":
                kind = "truncated_response"
                errors = [{"type": kind, "msg": "Output token limit reached; response is not complete"}]
            else:
                try:
                    return schema.model_validate_json(content)
                except ValidationError as error:
                    validation_error = error
                    errors = error.errors(include_input=False, include_context=False)
                    kind = "invalid_json" if any(e["type"] == "json_invalid" for e in errors) else "schema_validation"
            details = json.dumps(errors, ensure_ascii=False)
            metadata["kind"] = kind
            if attempt == 2:
                raise ValueError(
                    f"invalid {schema.__name__} after 3 attempts: "
                    f"{json.dumps(metadata, ensure_ascii=False)}; errors={details}"
                ) from validation_error
            if kind == "schema_validation":
                # A complete candidate is useful for repairing values/representation.
                messages = base_messages + [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": (
                        "Sửa phản hồi trên theo output_schema và contract; giữ dữ kiện hợp lệ, "
                        f"sửa trường vi phạm, không bịa thông tin để vượt kiểm tra. Lỗi: {details}"
                    )},
                ]
            else:
                # Never teach the model to continue a broken or all-whitespace reply.
                messages = base_messages + [{"role": "user", "content": (
                    "Phản hồi trước rỗng hoặc chưa phải JSON hoàn chỉnh. "
                    "Tạo lại TOÀN BỘ phản hồi từ yêu cầu gốc theo output_schema; "
                    "không tiếp tục chuỗi JSON dở dang, không thêm lời giải thích hoặc "
                    "khoảng trắng thừa, không bỏ trường/lượt bắt buộc. "
                    f"Lỗi: {details}"
                )}]
        raise RuntimeError("No JSON response")
