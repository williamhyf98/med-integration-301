"""tests.test_prompt_registry

覆盖 :mod:`backend.prompts.registry`（F1）与 ``/api/prompts/*`` endpoints（F3）。
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _isolate_prompts(tmp_path, monkeypatch):
    """每个测试独立 data_root，避免 prompts_overrides.json 串扰。"""

    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("APP_DATA_ROOT", str(data_root))
    monkeypatch.setenv("APP_UPLOADS_DIR", str(tmp_path / "uploads"))
    (tmp_path / "uploads").mkdir()
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "med-mas.db"))

    from backend.core.config import get_settings
    get_settings.cache_clear()
    from backend.prompts.registry import clear_all_overrides
    clear_all_overrides()
    from backend.core.storage import reset_db_path_cache
    reset_db_path_cache()

    yield data_root

    clear_all_overrides()
    reset_db_path_cache()


@pytest.fixture
async def client():
    from backend.main import create_app
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Registry 单元
# ---------------------------------------------------------------------------
def test_registered_prompts_contains_all_expected():
    """4 个 agent 的 7 个 prompt 全部登记（scribe/critique/specialist 各 2 + vision 1）。"""

    # 触发各 prompt 模块 import 从而 register_default 被调用
    from backend.prompts import (  # noqa: F401
        specialist_prompt, scribe_prompt, critique_prompt, vision_prompt,
    )
    from backend.prompts.registry import REGISTERED_PROMPTS

    expected = {
        "SYSTEM_PROMPT_SPECIALIST", "USER_TEMPLATE_SPECIALIST",
        "SYSTEM_PROMPT_SCRIBE", "USER_TEMPLATE_SCRIBE",
        "SYSTEM_PROMPT_CRITIQUE", "USER_TEMPLATE_CRITIQUE",
        "SYSTEM_PROMPT_VISION_SPECIALIST",
    }
    assert expected.issubset(REGISTERED_PROMPTS.keys())
    # 每个都有默认值
    for name in expected:
        assert REGISTERED_PROMPTS[name].get("default")


def test_set_prompt_persists_and_get_returns_override(_isolate_prompts):
    from backend.prompts import specialist_prompt  # noqa: F401 触发注册
    from backend.prompts.registry import (
        get_prompt, set_prompt, REGISTERED_PROMPTS,
    )

    name = "SYSTEM_PROMPT_SPECIALIST"
    default_val = REGISTERED_PROMPTS[name]["default"]
    assert get_prompt(name) == default_val

    set_prompt(name, "你现在是一名【测试用】专家。")
    assert get_prompt(name) == "你现在是一名【测试用】专家。"

    # 文件已落盘
    override_path = _isolate_prompts / "prompts_overrides.json"
    assert override_path.exists()
    payload = json.loads(override_path.read_text(encoding="utf-8"))
    assert name in payload
    assert payload[name]["template"] == "你现在是一名【测试用】专家。"


def test_reset_prompt_restores_default(_isolate_prompts):
    from backend.prompts import scribe_prompt  # noqa: F401
    from backend.prompts.registry import (
        get_prompt, reset_prompt, set_prompt, REGISTERED_PROMPTS,
    )

    name = "SYSTEM_PROMPT_SCRIBE"
    default_val = REGISTERED_PROMPTS[name]["default"]
    set_prompt(name, "TEMP")
    assert get_prompt(name) == "TEMP"

    assert reset_prompt(name) is True
    assert get_prompt(name) == default_val
    # 再次 reset 应返回 False
    assert reset_prompt(name) is False


def test_hot_reload_reads_file_mtime(_isolate_prompts):
    """外部改文件（例如运维手工编辑）后，下次 get_prompt 应看到新值。"""

    from backend.prompts import critique_prompt  # noqa: F401
    from backend.prompts.registry import get_prompt, set_prompt

    name = "SYSTEM_PROMPT_CRITIQUE"
    set_prompt(name, "v1")
    assert get_prompt(name) == "v1"

    # 手工改文件（模拟运维编辑），并把 mtime 拨到未来
    path = _isolate_prompts / "prompts_overrides.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[name]["template"] = "v2_manually_edited"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    import os
    future = path.stat().st_mtime + 10
    os.utime(path, (future, future))

    assert get_prompt(name) == "v2_manually_edited"


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_prompts_lists_all_registered(client):
    r = await client.get("/api/prompts")
    assert r.status_code == 200
    data = r.json()
    # 2026-07-17 起：8 个原 prompt（scribe 2 + critique 2 + vision 1 + rag 1
    # + specialist 2 已 hidden）+ 6 个新 SPLIT prompt（history/lab/exam 各 2）
    # = 至少 12 个 non-hidden
    assert data["count"] >= 12
    names = {it["name"] for it in data["items"]}
    # 新 SPLIT prompt 必须可见
    assert "SYSTEM_PROMPT_HISTORY_SPECIALIST" in names
    assert "SYSTEM_PROMPT_LAB_SPECIALIST" in names
    assert "SYSTEM_PROMPT_EXAM_SPECIALIST" in names
    assert "SYSTEM_PROMPT_VISION_SPECIALIST" in names
    # 旧 MONO prompt 已 hidden，list_prompts 不返回
    assert "SYSTEM_PROMPT_SPECIALIST" not in names
    assert "USER_TEMPLATE_SPECIALIST" not in names
    # 未被覆盖时 is_override=false
    for it in data["items"]:
        assert isinstance(it["default"], str) and len(it["default"]) > 0
        assert it["current"] == it["default"]
        assert it["is_override"] is False


@pytest.mark.asyncio
async def test_put_prompt_updates_and_get_reflects(client, _isolate_prompts):
    r1 = await client.put(
        "/api/prompts/SYSTEM_PROMPT_SCRIBE",
        json={"template": "自定义 scribe prompt"},
    )
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert body["name"] == "SYSTEM_PROMPT_SCRIBE"
    assert body["is_override"] is True
    assert body["chars"] == len("自定义 scribe prompt")

    # 再 GET 应看到 override
    r2 = await client.get("/api/prompts/SYSTEM_PROMPT_SCRIBE")
    assert r2.status_code == 200
    d = r2.json()
    assert d["is_override"] is True
    assert d["current"] == "自定义 scribe prompt"

    # 文件已生成
    assert (_isolate_prompts / "prompts_overrides.json").exists()


@pytest.mark.asyncio
async def test_delete_prompt_restores_default(client):
    # 先 PUT
    r1 = await client.put(
        "/api/prompts/USER_TEMPLATE_CRITIQUE",
        json={"template": "temp override"},
    )
    assert r1.status_code == 200
    # DELETE 恢复
    r2 = await client.delete("/api/prompts/USER_TEMPLATE_CRITIQUE")
    assert r2.status_code == 200
    assert r2.json()["reset"] is True

    # 再 GET 应回到默认
    r3 = await client.get("/api/prompts/USER_TEMPLATE_CRITIQUE")
    assert r3.status_code == 200
    d = r3.json()
    assert d["is_override"] is False
    assert d["current"] == d["default"]


@pytest.mark.asyncio
async def test_put_nonexistent_prompt_returns_404(client):
    r = await client.put(
        "/api/prompts/NON_EXISTENT_PROMPT_XYZ",
        json={"template": "..."},
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_put_empty_template_rejected(client):
    r = await client.put(
        "/api/prompts/SYSTEM_PROMPT_SPECIALIST",
        json={"template": ""},
    )
    assert r.status_code == 422  # Pydantic min_length=1


# ---------------------------------------------------------------------------
# G · generate_plan resp 新增 features / critique_feedback 字段
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_case_dir(_isolate_prompts):
    root = _isolate_prompts / "TESTCASE"
    (root / "文书资料").mkdir(parents=True)
    (root / "检查报告").mkdir(parents=True)
    xml_bytes = (
        '<?xml version="1.0"?>'
        '<ClinicalDocument xmlns="urn:hl7-org:v3">'
        '<component><structuredBody><component><section>'
        '<title>入院主诉</title><text>患者胸闷 3 天</text>'
        '</section></component></structuredBody></component></ClinicalDocument>'
    ).encode("utf-8")
    (root / "文书资料" / "note.xml").write_bytes(xml_bytes)
    (root / "检查报告" / "xr.xml").write_bytes(xml_bytes)
    return root


@pytest.mark.asyncio
async def test_generate_plan_returns_features_and_critique_feedback(
    client, sample_case_dir,
):
    from scripts.run_from_data import _install_mocks
    _install_mocks()

    r = await client.post(
        "/api/diagnosis/generate-plan",
        data={"case_id": "TESTCASE"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # 新增字段存在（长度可为 0，但字段必须有）
    assert "features" in body
    assert "critique_feedback" in body
    assert isinstance(body["features"], list)
    assert isinstance(body["critique_feedback"], list)
    # mock LLM 走的场景通常至少产生一次 critique
    # 但不做严格 count 断言（mock 行为可能变）
