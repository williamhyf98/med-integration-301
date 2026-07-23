"""tests.test_llm_client

验证 LLMClient：
1. 一次成功 -> content 正常返回
2. 前 2 次瞬时错误 + 第 3 次成功 -> 触发 3 次尝试
3. chat_json 全部返回非法 JSON -> 走到 regex 回退
4. chat_json 完全无 JSON 且无 regex 兜底 -> 走到 markdown 兜底
5. BadRequestError 立即抛出，不重试
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, List

import pytest

from backend.utils.llm_client import (
    FALLBACK_JSON_STRICT,
    FALLBACK_MARKDOWN,
    FALLBACK_REGEX,
    LLMBadRequestError,
    LLMClient,
    LLMRetryExhaustedError,
)


# ---------------------------------------------------------------------------
# Fake OpenAI-compatible completion object
# ---------------------------------------------------------------------------
@dataclass
class _FakeMessage:
    content: str


@dataclass
class _FakeChoice:
    message: _FakeMessage


@dataclass
class _FakeCompletion:
    choices: List[_FakeChoice]
    model: str = "fake"
    usage: Any = None


def _make_completion(text: str) -> _FakeCompletion:
    return _FakeCompletion(choices=[_FakeChoice(message=_FakeMessage(content=text))])


class _RecordingAPI:
    """把 async create() 记录调用次数并按预制序列返回或抛出。"""

    def __init__(self, sequence):
        self._seq = list(sequence)
        self.calls: List[dict] = []

    async def create(self, **payload):
        self.calls.append(payload)
        if not self._seq:
            raise RuntimeError("sequence exhausted")
        nxt = self._seq.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _install_fake(monkeypatch, llm: LLMClient, sequence):
    api = _RecordingAPI(sequence)

    class _Comp:
        def __init__(self, api):
            self.completions = api

    monkeypatch.setattr(llm._client, "chat", _Comp(api))
    # 关掉真正的退避 sleep，测试更快
    monkeypatch.setattr("backend.utils.llm_client.asyncio.sleep", _no_sleep)
    return api


async def _no_sleep(_):
    return


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_chat_success(monkeypatch):
    llm = LLMClient()
    api = _install_fake(monkeypatch, llm, [_make_completion("hello")])
    resp = await llm.chat(messages=[{"role": "user", "content": "hi"}])
    assert resp.content == "hello"
    assert resp.attempts == 1
    assert len(api.calls) == 1


@pytest.mark.asyncio
async def test_chat_retries_then_succeeds(monkeypatch):
    from openai import APIConnectionError

    llm = LLMClient()
    # 前两次瞬时错误，第三次成功
    exc1 = APIConnectionError(request=object())  # type: ignore[arg-type]
    exc2 = APIConnectionError(request=object())  # type: ignore[arg-type]
    api = _install_fake(monkeypatch, llm, [exc1, exc2, _make_completion("ok")])
    resp = await llm.chat(messages=[{"role": "user", "content": "hi"}])
    assert resp.content == "ok"
    assert resp.attempts == 3
    assert len(api.calls) == 3


@pytest.mark.asyncio
async def test_chat_retries_exhausted(monkeypatch):
    from openai import APIConnectionError

    llm = LLMClient()
    seq = [APIConnectionError(request=object())] * 3  # type: ignore[arg-type]
    _install_fake(monkeypatch, llm, seq)
    with pytest.raises(LLMRetryExhaustedError):
        await llm.chat(messages=[{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_bad_request_not_retried(monkeypatch):
    from openai import BadRequestError

    llm = LLMClient()
    body = {"error": {"message": "context too long"}}
    exc = BadRequestError("boom", response=_make_dummy_http_response(400, body), body=body)  # type: ignore[arg-type]
    api = _install_fake(monkeypatch, llm, [exc, _make_completion("should not be reached")])
    with pytest.raises(LLMBadRequestError):
        await llm.chat(messages=[{"role": "user", "content": "hi"}])
    assert len(api.calls) == 1


@pytest.mark.asyncio
async def test_chat_json_strict_ok(monkeypatch):
    llm = LLMClient()
    payload = {"features": [{"name": "BNP", "abnormality": "high"}]}
    _install_fake(monkeypatch, llm, [_make_completion(json.dumps(payload))])
    resp = await llm.chat_json(messages=[{"role": "user", "content": "x"}])
    assert resp.fallback_level == FALLBACK_JSON_STRICT
    assert resp.data == payload


@pytest.mark.asyncio
async def test_chat_json_cleaned_from_code_fence(monkeypatch):
    llm = LLMClient()
    body = "```json\n{\"features\": []}\n```"
    _install_fake(monkeypatch, llm, [_make_completion(body)])
    resp = await llm.chat_json(messages=[{"role": "user", "content": "x"}])
    assert resp.fallback_level in ("json_cleaned", "json")
    assert resp.data == {"features": []}


@pytest.mark.asyncio
async def test_chat_json_regex_fallback(monkeypatch):
    """3 次 JSON 都失败，走到 regex 抽取。"""

    llm = LLMClient()
    bad_body = "sorry, cannot format, but subjective=chest pain here"
    _install_fake(monkeypatch, llm, [_make_completion(bad_body)] * 3)
    resp = await llm.chat_json(
        messages=[{"role": "user", "content": "x"}],
        regex_fallbacks={"subjective": r"subjective=([^\s]+)"},
    )
    assert resp.fallback_level == FALLBACK_REGEX
    assert resp.data == {"subjective": "chest"}


@pytest.mark.asyncio
async def test_chat_json_markdown_final_fallback(monkeypatch):
    llm = LLMClient()
    _install_fake(monkeypatch, llm, [_make_completion("free markdown text")] * 3)
    resp = await llm.chat_json(messages=[{"role": "user", "content": "x"}])
    assert resp.fallback_level == FALLBACK_MARKDOWN
    assert resp.data == {"_raw_markdown": "free markdown text"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _make_dummy_http_response(status_code, body):
    """构造 openai SDK 期望的 httpx.Response 假对象。"""

    import httpx

    req = httpx.Request("POST", "http://dummy/v1/chat/completions")
    return httpx.Response(status_code=status_code, json=body, request=req)
