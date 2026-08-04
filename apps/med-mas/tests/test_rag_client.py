"""tests.test_rag_client

用 respx mock RAG 接口，验证：
- MedRAS 团队真实契约（/retrieve + query + max_chars_per_chunk） → results 数组含
  chunk_id / text / title / data_layer / retrieval_blocked_by_assets / evidence_ids
- UltraRAG 官方风格（ret_psg 二维字符串数组）能被正确解析并生成 evidence_id
- 自定义结构化风格（results dict 数组含 evidence_id / blocked / grade）
- retrieval_blocked=True 会被识别
- evidence_id 缺失的条目被丢弃并计入 dropped
- 5xx 触发重试 (SYSTEM_MAX_RETRIES 次) 后成功
- 5xx 持续 3 次触发 RAGRetryExhaustedError
- 4xx 立即抛 RAGBadRequestError
- 请求体正确按各 request_style 构造
"""

from __future__ import annotations

import httpx
import pytest
import respx

from backend.utils.rag_client import (
    RAGBadRequestError,
    RAGClient,
    RAGRetryExhaustedError,
)


# ---------------------------------------------------------------------------
# MedRAS 真实契约
# ---------------------------------------------------------------------------
MEDRAS_BASE = "http://127.0.0.1:18080"
MEDRAS_URL = f"{MEDRAS_BASE}/retrieve"

# ---------------------------------------------------------------------------
# UltraRAG 兼容（老端口 :65507 仅作为 fixture 端口用于 respx mock，
# 无实际网络含义；与 MedRAS :18080 分开只是为了让两组 fixture 使用不同的
# URL 前缀避免 mock 路由冲突）
# ---------------------------------------------------------------------------
BASE = "http://127.0.0.1:65507/v1"
URL = f"{BASE}/search"


@pytest.fixture
def rag_settings_medras(monkeypatch):
    """MedRAS 团队真实契约（当前默认）。"""

    monkeypatch.setenv("RAG_API_BASE", MEDRAS_BASE)
    monkeypatch.setenv("SYSTEM_MAX_RETRIES", "3")
    monkeypatch.setenv("RAG_RETRIEVE_PATH", "/retrieve")
    monkeypatch.setenv("RAG_REQUEST_STYLE", "medras")
    # 显式 medras 解析器：即便 result 首条字段畸形也不退回 custom
    monkeypatch.setenv("RAG_RESPONSE_STYLE", "medras")
    monkeypatch.setenv("RAG_MAX_CHARS_PER_CHUNK", "300")
    from backend.core.config import get_settings
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def rag_client_medras(rag_settings_medras):
    return RAGClient()


@pytest.fixture
def rag_settings_ultrarag(monkeypatch):
    """UltraRAG 兼容风格（老 med-mas 与 UltraRAG 官方契约）。"""

    monkeypatch.setenv("RAG_API_BASE", BASE)
    monkeypatch.setenv("SYSTEM_MAX_RETRIES", "3")
    monkeypatch.setenv("RAG_RETRIEVE_PATH", "/search")
    monkeypatch.setenv("RAG_REQUEST_STYLE", "ultrarag")
    monkeypatch.setenv("RAG_RESPONSE_STYLE", "auto")
    from backend.core.config import get_settings
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def rag_settings_custom(monkeypatch):
    """向后兼容：strict custom 风格（老 med-mas 契约）。"""

    monkeypatch.setenv("RAG_API_BASE", BASE)
    monkeypatch.setenv("SYSTEM_MAX_RETRIES", "3")
    monkeypatch.setenv("RAG_RETRIEVE_PATH", "/search")
    monkeypatch.setenv("RAG_REQUEST_STYLE", "custom")
    monkeypatch.setenv("RAG_RESPONSE_STYLE", "custom")
    from backend.core.config import get_settings
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def rag_client_ultrarag(rag_settings_ultrarag):
    return RAGClient()


@pytest.fixture
def rag_client_custom(rag_settings_custom):
    return RAGClient()


@pytest.fixture
def no_sleep(monkeypatch):
    async def _s(_):
        return
    monkeypatch.setattr("backend.utils.rag_client.asyncio.sleep", _s)


# ---------------------------------------------------------------------------
# MedRAS 真实契约（当前默认）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@respx.mock
async def test_medras_retrieve_ok(rag_client_medras, no_sleep):
    """MedRAS 真实响应：results 含 chunk_id / text / title / data_layer / evidence_ids。"""

    payload = {
        "question": "心力衰竭 利尿剂",
        "top_k": 3,
        "results": [
            {
                "rank": 1,
                "score": 0.91,
                "chunk_id": "chunk_alpha_001",
                "doc_id": "guideline_hf_2024",
                "title": "《心力衰竭诊疗指南 2024》",
                "section_title": "第三章 药物治疗",
                "data_layer": "A1",
                "evidence_grade": "A",
                "evidence_quality": "high",
                "evidence_ids": ["ev_hf_1", "ev_hf_2"],
                "retrieval_blocked_by_assets": False,
                "text": "心力衰竭患者应首选 ACEI/ARB 与利尿剂联用。",
            },
            {
                "rank": 2,
                "score": 0.85,
                "chunk_id": "chunk_beta_002",
                "doc_id": "guideline_htn_2024",
                "title": "《高血压诊疗指南 2024》",
                "section_title": "第二章 药物治疗",
                "data_layer": "A2",
                "evidence_grade": "B",
                "evidence_quality": "moderate",
                "evidence_ids": ["ev_htn_1"],
                "retrieval_blocked_by_assets": True,
                "text": "血压 2 级伴高危患者控制目标 130/80 mmHg。",
            },
        ],
        "context": "拼接后的上下文",
    }
    route = respx.post(MEDRAS_URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_medras.retrieve(query_text="心力衰竭 利尿剂", top_k=3)

    # ---- 断言请求体构造正确（MedRAS 契约）---------------------------
    sent = route.calls.last.request
    import json as _json
    body = _json.loads(sent.content)
    assert body["query"] == "心力衰竭 利尿剂"
    assert body["top_k"] == 3
    assert body["max_chars_per_chunk"] == 300
    assert "query_list" not in body  # 不要串到 ultrarag 契约

    # ---- 断言响应解析 ------------------------------------------------
    assert result.hit_count == 2
    assert result.dropped == 0
    assert result.blocked_count == 1
    assert result.retrieval_blocked is True

    it0 = result.items[0]
    assert it0.evidence_id == "mr_chunk_alpha_001"
    assert it0.source_title == "《心力衰竭诊疗指南 2024》"
    assert it0.snippet == "心力衰竭患者应首选 ACEI/ARB 与利尿剂联用。"
    assert it0.grade == "A1"
    assert it0.retrieval_blocked is False
    assert it0.score == pytest.approx(0.91)
    # metadata 应含 evidence_ids / doc_id / section_title / rank / evidence_grade / evidence_quality
    md = it0.metadata
    assert md.get("evidence_ids") == ["ev_hf_1", "ev_hf_2"]
    assert md.get("doc_id") == "guideline_hf_2024"
    assert md.get("section_title") == "第三章 药物治疗"
    assert md.get("rank") == 1
    assert md.get("evidence_grade") == "A"
    assert md.get("evidence_quality") == "high"

    it1 = result.items[1]
    assert it1.evidence_id == "mr_chunk_beta_002"
    assert it1.retrieval_blocked is True
    assert it1.blocked_reason is not None
    assert it1.grade == "A2"


@pytest.mark.asyncio
@respx.mock
async def test_medras_drops_missing_chunk_id_and_empty_text(rag_client_medras, no_sleep):
    """MedRAS 条目缺 chunk_id / text 空 → 丢弃并计入 dropped。"""

    payload = {
        "results": [
            {"text": "no chunk_id", "title": "x"},
            {"chunk_id": "chunk_ok", "text": "valid", "title": "OK"},
            {"chunk_id": "chunk_empty", "text": "   ", "title": "empty"},
        ],
    }
    respx.post(MEDRAS_URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_medras.retrieve(query_text="q")
    assert result.hit_count == 1
    assert result.dropped == 2
    assert result.items[0].evidence_id == "mr_chunk_ok"


@pytest.mark.asyncio
@respx.mock
async def test_medras_auto_style_detects_chunk_id(monkeypatch, no_sleep):
    """response_style=auto 时，含 chunk_id 应优先走 medras 解析。"""

    monkeypatch.setenv("RAG_API_BASE", MEDRAS_BASE)
    monkeypatch.setenv("RAG_RETRIEVE_PATH", "/retrieve")
    monkeypatch.setenv("RAG_REQUEST_STYLE", "medras")
    monkeypatch.setenv("RAG_RESPONSE_STYLE", "auto")
    from backend.core.config import get_settings
    get_settings.cache_clear()

    client = RAGClient()
    payload = {
        "results": [
            {
                "chunk_id": "chunk_x",
                "text": "medras text",
                "title": "T",
                "data_layer": "A1",
                "retrieval_blocked_by_assets": False,
                "evidence_ids": [],
            },
        ],
    }
    respx.post(MEDRAS_URL).mock(return_value=httpx.Response(200, json=payload))
    result = await client.retrieve(query_text="q")
    assert result.hit_count == 1
    assert result.items[0].evidence_id.startswith("mr_")
    assert result.items[0].snippet == "medras text"


@pytest.mark.asyncio
@respx.mock
async def test_medras_5xx_retry_exhausted(rag_client_medras, no_sleep):
    """MedRAS 5xx 持续 3 次 → RAGRetryExhaustedError。"""

    respx.post(MEDRAS_URL).mock(side_effect=[httpx.Response(500)] * 3)
    with pytest.raises(RAGRetryExhaustedError):
        await rag_client_medras.retrieve(query_text="q")


@pytest.mark.asyncio
@respx.mock
async def test_medras_4xx_not_retried(rag_client_medras, no_sleep):
    """MedRAS 4xx 应立即 RAGBadRequestError。"""

    respx.post(MEDRAS_URL).mock(return_value=httpx.Response(422, json={"error": "bad"}))
    with pytest.raises(RAGBadRequestError):
        await rag_client_medras.retrieve(query_text="q")


# ---------------------------------------------------------------------------
# UltraRAG 官方风格（ret_psg 二维字符串数组）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@respx.mock
async def test_ultrarag_ret_psg_two_dim(rag_client_ultrarag, no_sleep):
    """UltraRAG 官方响应 `ret_psg: [[str, str]]`。"""

    payload = {
        "ret_psg": [
            [
                "心力衰竭患者应首选 ACEI/ARB 与利尿剂联用。",
                "血压 2 级伴高危患者控制目标 130/80 mmHg。",
                "窦性心律不齐多与呼吸周期相关。",
            ]
        ]
    }
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_ultrarag.retrieve(query_text="心力衰竭 利尿剂", top_k=3)

    # 断言请求体是 UltraRAG 契约
    sent = route.calls.last.request
    import json as _json
    body = _json.loads(sent.content)
    assert body["query_list"] == ["心力衰竭 利尿剂"], f"got {body}"
    assert body["top_k"] == 3
    assert body["query_instruction"] == ""

    # 断言响应解析
    assert result.hit_count == 3
    assert all(it.evidence_id.startswith("ur_") for it in result.items)
    assert all(it.retrieval_blocked is False for it in result.items)
    assert result.retrieval_blocked is False
    # 稳定 evidence_id：同样内容重复调用应生成相同 id
    first_id = result.items[0].evidence_id
    assert len(first_id) == 3 + 12  # "ur_" + 12 hex


@pytest.mark.asyncio
@respx.mock
async def test_ultrarag_ret_psg_flat_list(rag_client_ultrarag, no_sleep):
    """兼容一维列表：`ret_psg: [str, str, ...]`。"""

    payload = {"ret_psg": ["passage 1", "passage 2"]}
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_ultrarag.retrieve(query_text="q")
    assert result.hit_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_ultrarag_ret_psg_dict_elements(rag_client_ultrarag, no_sleep):
    """兼容 UltraRAG 定制版：ret_psg 元素是 dict 含 content/score。"""

    payload = {
        "ret_psg": [
            [
                {"content": "chunk-1 text", "score": 0.87, "doc_id": "d1"},
                {"content": "chunk-2 text", "score": 0.72, "doc_id": "d2"},
            ]
        ]
    }
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_ultrarag.retrieve(query_text="q")
    assert result.hit_count == 2
    assert result.items[0].snippet == "chunk-1 text"
    assert result.items[0].score == pytest.approx(0.87)
    assert result.items[0].metadata.get("doc_id") == "d1"


@pytest.mark.asyncio
@respx.mock
async def test_ultrarag_evidence_id_is_stable(rag_client_ultrarag, no_sleep):
    """两次相同 passage 应产生相同 evidence_id（sha1 稳定性）。"""

    payload = {"ret_psg": [["同一段文本"]]}
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    r1 = await rag_client_ultrarag.retrieve(query_text="q")
    r2 = await rag_client_ultrarag.retrieve(query_text="q")
    assert r1.items[0].evidence_id == r2.items[0].evidence_id


@pytest.mark.asyncio
@respx.mock
async def test_ultrarag_drops_empty_passages(rag_client_ultrarag, no_sleep):
    """空字符串 passage 应被丢弃并计入 dropped。"""

    payload = {"ret_psg": [["valid", "", "   ", "another"]]}
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_ultrarag.retrieve(query_text="q")
    assert result.hit_count == 2
    assert result.dropped == 2


# ---------------------------------------------------------------------------
# 自定义结构化风格（response_style=custom）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@respx.mock
async def test_custom_retrieve_ok(rag_client_custom, no_sleep):
    payload = {
        "results": [
            {
                "evidence_id": "ev_1",
                "source_title": "指南A",
                "snippet": "text",
                "grade": "A1",
                "retrieval_blocked": False,
                "score": 0.9,
            },
            {
                "evidence_id": "ev_2",
                "source_title": "指南B",
                "snippet": "text2",
                "retrieval_blocked": True,
                "blocked_reason": "table",
            },
        ]
    }
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_custom.retrieve(query_text="q", top_k=2)

    # custom request_style: body 应有 query/tags 字段
    import json as _json
    body = _json.loads(route.calls.last.request.content)
    assert body["query"] == "q"
    assert body["top_k"] == 2
    assert "tags" in body

    assert result.hit_count == 2
    assert result.blocked_count == 1
    assert result.retrieval_blocked is True
    assert result.items[0].evidence_id == "ev_1"
    assert result.items[1].retrieval_blocked is True


@pytest.mark.asyncio
@respx.mock
async def test_custom_drops_invalid_items(rag_client_custom, no_sleep):
    payload = {
        "results": [
            {"source_title": "no id", "snippet": "..."},
            {"evidence_id": "", "source_title": "empty id"},
            {"evidence_id": "ev_ok", "source_title": "ok", "snippet": "x"},
        ]
    }
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_custom.retrieve(query_text="q")
    assert result.hit_count == 1
    assert result.dropped == 2
    assert result.items[0].evidence_id == "ev_ok"


# ---------------------------------------------------------------------------
# 重试与错误处理（不依赖 response_style）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@respx.mock
async def test_retrieve_retries_on_5xx_then_succeeds(rag_client_ultrarag, no_sleep):
    good_body = {"ret_psg": [["ok passage"]]}
    respx.post(URL).mock(side_effect=[
        httpx.Response(500),
        httpx.Response(503),
        httpx.Response(200, json=good_body),
    ])
    result = await rag_client_ultrarag.retrieve(query_text="q")
    assert result.hit_count == 1
    assert result.attempts == 3


@pytest.mark.asyncio
@respx.mock
async def test_retrieve_5xx_exhausted(rag_client_ultrarag, no_sleep):
    respx.post(URL).mock(side_effect=[httpx.Response(500)] * 3)
    with pytest.raises(RAGRetryExhaustedError):
        await rag_client_ultrarag.retrieve(query_text="q")


@pytest.mark.asyncio
@respx.mock
async def test_retrieve_4xx_not_retried(rag_client_ultrarag, no_sleep):
    respx.post(URL).mock(return_value=httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(RAGBadRequestError):
        await rag_client_ultrarag.retrieve(query_text="q")


@pytest.mark.asyncio
@respx.mock
async def test_retrieve_many_concurrent(rag_client_ultrarag, no_sleep):
    body = {"ret_psg": [["p"]]}
    respx.post(URL).mock(return_value=httpx.Response(200, json=body))
    results = await rag_client_ultrarag.retrieve_many(
        [
            {"query_text": "q1", "top_k": 1},
            {"query_text": "q2", "top_k": 1},
        ],
        concurrency=2,
    )
    assert len(results) == 2
    assert all(r.hit_count == 1 for r in results)


@pytest.mark.asyncio
@respx.mock
async def test_auto_style_prefers_ret_psg(rag_client_ultrarag, no_sleep):
    """response_style=auto 时，同时含 ret_psg 与 results（不带 chunk_id）应优先 ret_psg。"""

    payload = {
        "ret_psg": [["ultrarag passage"]],
        "results": [{"evidence_id": "ev_x", "source_title": "t", "snippet": "y"}],
    }
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    result = await rag_client_ultrarag.retrieve(query_text="q")
    assert result.hit_count == 1
    assert result.items[0].evidence_id.startswith("ur_")
    assert result.items[0].snippet == "ultrarag passage"
