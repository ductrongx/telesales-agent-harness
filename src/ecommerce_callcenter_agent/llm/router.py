"""Read model deployments from YAML and resolve their API keys."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "model.yaml"


def load_model_list(path: str | Path = DEFAULT_CONFIG_PATH) -> list[dict[str, Any]]:
    """Return deployments suitable for ``litellm.Router(model_list=...)``.

    YAML's ``litellm_params.api_key`` contains an environment variable name.
    All other deployment fields are returned unchanged. Missing API key
    variables raise ``KeyError``. This function does not load ``.env`` files
    or apply ``router_settings``.
    """
    with Path(path).open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)

    model_list: list[dict[str, Any]] = config["model_list"]
    for deployment in model_list:
        params = deployment["litellm_params"]
        params["api_key"] = os.environ[params["api_key"]]

    return model_list

if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    models = load_model_list()
    print(f"Loaded {len(models)} models from {DEFAULT_CONFIG_PATH}")
    for deployment in models:
        print(f"- {deployment['model_name']}: {deployment['litellm_params']['model']}")
