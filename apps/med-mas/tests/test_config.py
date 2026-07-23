"""tests.test_config

保证核心常量清单被正确读取，并保证 alias（团队清单命名）优先生效。
"""

from __future__ import annotations

import os

import pytest

from backend.core.config import get_settings


def test_default_values_match_team_constants(monkeypatch):
    """默认值必须与团队常量清单严格一致。"""

    for k in (
        "LLM_API_BASE", "LLM_BASE_URL", "LLM_MODEL_NAME", "LLM_API_KEY", "LLM_TEMPERATURE",
        "RAG_API_BASE", "RAG_BASE_URL",
        "SYSTEM_MAX_RETRIES", "RETRY_MAX_ATTEMPTS",
        "MAX_REFLECTION_ITERATIONS", "REFLECTION_MAX_ITERATIONS",
    ):
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()

    s = get_settings()
    assert s.llm.base_url == "http://10.31.112.47:8000/v1"
    assert s.llm.model_name == "Qwen3.5-122B-A10B-stage3-16k-ckpt212"
    assert s.llm.api_key == "EMPTY"
    assert s.llm.temperature == pytest.approx(0.1)
    # MedRAS 团队实测契约：POST http://127.0.0.1:18080/retrieve
    assert s.rag.base_url == "http://127.0.0.1:18080"
    assert s.rag.retrieve_path == "/retrieve"
    assert s.rag.request_style == "medras"
    assert s.rag.max_chars_per_chunk == 300
    assert s.retry.max_attempts == 3
    assert s.retry.backoff_delays_seconds == [1.0, 3.0, 7.0]
    assert s.reflection.max_iterations == 2
    assert s.reflection.max_scribe_reflections == 2
    assert s.reflection.max_critique_callbacks == 2


def test_team_alias_names_take_effect(monkeypatch):
    """LLM_API_BASE / RAG_API_BASE / SYSTEM_MAX_RETRIES / MAX_REFLECTION_ITERATIONS
    应能直接读取。"""

    monkeypatch.setenv("LLM_API_BASE", "http://vllm-prod:9000/v1")
    monkeypatch.setenv("RAG_API_BASE", "http://rag-prod:65507/v1")
    monkeypatch.setenv("SYSTEM_MAX_RETRIES", "5")
    monkeypatch.setenv("MAX_REFLECTION_ITERATIONS", "3")
    get_settings.cache_clear()

    s = get_settings()
    assert s.llm.base_url == "http://vllm-prod:9000/v1"
    assert s.rag.base_url == "http://rag-prod:65507/v1"
    assert s.retry.max_attempts == 5
    assert s.reflection.max_iterations == 3
    assert s.reflection.max_scribe_reflections == 3
    assert s.reflection.max_critique_callbacks == 3


def test_field_native_names_also_accepted(monkeypatch):
    """反向兼容：LLM_BASE_URL 等原生命名同样接受。"""

    monkeypatch.setenv("LLM_BASE_URL", "http://alt-llm:1234/v1")
    monkeypatch.setenv("RAG_BASE_URL", "http://alt-rag:5678/v1")
    monkeypatch.setenv("RETRY_MAX_ATTEMPTS", "4")
    get_settings.cache_clear()
    s = get_settings()
    assert s.llm.base_url == "http://alt-llm:1234/v1"
    assert s.rag.base_url == "http://alt-rag:5678/v1"
    assert s.retry.max_attempts == 4


def test_backoff_helper():
    get_settings.cache_clear()
    s = get_settings()
    # 索引越界应返回最后一个值，不越界
    assert s.retry.get_backoff(0) == 1.0
    assert s.retry.get_backoff(1) == 3.0
    assert s.retry.get_backoff(2) == 7.0
    assert s.retry.get_backoff(100) == 7.0


def test_to_safe_dict_redacts_secrets(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-supersecretlongkey")
    monkeypatch.setenv("STORAGE_POSTGRES_DSN", "postgres://u:pw@h/d")
    get_settings.cache_clear()

    d = get_settings().to_safe_dict()
    assert "sk-supersecretlongkey" not in str(d)
    assert "pw" not in str(d)


def test_reflection_override(monkeypatch):
    monkeypatch.setenv("MAX_REFLECTION_ITERATIONS", "2")
    monkeypatch.setenv("REFLECTION_MAX_CRITIQUE_CALLBACKS_OVERRIDE", "5")
    get_settings.cache_clear()
    s = get_settings()
    assert s.reflection.max_iterations == 2
    assert s.reflection.max_scribe_reflections == 2
    assert s.reflection.max_critique_callbacks == 5
