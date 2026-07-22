"""OpenAI-compatible chat client with optional streaming (VLLM_G9V_* env)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Generator

import requests


@dataclass
class LLMConfig:
    base_url: str = field(
        default_factory=lambda: os.environ.get(
            "VLLM_G9V_BASE_URL", "http://10.31.112.47:8000/v1"
        )
    )
    api_key: str = field(
        default_factory=lambda: os.environ.get("VLLM_G9V_API_KEY", "EMPTY")
    )
    model: str = field(
        default_factory=lambda: os.environ.get("VLLM_G9V_MODEL", "G9-V-Med")
    )
    provider_id: str | None = None
    temperature: float = field(
        default_factory=lambda: float(os.environ.get("VLLM_G9V_TEMPERATURE", "0"))
    )
    max_tokens: int = field(
        default_factory=lambda: int(os.environ.get("VLLM_G9V_MAX_TOKENS", "7000"))
    )
    timeout: int = field(
        default_factory=lambda: int(os.environ.get("VLLM_G9V_TIMEOUT", "420"))
    )
    max_retries: int = 3
    # Qwen3.x 混合思考：False=关闭 thinking；None=不传该字段
    enable_thinking: bool | None = None


def _headers(cfg: LLMConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    return headers


def _payload(
    cfg: LLMConfig,
    messages: list[dict[str, Any]],
    *,
    stream: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "max_tokens": max_tokens if max_tokens is not None else cfg.max_tokens,
        "stream": stream,
    }
    if cfg.provider_id:
        body["providerId"] = cfg.provider_id
    # 兼容热重载时旧 LLMConfig 实例缺少该字段
    enable_thinking = getattr(cfg, "enable_thinking", None)
    if enable_thinking is not None:
        flag = bool(enable_thinking)
        body["enable_thinking"] = flag
        # 本地 vLLM / Qwen3.x：chat_template_kwargs（关闭后才稳定输出正式答覆）
        body["chat_template_kwargs"] = {"enable_thinking": flag}
    return body


def ping(cfg: LLMConfig | None = None) -> dict[str, Any]:
    """Minimal non-stream call to verify API credentials and model availability."""
    cfg = cfg or LLMConfig()
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    payload = _payload(
        cfg,
        [{"role": "user", "content": "只回复 OK"}],
        max_tokens=8,
    )
    last_err = ""
    # 探活用短超时，避免拖垮前端首屏
    ping_timeout = min(int(cfg.timeout or 60), 8)
    for attempt in range(min(cfg.max_retries, 2)):
        try:
            resp = requests.post(
                url, headers=_headers(cfg), json=payload, timeout=ping_timeout
            )
            if not resp.ok:
                last_err = f"HTTP {resp.status_code}: {resp.text[:500]}"
                time.sleep(2 * (attempt + 1))
                continue
            data = resp.json()
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            content = msg.get("content") or msg.get("reasoning_content") or ""
            return {
                "ok": True,
                "model": cfg.model,
                "base_url": cfg.base_url,
                "reply": str(content).strip()[:32],
            }
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            time.sleep(2 * (attempt + 1))
    return {"ok": False, "error": last_err or "ping failed", "model": cfg.model}


def chat_complete(
    messages: list[dict[str, Any]],
    cfg: LLMConfig | None = None,
    *,
    max_tokens: int | None = None,
) -> str:
    """Non-streaming chat completion; returns assistant text."""
    cfg = cfg or LLMConfig()
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    payload = _payload(cfg, messages, stream=False, max_tokens=max_tokens)
    last_err = ""
    for attempt in range(cfg.max_retries):
        try:
            resp = requests.post(
                url, headers=_headers(cfg), json=payload, timeout=cfg.timeout
            )
            if not resp.ok:
                last_err = f"HTTP {resp.status_code}: {resp.text[:800]}"
                time.sleep(2 * (attempt + 1))
                continue
            data = resp.json()
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            return str(msg.get("content") or msg.get("reasoning_content") or "")
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(last_err or "chat completion failed")


def stream_chat(
    messages: list[dict[str, Any]],
    cfg: LLMConfig | None = None,
) -> Generator[str, None, None]:
    """Yield text deltas from a streaming chat completion.

    If a stream finishes with no delta content while still returning 200,
    fall back to a non-stream completion.
    """
    cfg = cfg or LLMConfig()
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    payload = _payload(cfg, messages, stream=True)
    yielded_any = False
    with requests.post(
        url,
        headers=_headers(cfg),
        json=payload,
        stream=True,
        timeout=cfg.timeout,
    ) as resp:
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:800]}")
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            chunk = raw[5:].strip()
            if chunk == "[DONE]":
                break
            try:
                data = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            choices = data.get("choices") or []
            if not choices:
                continue
            choice = choices[0] or {}
            delta = choice.get("delta") or {}
            piece = delta.get("content")
            if piece is None:
                piece = delta.get("reasoning_content")
            if piece is None:
                piece = delta.get("text")
            if piece is None:
                msg = choice.get("message") or {}
                piece = msg.get("content") or msg.get("reasoning_content")
            if piece:
                yielded_any = True
                yield str(piece)

    if not yielded_any:
        # Stream ended with zero tokens — retry once without streaming.
        text = chat_complete(messages, cfg)
        if text:
            yield text


def split_stream_sections(full_text: str) -> tuple[str, str]:
    """Split model output into section 一 (modality) and sections 二–五 (assessment)."""
    markers = ["\n二、", "二、本阶段处置措施"]
    for marker in markers:
        idx = full_text.find(marker)
        if idx >= 0:
            return full_text[:idx].strip(), full_text[idx:].lstrip()
    return full_text.strip(), ""
