from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ecommerce_callcenter_agent.audio.corrections import DEFAULT_CORRECTIONS_PATH
from ecommerce_callcenter_agent.audio.diarization import DiarizationConfig
from ecommerce_callcenter_agent.callback_rules import parse as parse_callback_time
from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_CORPUS as DEFAULT_POLICY_DIR, DEFAULT_INDEX as DEFAULT_RAG_INDEX
from ecommerce_callcenter_agent.skills import registry as _skill_registry

DEFAULT_SKILLS_DIR = Path(_skill_registry.__file__).resolve().parent
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH


REPO_ROOT = DEFAULT_CONFIG_PATH.parent.parent
DEFAULT_MCP_CONFIG_PATH = DEFAULT_CONFIG_PATH.parent / "mcp.json"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8000
    model: str = "fast"
    model_config_path: Path = DEFAULT_CONFIG_PATH
    mcp_config_path: Path = DEFAULT_MCP_CONFIG_PATH
    memory_db: Path | None = None
    improvement_db: Path | None = None
    default_reviewer: str = ""
    c5_demo_enabled: bool = False
    chat_db: Path | None = None
    callback_simulation_now: str | None = None
    agent_timeout: float = 120.0
    audio_timeout: float = 120.0
    upload_max_bytes: int = 52_428_800
    asr_model: str = "small"
    asr_device: str = "cpu"
    asr_compute_type: str = "int8"
    asr_corrections_path: Path = DEFAULT_CORRECTIONS_PATH
    asr_sku_reading_mode: Literal["both", "spelled", "joined"] = "both"
    audio_extractor: Literal["local-rules", "llm"] = "llm"
    diarization_backend: Literal["sherpa-onnx", "sherpa-onnx-windowed", "sherpa-onnx-adaptive", "pyannote"] = "sherpa-onnx-adaptive"
    diarization_model_dir: Path | None = None
    diarization_role_model: Path | None = REPO_ROOT / "configs" / "team-role-v1.json"
    diarization_device: str = "cpu"
    diarization_num_speakers: int | None = Field(default=None, gt=0)
    diarization_num_threads: int = Field(default=2, gt=0)
    extraction_batch_size: int = Field(default=12, gt=0)
    audio_max_duration_seconds: float = 1800.0
    #: Chỉ đọc: thư mục policy gốc và chỉ mục RAG đã dựng sẵn (api/policy.py không ghi).
    policy_dir: Path = DEFAULT_POLICY_DIR
    rag_index: Path = DEFAULT_RAG_INDEX
    skills_dir: Path = DEFAULT_SKILLS_DIR
    json_max_bytes: int = 65_536
    cors_origins: list[str] = Field(default_factory=list)

    @field_validator("callback_simulation_now")
    @classmethod
    def validate_callback_simulation_now(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        parse_callback_time(value)
        return value

    @field_validator("memory_db", "improvement_db", "chat_db", mode="before")
    @classmethod
    def optional_database_path(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @model_validator(mode="after")
    def separate_databases(self):
        configured = [(name, path) for name, path in (
            ("chat", self.chat_db), ("memory", self.memory_db),
            ("improvement", self.improvement_db)) if path is not None]
        for index, (left_name, left) in enumerate(configured):
            for right_name, right in configured[index + 1:]:
                same = left.resolve() == right.resolve() or (
                    left.exists() and right.exists() and left.samefile(right))
                if same:
                    raise ValueError(f"{left_name} and {right_name} require separate database files")
        return self

    @field_validator("host", "model", "asr_model", "asr_device", "asr_compute_type",
                     "diarization_device")
    @classmethod
    def require_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("port")
    @classmethod
    def validate_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be between 1 and 65535")
        return value

    @field_validator("agent_timeout", "audio_timeout", "audio_max_duration_seconds")
    @classmethod
    def validate_timeout(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("must be finite and positive")
        return value

    @field_validator("upload_max_bytes", "json_max_bytes")
    @classmethod
    def validate_size(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, value: list[str]) -> list[str]:
        origins = [origin.strip() for origin in value]
        if any(not origin or "*" in origin for origin in origins):
            raise ValueError("CORS origins must be explicit origins")
        return origins

    def audio_diarization_config(self) -> DiarizationConfig:
        return DiarizationConfig(
            backend=self.diarization_backend, model_dir=self.diarization_model_dir,
            device=self.diarization_device, num_speakers=self.diarization_num_speakers,
            num_threads=self.diarization_num_threads, role_model_path=self.diarization_role_model,
        )

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv(REPO_ROOT / ".env", override=False)
        env = os.environ
        values: dict[str, object] = {}
        mapping: tuple[tuple[str, str], ...] = (
            ("host", "API_HOST"), ("port", "API_PORT"), ("model", "API_MODEL"),
            ("model_config_path", "API_MODEL_CONFIG"), ("mcp_config_path", "API_MCP_CONFIG"),
            ("memory_db", "API_MEMORY_DB"),
            ("improvement_db", "API_IMPROVEMENT_DB"),
            ("default_reviewer", "API_DEFAULT_REVIEWER"),
            ("c5_demo_enabled", "API_C5_DEMO_ENABLED"),
            ("chat_db", "API_CHAT_DB"),
            ("callback_simulation_now", "API_CALLBACK_SIMULATION_NOW"),
            ("agent_timeout", "API_AGENT_TIMEOUT"), ("audio_timeout", "API_AUDIO_TIMEOUT"),
            ("asr_model", "API_ASR_MODEL"), ("asr_device", "API_ASR_DEVICE"),
            ("asr_compute_type", "API_ASR_COMPUTE_TYPE"),
            ("asr_corrections_path", "API_ASR_CORRECTIONS_PATH"),
            ("asr_sku_reading_mode", "API_ASR_SKU_READING_MODE"),
            ("audio_extractor", "API_AUDIO_EXTRACTOR"),
            ("audio_max_duration_seconds", "API_AUDIO_MAX_DURATION_SECONDS"),
            ("policy_dir", "API_POLICY_DIR"), ("rag_index", "API_RAG_INDEX"),
            ("skills_dir", "API_SKILLS_DIR"),
            ("diarization_backend", "API_DIARIZATION_BACKEND"),
            ("diarization_model_dir", "API_DIARIZATION_MODEL_DIR"),
            ("diarization_role_model", "API_DIARIZATION_ROLE_MODEL"),
            ("diarization_device", "API_DIARIZATION_DEVICE"),
            ("diarization_num_speakers", "API_DIARIZATION_NUM_SPEAKERS"),
            ("diarization_num_threads", "API_DIARIZATION_NUM_THREADS"),
            ("extraction_batch_size", "API_EXTRACTION_BATCH_SIZE"),
            ("upload_max_bytes", "API_UPLOAD_MAX_BYTES"), ("json_max_bytes", "API_JSON_MAX_BYTES"),
        )
        converters = {"port": int, "agent_timeout": float, "audio_timeout": float,
                     "audio_max_duration_seconds": float,
                     "upload_max_bytes": int, "json_max_bytes": int,
                     "diarization_num_speakers": int, "diarization_num_threads": int,
                     "extraction_batch_size": int}
        for field, name in mapping:
            if name in env:
                values[field] = converters.get(field, str)(env[name])
        if "improvement_db" not in values and env.get("C5_DB_PATH"):
            values["improvement_db"] = env["C5_DB_PATH"]
        if "API_CORS_ORIGINS" in env:
            values["cors_origins"] = env["API_CORS_ORIGINS"].split(",")
        return cls(**values)
