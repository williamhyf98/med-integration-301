"""Per-model API routing — G9-V-Med via local/remote vLLM only."""

from __future__ import annotations

import os

from llm_client import LLMConfig

LOCAL_G9V_MODEL = "G9-V-Med"

AVAILABLE_MODELS: list[dict[str, str]] = [
    {"name": LOCAL_G9V_MODEL, "display_name": "G9-V-Med", "provider": "vllm"},
]


def config_for_model(model: str | None = None) -> LLMConfig:
    """Always route analysis to G9-V-Med (VLLM_G9V_*)."""
    _ = model  # 前端可能仍传模型名；统一走 G9
    api_model = os.environ.get("VLLM_G9V_MODEL", LOCAL_G9V_MODEL)
    thinking_raw = (os.environ.get("VLLM_G9V_ENABLE_THINKING", "0") or "0").strip().lower()
    enable_thinking = thinking_raw in {"1", "true", "yes", "on"}
    return LLMConfig(
        base_url=os.environ.get("VLLM_G9V_BASE_URL", "http://10.31.112.47:8000/v1"),
        api_key=os.environ.get("VLLM_G9V_API_KEY", "EMPTY"),
        model=api_model,
        provider_id=None,
        temperature=float(os.environ.get("VLLM_G9V_TEMPERATURE", "0")),
        max_tokens=int(os.environ.get("VLLM_G9V_MAX_TOKENS", "7000")),
        timeout=int(os.environ.get("VLLM_G9V_TIMEOUT", "420")),
        enable_thinking=enable_thinking,
    )
