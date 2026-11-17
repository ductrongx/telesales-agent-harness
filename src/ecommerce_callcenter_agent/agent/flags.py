"""Switches for the v2 latency changes, read when used so an A/B run sets them per process."""
import os


def _on(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in {"1", "true", "yes", "on"}


def rewrite_policy() -> str:
    """"all": every guard may ask the model to rewrite (v1). "critical": only guards that need a
    tool (grounding, a required transfer) rewrite; the rest are fixed in place."""
    value = os.environ.get("SUDO_REWRITE_POLICY", "all").strip().lower()
    return value if value in {"all", "critical"} else "all"


def prefetch_enabled() -> bool:
    return _on("SUDO_PREFETCH", "0")


def extract_concurrent() -> bool:
    return _on("SUDO_EXTRACT_CONCURRENT", "0")


def api_warmup_enabled() -> bool:
    return _on("API_WARMUP", "1")
