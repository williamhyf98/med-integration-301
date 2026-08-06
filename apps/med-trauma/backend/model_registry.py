"""Per-model API routing — synced read-only from dialogue's model registry."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from llm_client import LLMConfig

_HERE = Path(__file__).resolve().parent
# 301: apps/med-trauma/backend -> repo/shared/python
# offline: app/trauma-backend -> <pkg>/shared/python
for _candidate in (
    _HERE.parents[3] / "shared" / "python",
    _HERE.parents[2] / "shared" / "python",
):
    if _candidate.is_dir():
        _path = str(_candidate)
        if _path not in sys.path:
            sys.path.insert(0, _path)
        break

from dialogue_model_registry import (  # noqa: E402
    default_model_name,
    effective_api_key,
    get_model_record,
    list_public_models,
)


def list_available_models() -> tuple[list[dict], str]:
    models, default = list_public_models()
    return models, default


def config_for_model(model: str | None = None) -> LLMConfig:
    """Route analysis to the selected dialogue-registered model."""
    record = get_model_record(model)
    instruct = record.get("recommended_params_instruct") or {}
    temperature = float(instruct.get("temperature", 0.0))
    max_tokens = int(
        os.environ.get(
            "VLLM_G9V_MAX_TOKENS",
            str(record.get("recommended_max_tokens") or 7000),
        )
    )
    timeout = int(os.environ.get("VLLM_G9V_TIMEOUT", "420"))
    thinking_raw = (os.environ.get("VLLM_G9V_ENABLE_THINKING", "") or "").strip().lower()
    if thinking_raw in {"1", "true", "yes", "on"}:
        enable_thinking = True
    elif thinking_raw in {"0", "false", "no", "off"}:
        enable_thinking = False
    else:
        enable_thinking = bool(record.get("default_think", False))

    return LLMConfig(
        base_url=record["api_base"],
        api_key=effective_api_key(record),
        model=record["model_id"],
        provider_id=None,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        enable_thinking=enable_thinking,
    )


# Backward-compatible aliases used by older imports / tests.
AVAILABLE_MODELS: list[dict] = []


def _refresh_available_models() -> None:
    models, _default = list_available_models()
    AVAILABLE_MODELS[:] = models


_refresh_available_models()

__all__ = [
    "AVAILABLE_MODELS",
    "config_for_model",
    "default_model_name",
    "list_available_models",
]
