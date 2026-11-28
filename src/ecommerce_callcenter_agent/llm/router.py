"""Read model deployments from YAML and resolve their API keys."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "model.yaml"


def load_model_list(path: str | Path = DEFAULT_CONFIG_PATH) -> list[dict[str, Any]]:
    """Return deployments suitable for ``litellm.Router(model_list=...)``.

    ``DEEPSEEK_BASE_URL`` overrides the API base for DeepSeek deployments when set.

    YAML's ``litellm_params.api_key`` contains an environment variable name. A deployment
    whose variable is unset or empty is left out, so a provider used only as a fallback
    does not stop the whole system from starting. ``KeyError`` is raised only when no
    deployment has a key. This function does not load ``.env`` files or apply
    ``router_settings``; pass the result to :func:`available_router_settings`.
    """
    with Path(path).open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)

    model_list: list[dict[str, Any]] = []
    missing: set[str] = set()
    deepseek_base = os.environ.get("DEEPSEEK_BASE_URL", "").strip()
    for deployment in config["model_list"]:
        params = deployment["litellm_params"]
        value = os.environ.get(params["api_key"], "").strip()
        if not value:
            missing.add(params["api_key"])
            continue
        params["api_key"] = value
        if deepseek_base and params["model"].startswith("deepseek/"):
            params["api_base"] = deepseek_base
        model_list.append(deployment)
    if not model_list:
        raise KeyError("No model has an API key; set one of: " + ", ".join(sorted(missing)))
    return model_list


def available_router_settings(settings: dict[str, Any],
                              model_list: list[dict[str, Any]]) -> dict[str, Any]:
    """Drop fallback routes that name a deployment left out for lack of a key."""
    names = {deployment["model_name"] for deployment in model_list}
    fallbacks = []
    for route in settings.get("fallbacks", []):
        for alias, targets in route.items():
            kept = [target for target in targets if target in names]
            if alias in names and kept:
                fallbacks.append({alias: kept})
    return {**settings, "fallbacks": fallbacks} if "fallbacks" in settings else dict(settings)

if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    models = load_model_list()
    print(f"Loaded {len(models)} models from {DEFAULT_CONFIG_PATH}")
    for deployment in models:
        print(f"- {deployment['model_name']}: {deployment['litellm_params']['model']}")
