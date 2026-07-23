"""tests.test_diagnosis_api

覆盖 /api/diagnosis/* 6 个 endpoint + 批处理接口。

- 用 FastAPI TestClient / httpx.AsyncClient
- Mock LLM/RAG (scripts.run_from_data._install_mocks)
- 用 tmp_path 造一份最小 case 目录
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import List

import httpx
import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _tmp_env(tmp_path, monkeypatch):
    """每个测试独立 data_root/uploads/db，避免用例串扰。"""

    data_root = tmp_path / "cases"
    uploads = tmp_path / "uploads"
    dbfile = tmp_path / "med-mas.db"
    data_root.mkdir()
    uploads.mkdir()
    monkeypatch.setenv("APP_DATA_ROOT", str(data_root))
    monkeypatch.setenv("APP_UPLOADS_DIR", str(uploads))
    monkeypatch.setenv("APP_DB_PATH", str(dbfile))

    from backend.core.config import get_settings
    get_settings.cache_clear()
    from backend.core.storage import reset_db_path_cache
    reset_db_path_cache()
    yield {"data_root": data_root, "uploads": uploads, "db": dbfile}
    reset_db_path_cache()


@pytest.fixture
def sample_case_dir(_tmp_env):
    """在 data_root 下造一个最小合法病例目录：
    - 文书资料/xxx.xml (CDA)
    - 检查报告/yyy.xml
    """

    root = _tmp_env["data_root"] / "TESTCASE"
    (root / "文书资料").mkdir(parents=True)
    (root / "检查报告").mkdir(parents=True)
    # 最小 CDA XML
    xml_bytes = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ClinicalDocument xmlns="urn:hl7-org:v3">'
        '<component><structuredBody><component><section>'
        '<title>入院主诉</title>'
        '<text>患者以胸闷 3 天入院</text>'
        '</section></component></structuredBody></component>'
        '</ClinicalDocument>'
    ).encode("utf-8")
    (root / "文书资料" / "110000_入院记录_0001.xml").write_bytes(xml_bytes)
    (root / "检查报告" / "110000_X光检查_9001.xml").write_bytes(xml_bytes)
    return root


@pytest.fixture
async def client():
    """FastAPI ASGITransport client。"""

    from backend.main import create_app
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def mock_llm_rag(monkeypatch):
    """装 mock LLM/RAG，避免真调 122B。"""

    from scripts.run_from_data import _install_mocks
    _install_mocks()
    yield


# ---------------------------------------------------------------------------
# GET /api/diagnosis/cases
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_cases_empty(client):
    r = await client.get("/api/diagnosis/cases")
    assert r.status_code == 200
    data = r.json()
    assert "base" in data
    assert data["cases"] == []


@pytest.mark.asyncio
async def test_list_cases_includes_server_and_upload(client, sample_case_dir, _tmp_env):
    # 造一个 upload 目录直接放进去
    upload = _tmp_env["uploads"] / "upload_deadbeef1234"
    (upload / "文书资料").mkdir(parents=True)
    (upload / "文书资料" / "note.xml").write_bytes(b'<x/>')

    r = await client.get("/api/diagnosis/cases")
    assert r.status_code == 200
    ids = {c["case_id"] for c in r.json()["cases"]}
    assert "TESTCASE" in ids
    assert "upload_deadbeef1234" in ids

    # 检查 source_type 区分
    by_id = {c["case_id"]: c for c in r.json()["cases"]}
    assert by_id["TESTCASE"]["source_type"] == "server"
    assert by_id["upload_deadbeef1234"]["source_type"] == "upload"


# ---------------------------------------------------------------------------
# GET /api/diagnosis/sample-case
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_sample_case_404_when_missing(client):
    r = await client.get("/api/diagnosis/sample-case", params={"case_id": "NOPE"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_sample_case_returns_sources_and_summaries(client, sample_case_dir):
    r = await client.get(
        "/api/diagnosis/sample-case", params={"case_id": "TESTCASE"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["case_id"] == "TESTCASE"
    assert data["title"]
    # 2 份 XML → 2 个 source
    assert len(data["sources"]) == 2
    assert len(data["summaries"]) == 2
    src_types = {s["type"] for s in data["sources"]}
    assert "medical_record" in src_types
    assert "exam_report" in src_types
    # summaries 应含 CDA 抽出的文本
    all_text = " ".join(s.get("summary", "") for s in data["summaries"])
    assert "胸闷" in all_text


# ---------------------------------------------------------------------------
# POST /api/diagnosis/parse-sources
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_parse_sources_creates_upload_case(client):
    xml_bytes = (
        '<?xml version="1.0"?>'
        '<ClinicalDocument xmlns="urn:hl7-org:v3">'
        '<component><structuredBody><component><section>'
        '<title>入院记录</title><text>患者胸痛 1 天</text>'
        '</section></component></structuredBody></component>'
        '</ClinicalDocument>'
    ).encode()

    files = [
        ("files", ("record.xml", xml_bytes, "application/xml")),
    ]
    data = {"rel_paths": json.dumps(["文书资料/record.xml"])}
    r = await client.post("/api/diagnosis/parse-sources", files=files, data=data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["case_id"].startswith("upload_")
    assert len(body["sources"]) == 1
    assert body["sources"][0]["type"] == "medical_record"
    assert "胸痛" in body["summaries"][0]["summary"]


@pytest.mark.asyncio
async def test_parse_sources_rejects_empty(client):
    r = await client.post("/api/diagnosis/parse-sources", data={"rel_paths": "[]"})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_parse_sources_strips_nested_prefix(client, _tmp_env):
    """真实前端场景：<input webkitdirectory> 上传 FA001/110000_.../{文书资料/xxx.xml}，
    后端应剥掉 FA001/110000_... 公共前缀，parse_case_dir 直接扫到分类子目录。"""

    xml_bytes = (
        '<?xml version="1.0"?>'
        '<ClinicalDocument xmlns="urn:hl7-org:v3">'
        '<component><structuredBody><component><section>'
        '<title>入院记录</title><text>患者主诉胸闷 3 天</text>'
        '</section></component></structuredBody></component>'
        '</ClinicalDocument>'
    ).encode()
    # 模拟拖入 FA001/ 文件夹（webkitRelativePath 带 FA001/110000_.../ 前缀）
    files = [
        ("files", ("入院记录.xml", xml_bytes, "application/xml")),
        ("files", ("X光检查.xml", xml_bytes, "application/xml")),
    ]
    data = {"rel_paths": json.dumps([
        "FA001/110000_01_01_0001/文书资料/入院记录.xml",
        "FA001/110000_01_01_0001/检查报告/X光检查.xml",
    ])}
    r = await client.post("/api/diagnosis/parse-sources", files=files, data=data)
    assert r.status_code == 200, r.text
    body = r.json()
    case_id = body["case_id"]
    assert body.get("warning") is None, f"unexpected warning: {body.get('warning')}"
    # 应该识别出 2 个 source（文书 + 检查），不是 0
    assert len(body["sources"]) == 2, f"expected 2 sources, got {len(body['sources'])}"
    types = {s["type"] for s in body["sources"]}
    assert types == {"medical_record", "exam_report"}, types

    # 磁盘上应是剥掉 FA001/110000_.../ 前缀后的干净结构
    from pathlib import Path
    case_dir = _tmp_env["uploads"] / case_id
    assert (case_dir / "文书资料" / "入院记录.xml").exists(), \
        f"file not at expected clean path; got tree: {list(case_dir.rglob('*'))}"
    assert (case_dir / "检查报告" / "X光检查.xml").exists()
    # 顶层应**不**再有 FA001/ 目录
    assert not (case_dir / "FA001").exists()


@pytest.mark.asyncio
async def test_parse_case_dir_auto_descends(_tmp_env):
    """服务器手动放的 case 目录嵌套多层时，parse_case_dir 应自动下钻找到 4 类目录。"""

    from backend.api.diagnosis_service import parse_case_dir

    # 造 <root>/level1/level2/文书资料/note.xml 三层嵌套
    root = _tmp_env["data_root"] / "NESTED"
    deep = root / "level1" / "level2" / "文书资料"
    deep.mkdir(parents=True)
    (deep / "note.xml").write_bytes(
        b'<?xml version="1.0"?>'
        b'<ClinicalDocument xmlns="urn:hl7-org:v3">'
        b'<component><structuredBody><component><section>'
        b'<title>Ttl</title><text>abc</text>'
        b'</section></component></structuredBody></component>'
        b'</ClinicalDocument>'
    )

    parsed = parse_case_dir(root)
    assert len(parsed["sources"]) == 1
    assert parsed["sources"][0]["type"] == "medical_record"
    assert parsed["sources"][0]["rel"] == "文书资料/note.xml"


@pytest.mark.asyncio
async def test_parse_sources_returns_warning_when_no_category(client):
    """上传只含无法识别的文件（既无 4 类子目录，兜底扫也识别不到）时，
    backend 应返回 warning，前端可提示。

    2026-07-17 起 parse_case_dir 有兜底：无 4 类子目录时会扫本层
    .xml/.pdf/.txt/.md/.json/.xml1 等文书类文件当作 "文书资料"。所以
    这里用完全无法识别的 .unknown 后缀触发 warning。
    """

    files = [
        ("files", ("readme.unknown", b"hello", "application/octet-stream")),
        ("files", ("random.bin", b"\x00\x01\x02", "application/octet-stream")),
    ]
    data = {"rel_paths": json.dumps([
        "misc/readme.unknown",
        "misc/random.bin",
    ])}
    r = await client.post("/api/diagnosis/parse-sources", files=files, data=data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sources"] == []
    assert body["summaries"] == []
    assert body.get("warning"), "expected warning field to be non-empty"
    assert "分类子目录" in body["warning"]


# ---------------------------------------------------------------------------
# GET /api/diagnosis/source-view
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_source_view_xml_text(client, sample_case_dir):
    r = await client.get(
        "/api/diagnosis/source-view",
        params={"case_id": "TESTCASE", "rel": "文书资料/110000_入院记录_0001.xml"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "text"
    assert "胸闷" in body["full_text"]


@pytest.mark.asyncio
async def test_source_view_path_escape_blocked(client, sample_case_dir):
    r = await client.get(
        "/api/diagnosis/source-view",
        params={"case_id": "TESTCASE", "rel": "../../../etc/passwd"},
    )
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# POST /api/diagnosis/generate-plan  (with mock LLM/RAG)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_plan_requires_case_id(client):
    r = await client.post("/api/diagnosis/generate-plan", data={})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_generate_plan_end_to_end_mock(
    client, sample_case_dir, mock_llm_rag,
):
    r = await client.post(
        "/api/diagnosis/generate-plan",
        data={"case_id": "TESTCASE", "chief_complaint": "胸闷 3 天"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["case_id"] == "TESTCASE"
    assert body["status"] in ("done", "needs_human")
    assert body["plan_markdown"]
    # 9 段小标题都在
    for header in (
        "病例综合摘要", "主要问题列表", "风险分层与危急提示",
        "建议诊断方向", "建议检查与补充资料", "初步治疗与处置建议",
        "转诊/分级救治建议", "待确认项", "不确定性声明",
    ):
        assert header in body["plan_markdown"]
    # sections_md 也是 9 段
    assert len(body["sections_md"]) == 9
    # duration_ms 有值
    assert body["duration_ms"] >= 0
    # SQLite 已落库
    from backend.core.storage import get_report
    rec = await get_report("TESTCASE")
    assert rec is not None
    assert rec.status == body["status"]


# ---------------------------------------------------------------------------
# GET /api/diagnosis/report/{case_id}
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_report_404_when_never_generated(client):
    r = await client.get("/api/diagnosis/report/NEVER")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_get_report_returns_previous_generation(
    client, sample_case_dir, mock_llm_rag,
):
    # 先跑一次
    r = await client.post(
        "/api/diagnosis/generate-plan", data={"case_id": "TESTCASE"},
    )
    assert r.status_code == 200
    # 再读
    r2 = await client.get("/api/diagnosis/report/TESTCASE")
    assert r2.status_code == 200
    body = r2.json()
    assert body["case_id"] == "TESTCASE"
    assert body["report_md"]


# ---------------------------------------------------------------------------
# PUT /api/diagnosis/report/{case_id} —— 医生修改后保存
# 回归 2026-07-18 bug：PUT 时必须保留 per_source_narrative / diagnoses /
# uncertainties / citation_notes 4 个字段，否则 PDF 里"分源摘要"会变空。
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_put_report_preserves_per_source_narrative_and_structured_fields(client):
    """核心回归：PUT 只发 {report_md}，后端必须从 existing 拷这 4 个 JSON 字段。"""

    import json as _json
    from backend.core.storage import (
        CaseRecord, ReportRecord, upsert_case, upsert_report, get_report,
    )

    case_id = "PUT_PRESERVE_1"
    per_source_orig = {
        "history": "68 岁男性胸痛 3 小时",
        "lab": "肌钙蛋白升高",
        "exam": "ST 段压低",
        "imaging": "胸片未见异常",
    }
    diagnoses_orig = [
        {"id": "d1", "name": "急性冠脉综合征", "priority": "P1"},
    ]
    uncertainties_orig = ["肌钙蛋白结果待回报"]
    citation_notes_orig = {"mr_hf_001": "指南推荐首选 ACEI"}

    await upsert_case(CaseRecord(
        case_id=case_id, title="test", source_type="test",
        chief_complaint="chest pain", data_dir="/tmp/fake",
    ))
    await upsert_report(ReportRecord(
        case_id=case_id,
        status="done",
        report_md="原始 report_md",
        sections_md_json=_json.dumps({"建议诊断方向": "冠脉综合征"}),
        per_source_narrative_json=_json.dumps(per_source_orig, ensure_ascii=False),
        diagnoses_json=_json.dumps(diagnoses_orig, ensure_ascii=False),
        uncertainties_json=_json.dumps(uncertainties_orig, ensure_ascii=False),
        citation_notes_json=_json.dumps(citation_notes_orig, ensure_ascii=False),
        fallback_level="json",
    ))

    # PUT 只发 report_md（模拟前端 saveEditedReport）
    r = await client.put(
        f"/api/diagnosis/report/{case_id}",
        json={"report_md": "### 【诊断】\n新诊断\n\n### 【治疗方案】\n新治疗\n"},
    )
    assert r.status_code == 200, r.text

    # 校验：4 个字段全部保留原值
    reloaded = await get_report(case_id)
    assert reloaded is not None
    assert reloaded.report_md.startswith("### 【诊断】")  # 新值生效
    reloaded_dict = reloaded.to_dict()
    assert reloaded_dict["per_source_narrative"] == per_source_orig
    assert reloaded_dict["diagnoses"] == diagnoses_orig
    assert reloaded_dict["uncertainties"] == uncertainties_orig
    assert reloaded_dict["citation_notes"] == citation_notes_orig


# ---------------------------------------------------------------------------
# POST /api/diagnosis/reparse/{case_id}  (A3)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_reparse_clears_and_rebuilds_parsed_cache(client, sample_case_dir):
    """先 sample-case 触发一次缓存，再 reparse，parsed_json 应被重写。"""

    # 第一次 sample-case：miss → 写缓存
    r1 = await client.get(
        "/api/diagnosis/sample-case", params={"case_id": "TESTCASE"},
    )
    assert r1.status_code == 200

    from backend.core.storage import get_case
    rec1 = await get_case("TESTCASE")
    assert rec1 is not None
    assert rec1.parsed_json != ""
    mtime_before = rec1.parsed_mtime
    json_before = rec1.parsed_json

    # 第二次 sample-case：应命中缓存（mtime 未变），parsed_json 保持不变
    r2 = await client.get(
        "/api/diagnosis/sample-case", params={"case_id": "TESTCASE"},
    )
    assert r2.status_code == 200
    rec2 = await get_case("TESTCASE")
    assert rec2.parsed_json == json_before
    assert rec2.parsed_mtime == mtime_before

    # reparse：清缓存 + 重跑
    r3 = await client.post("/api/diagnosis/reparse/TESTCASE")
    assert r3.status_code == 200, r3.text
    body = r3.json()
    assert body["case_id"] == "TESTCASE"
    assert len(body["sources"]) == 2  # 仍然 2 份 XML
    rec3 = await get_case("TESTCASE")
    assert rec3.parsed_json != ""  # 重新写回


# ---------------------------------------------------------------------------
# POST /api/diagnosis/generate-plan/stream  (SSE)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_plan_stream_emits_progress_events(
    client, sample_case_dir, mock_llm_rag,
):
    """SSE endpoint 应至少推 workflow.begin / report.final / workflow.done。"""

    async with client.stream(
        "POST",
        "/api/diagnosis/generate-plan/stream",
        data={"case_id": "TESTCASE", "chief_complaint": "胸闷 3 天"},
        headers={"Accept": "text/event-stream"},
        timeout=60.0,
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")

        events: List[str] = []
        report_final_payload = None
        async for chunk in resp.aiter_text():
            # 简易解析：只关心 event: 行
            for line in chunk.splitlines():
                if line.startswith("event:"):
                    events.append(line.split(":", 1)[1].strip())
                elif line.startswith("data:") and events and events[-1] == "report.final":
                    # 抓一份 report.final payload 校验
                    if report_final_payload is None:
                        try:
                            report_final_payload = json.loads(line[5:].strip())
                        except Exception:
                            pass
            if "workflow.done" in events or "workflow.error" in events:
                break

    assert "workflow.begin" in events
    assert "report.final" in events
    assert "workflow.done" in events
    # 至少有一个 vision.* 或 scribe.* 或 critique.* 子事件
    assert any(
        e.startswith(("vision.", "scribe.", "critique.", "orchestrator.", "specialist."))
        for e in events
    ), f"no sub events observed: {events}"

    # report.final 的 payload 应含 9 段
    assert report_final_payload is not None
    inner = report_final_payload.get("payload") or {}
    assert inner.get("case_id") == "TESTCASE"
    assert inner.get("plan_markdown")


# ---------------------------------------------------------------------------
# POST /api/diagnosis/batch
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_batch_runs_multiple_cases(
    client, _tmp_env, mock_llm_rag,
):
    # 造 3 个 case
    xml = (
        '<?xml version="1.0"?>'
        '<ClinicalDocument xmlns="urn:hl7-org:v3">'
        '<component><structuredBody><component><section>'
        '<title>入院</title><text>患者胸闷</text>'
        '</section></component></structuredBody></component>'
        '</ClinicalDocument>'
    ).encode()
    for cid in ("BATCH1", "BATCH2", "BATCH3"):
        d = _tmp_env["data_root"] / cid / "文书资料"
        d.mkdir(parents=True)
        (d / "note.xml").write_bytes(xml)

    r = await client.post(
        "/api/diagnosis/batch",
        json={"case_ids": ["BATCH1", "BATCH2", "BATCH3"], "concurrency": 2},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3
    assert body["concurrency"] == 2
    assert len(body["items"]) == 3
    for it in body["items"]:
        assert it["case_id"] in {"BATCH1", "BATCH2", "BATCH3"}
        assert it["status"] in ("done", "needs_human", "failed")


# ---------------------------------------------------------------------------
# static mount 存在
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_static_derived_mounted(client, _tmp_env):
    # 造一个文件到 data/derived 里
    p = Path("data/derived/_test_marker.txt")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("hello", encoding="utf-8")
    try:
        r = await client.get("/static/derived/_test_marker.txt")
        assert r.status_code == 200
        assert r.text == "hello"
    finally:
        p.unlink(missing_ok=True)
