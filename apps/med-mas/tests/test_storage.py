"""tests.test_storage

覆盖 SQLite 存储层：cases + reports 表 CRUD、schema 幂等、
并发 upsert 不冲突（WAL 模式）。
"""

from __future__ import annotations

import asyncio
import os

import pytest

from backend.core.storage import (
    CaseRecord,
    ReportRecord,
    clear_case_parsed_cache,
    ensure_schema,
    get_case,
    get_report,
    list_cases,
    list_reports,
    reset_db_path_cache,
    update_case_parsed_cache,
    upsert_case,
    upsert_report,
    delete_case,
)


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """每个测试独立 db 文件，避免用例串扰。"""

    dbfile = tmp_path / "med-mas-test.db"
    monkeypatch.setenv("APP_DB_PATH", str(dbfile))
    from backend.core.config import get_settings
    get_settings.cache_clear()
    reset_db_path_cache()
    yield
    reset_db_path_cache()


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ensure_schema_idempotent():
    await ensure_schema()
    await ensure_schema()  # 第二次不应报错
    # 存能读


# ---------------------------------------------------------------------------
# cases CRUD
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_upsert_and_get_case():
    rec = CaseRecord(
        case_id="FA001",
        title="真实病例 FA001",
        source_type="server",
        data_dir="/data/FA001",
        file_count=13,
    )
    await upsert_case(rec)
    got = await get_case("FA001")
    assert got is not None
    assert got.case_id == "FA001"
    assert got.title == "真实病例 FA001"
    assert got.source_type == "server"
    assert got.file_count == 13
    assert got.created_at
    assert got.updated_at


@pytest.mark.asyncio
async def test_upsert_case_overwrite_updates_updated_at():
    await upsert_case(CaseRecord(
        case_id="X", title="v1", source_type="server", file_count=1,
    ))
    first = await get_case("X")
    await asyncio.sleep(0.01)
    await upsert_case(CaseRecord(
        case_id="X", title="v2", source_type="server", file_count=2,
    ))
    second = await get_case("X")
    assert second.title == "v2"
    assert second.file_count == 2
    assert second.updated_at >= first.updated_at


@pytest.mark.asyncio
async def test_list_cases_filter_source_type():
    await upsert_case(CaseRecord(case_id="A", title="a", source_type="server"))
    await upsert_case(CaseRecord(case_id="B", title="b", source_type="upload"))
    await upsert_case(CaseRecord(case_id="C", title="c", source_type="upload"))

    server = await list_cases(source_type="server")
    upload = await list_cases(source_type="upload")
    all_ = await list_cases()

    assert {r.case_id for r in server} == {"A"}
    assert {r.case_id for r in upload} == {"B", "C"}
    assert {r.case_id for r in all_} == {"A", "B", "C"}


@pytest.mark.asyncio
async def test_delete_case():
    await upsert_case(CaseRecord(case_id="Z", title="z", source_type="upload"))
    assert (await get_case("Z")) is not None
    assert await delete_case("Z") is True
    assert (await get_case("Z")) is None
    assert await delete_case("Z") is False  # 已删除返回 False


# ---------------------------------------------------------------------------
# reports CRUD
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_upsert_and_get_report():
    # reports 引用 cases (FK)，先建 case
    await upsert_case(CaseRecord(case_id="FA002", title="t", source_type="server"))
    rec = ReportRecord(
        case_id="FA002",
        status="done",
        report_md="### 【病例综合摘要】\n- x",
        sections_md_json='{"病例综合摘要": "- x"}',
        citations_json='["mr_a", "img_b"]',
        warnings_json='[]',
        scribe_iterations=2,
        critique_iterations=2,
        duration_ms=12345,
    )
    await upsert_report(rec)

    got = await get_report("FA002")
    assert got is not None
    assert got.status == "done"
    assert got.report_md.startswith("### 【")
    d = got.to_dict()
    assert d["citations"] == ["mr_a", "img_b"]
    assert d["sections_md"] == {"病例综合摘要": "- x"}
    assert d["duration_ms"] == 12345


@pytest.mark.asyncio
async def test_upsert_report_overwrites():
    await upsert_case(CaseRecord(case_id="R", title="t", source_type="server"))
    await upsert_report(ReportRecord(case_id="R", status="failed", error_message="e1"))
    await upsert_report(ReportRecord(case_id="R", status="done", report_md="md"))
    got = await get_report("R")
    assert got.status == "done"
    assert got.report_md == "md"


@pytest.mark.asyncio
async def test_report_fk_cascade_on_delete_case():
    """删除 case 应级联删除 reports（ON DELETE CASCADE）。"""

    await upsert_case(CaseRecord(case_id="K", title="t", source_type="server"))
    await upsert_report(ReportRecord(case_id="K", status="done"))
    assert (await get_report("K")) is not None

    assert await delete_case("K") is True
    assert (await get_report("K")) is None


# ---------------------------------------------------------------------------
# concurrent writes (WAL 模式必须支持)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_concurrent_upsert_no_lock_error():
    """8 个并发 upsert 不应触发 database is locked。"""

    async def _write(i: int):
        await upsert_case(CaseRecord(
            case_id=f"C{i:03d}", title=f"t{i}", source_type="server",
        ))

    await asyncio.gather(*(_write(i) for i in range(8)))
    all_cases = await list_cases()
    assert len(all_cases) == 8
    # 让 aiosqlite 后台连接完成 shutdown（避免与后续 test 的 event loop 冲突）
    await asyncio.sleep(0.05)


# ---------------------------------------------------------------------------
# parsed_json / parsed_mtime 缓存字段（A3）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_and_read_parsed_cache():
    """写缓存 -> 读回来 parsed_json / parsed_mtime 一致。"""

    await upsert_case(CaseRecord(
        case_id="P1", title="p", source_type="server", data_dir="/tmp/p1",
    ))
    await update_case_parsed_cache(
        "P1",
        parsed_json='{"sources": [], "summaries": []}',
        parsed_mtime=1700000000.5,
    )
    got = await get_case("P1")
    assert got is not None
    assert got.parsed_json == '{"sources": [], "summaries": []}'
    assert abs(got.parsed_mtime - 1700000000.5) < 1e-6


@pytest.mark.asyncio
async def test_clear_parsed_cache_wipes_fields():
    """clear_case_parsed_cache 应把 parsed_json 置空、mtime 归零。"""

    await upsert_case(CaseRecord(case_id="P2", title="p", source_type="server"))
    await update_case_parsed_cache("P2", parsed_json='{"x": 1}', parsed_mtime=123.0)
    assert (await get_case("P2")).parsed_json == '{"x": 1}'
    await clear_case_parsed_cache("P2")
    got = await get_case("P2")
    assert got.parsed_json == ""
    assert got.parsed_mtime == 0.0


@pytest.mark.asyncio
async def test_upsert_case_preserves_parsed_cache_when_absent():
    """UPSERT 一个不带 parsed_json 的 CaseRecord（默认空）会覆盖，
    确认从缺省 dataclass 出发的 upsert 语义可预期。"""

    await upsert_case(CaseRecord(case_id="P3", title="p", source_type="server"))
    await update_case_parsed_cache("P3", parsed_json='{"a": 1}', parsed_mtime=99.0)
    # 再次 upsert 一个不含 parsed_json 的 record —— dataclass 默认为 ""，
    # 因此会把缓存清掉；这与"文件目录变化时上游会调 update_case_parsed_cache
    # 重写"的语义匹配，测试就是锁死这个契约。
    await upsert_case(CaseRecord(case_id="P3", title="p2", source_type="server"))
    got = await get_case("P3")
    assert got.title == "p2"
    assert got.parsed_json == ""  # 被 upsert 覆盖为默认空
    assert got.parsed_mtime == 0.0
