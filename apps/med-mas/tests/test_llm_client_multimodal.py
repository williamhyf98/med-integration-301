"""tests.test_llm_client_multimodal

覆盖 :meth:`LLMClient.chat_multimodal` 与 :meth:`chat_multimodal_json`：

- 图片文件正确编码为 base64 data URL 塞进 image_url 消息
- 系统提示 + 文本块 + 图片块 顺序拼装
- json 降级梯度对多模态也生效
- 空 image_paths 也能只走文本
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, List

import pytest
from PIL import Image

from backend.utils.llm_client import (
    FALLBACK_JSON_STRICT,
    FALLBACK_MARKDOWN,
    FALLBACK_REGEX,
    LLMClient,
    LLMError,
)


# ---------------------------------------------------------------------------
# Fake completion 结构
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
    model: str = "fake-vl"
    usage: Any = None


def _make_completion(text: str) -> _FakeCompletion:
    return _FakeCompletion(choices=[_FakeChoice(message=_FakeMessage(content=text))])


class _RecordingAPI:
    """按顺序返回预制响应；把入参 payload 存下来供断言。"""

    def __init__(self, sequence):
        self._seq = list(sequence)
        self.calls: List[dict] = []

    async def create(self, **payload):
        self.calls.append(payload)
        nxt = self._seq.pop(0) if self._seq else _make_completion("{}")
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _install_fake(monkeypatch, llm: LLMClient, sequence):
    api = _RecordingAPI(sequence)

    class _Comp:
        def __init__(self, api):
            self.completions = api

    monkeypatch.setattr(llm._client, "chat", _Comp(api))
    async def _no_sleep(_): return
    monkeypatch.setattr("backend.utils.llm_client.asyncio.sleep", _no_sleep)
    return api


@pytest.fixture
def tiny_png(tmp_path):
    """生成一张 8x8 红色 PNG，供多模态测试用。"""

    img = Image.new("RGB", (8, 8), color=(255, 0, 0))
    p = tmp_path / "tiny.png"
    img.save(p, format="PNG")
    return p


# ---------------------------------------------------------------------------
# 用例
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_chat_multimodal_wraps_images_as_data_url(monkeypatch, tiny_png):
    llm = LLMClient()
    api = _install_fake(monkeypatch, llm, [_make_completion("hello from VL")])

    resp = await llm.chat_multimodal(
        system_prompt="you are a vision expert",
        text_parts=["patient X, chest CR"],
        image_paths=[str(tiny_png)],
    )
    assert resp.content == "hello from VL"

    assert len(api.calls) == 1
    payload = api.calls[0]
    # payload.messages = [system, user(content=[text, image_url])]
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1]["role"] == "user"
    user_content = payload["messages"][1]["content"]
    assert isinstance(user_content, list)
    text_blocks = [c for c in user_content if c["type"] == "text"]
    image_blocks = [c for c in user_content if c["type"] == "image_url"]
    assert len(text_blocks) == 1
    assert text_blocks[0]["text"] == "patient X, chest CR"
    assert len(image_blocks) == 1
    url = image_blocks[0]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    # base64 部分必须能 decode 回 PNG magic bytes
    payload_b64 = url.split(",", 1)[1]
    decoded = base64.b64decode(payload_b64)
    assert decoded.startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.asyncio
async def test_chat_multimodal_no_images_pure_text_ok(monkeypatch):
    """image_paths=[] 应仍能只发文本。"""

    llm = LLMClient()
    _install_fake(monkeypatch, llm, [_make_completion("ok")])
    resp = await llm.chat_multimodal(
        system_prompt="sys",
        text_parts=["hello"],
        image_paths=[],
    )
    assert resp.content == "ok"


@pytest.mark.asyncio
async def test_chat_multimodal_skips_unreadable_image(monkeypatch, tiny_png, tmp_path):
    """不存在的图片路径应被跳过（不崩溃）。"""

    llm = LLMClient()
    api = _install_fake(monkeypatch, llm, [_make_completion("ok")])
    fake_path = tmp_path / "not_exist.png"
    resp = await llm.chat_multimodal(
        system_prompt="sys",
        text_parts=["a"],
        image_paths=[str(tiny_png), str(fake_path)],
    )
    assert resp.content == "ok"
    user_content = api.calls[0]["messages"][1]["content"]
    image_blocks = [c for c in user_content if c["type"] == "image_url"]
    assert len(image_blocks) == 1  # fake_path 应被跳过


@pytest.mark.asyncio
async def test_chat_multimodal_raises_when_all_empty(monkeypatch, tmp_path):
    """text_parts + image_paths 全空应抛 LLMError（防误调用）。"""

    llm = LLMClient()
    _install_fake(monkeypatch, llm, [])
    with pytest.raises(LLMError):
        await llm.chat_multimodal(
            system_prompt="sys",
            text_parts=[""],
            image_paths=[str(tmp_path / "nonexistent.png")],
        )


@pytest.mark.asyncio
async def test_chat_multimodal_json_strict_success(monkeypatch, tiny_png):
    llm = LLMClient()
    payload = {"modality": "CR", "narrative": "双肺清晰",
               "consistency_with_xml_report": "consistent"}
    _install_fake(monkeypatch, llm, [_make_completion(json.dumps(payload))])
    resp = await llm.chat_multimodal_json(
        system_prompt="sys",
        text_parts=["ctx"],
        image_paths=[str(tiny_png)],
    )
    assert resp.fallback_level == FALLBACK_JSON_STRICT
    assert resp.data == payload


@pytest.mark.asyncio
async def test_chat_multimodal_json_regex_fallback(monkeypatch, tiny_png):
    """LLM 3 次都返回非 JSON，走 regex 兜底。"""

    llm = LLMClient()
    body = "narrative=chest normal, ct_ratio approx 0.49"
    _install_fake(monkeypatch, llm, [_make_completion(body)] * 3)
    resp = await llm.chat_multimodal_json(
        system_prompt="sys",
        text_parts=["ctx"],
        image_paths=[str(tiny_png)],
        regex_fallbacks={"narrative": r"narrative=([^,]+)"},
    )
    assert resp.fallback_level == FALLBACK_REGEX
    assert resp.data == {"narrative": "chest normal"}


@pytest.mark.asyncio
async def test_chat_multimodal_json_markdown_final_fallback(monkeypatch, tiny_png):
    """完全无法结构化时 fallback_level=markdown。"""

    llm = LLMClient()
    _install_fake(monkeypatch, llm, [_make_completion("free markdown text")] * 3)
    resp = await llm.chat_multimodal_json(
        system_prompt="sys",
        text_parts=["ctx"],
        image_paths=[str(tiny_png)],
    )
    assert resp.fallback_level == FALLBACK_MARKDOWN
    assert resp.data == {"_raw_markdown": "free markdown text"}
