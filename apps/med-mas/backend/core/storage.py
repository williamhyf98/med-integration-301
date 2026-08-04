"""
backend.core.storage
--------------------

SQLite 存储层。快速实现方案：**单文件 SQLite**（``data/med-mas.db``）+
文件系统（上传的原始病例文件放在 ``data/uploads/<case_id>/``）。

两张表
~~~~~~
1. **cases** —— 病例元数据（含服务器已有目录 + 前端上传两类来源）
2. **reports** —— 每例的最新诊疗报告（含 report_md / citations / warnings /
   完整 workflow snapshot json）

设计取舍
~~~~~~~~
- **不引入 SQLAlchemy**：比赛期避免依赖膨胀，直接用 ``aiosqlite`` +
  手写 SQL，语义清晰无 ORM 折射。
- **无迁移工具**：schema 变更手动编写 ``ALTER TABLE``；``ensure_schema()``
  在启动时做 idempotent ``CREATE TABLE IF NOT EXISTS``。
- **同源多写**：``run_batch.py`` 与 API 都可同时写 SQLite；SQLite 内置
  WAL 模式已能支撑 8-16 并发（远超我们的 8）。

铁律
~~~~
- 业务代码禁止直接 ``import sqlite3``；必须通过本模块的 DAO 函数访问。
- 表结构变更须在 :func:`ensure_schema` 里 idempotent 迁移。
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

import aiosqlite

from backend.core.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# DAO models（轻量 dataclass，避免 pydantic 依赖污染 storage 层）
# ---------------------------------------------------------------------------
@dataclass
class CaseRecord:
    """cases 表一行。"""

    case_id: str
    title: str
    source_type: str  # "server" | "upload"
    chief_complaint: str = ""
    data_dir: str = ""
    file_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    # 摘要缓存：parse_case_dir 结果 JSON + 生成时 case_dir 内文件最大 mtime。
    # 后续 sample-case 若 mtime 未变则直接读缓存，避免每次重跑 CDA 抽取。
    parsed_json: str = ""
    parsed_mtime: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "source_type": self.source_type,
            "chief_complaint": self.chief_complaint,
            "data_dir": self.data_dir,
            "file_count": self.file_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ReportRecord:
    """reports 表一行。"""

    case_id: str
    status: str  # "done" | "needs_human" | "failed"
    report_md: str = ""
    sections_md_json: str = "{}"
    citations_json: str = "[]"
    warnings_json: str = "[]"
    rag_evidence_json: str = "[]"
    imaging_refs_json: str = "[]"
    ecg_refs_json: str = "[]"
    features_json: str = "[]"
    diagnoses_json: str = "[]"           # 会议 2026-07-15 新格式
    uncertainties_json: str = "[]"        # 待确认项
    per_source_narrative_json: str = "{}" # 分源精炼摘要
    citation_notes_json: str = "{}"       # RAG 引用医生口吻说明（evidence_id -> note）
    fallback_level: str = "json"
    fallback_level_max: str = "json"
    scribe_iterations: int = 0
    critique_iterations: int = 0
    human_review_needed: bool = False
    human_review_reason: str = ""
    error_message: str = ""
    duration_ms: int = 0
    generated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """返回 API friendly dict（json 列反序列化）。"""

        return {
            "case_id": self.case_id,
            "status": self.status,
            "report_md": self.report_md,
            "sections_md": _safe_json_loads(self.sections_md_json, {}),
            "citations": _safe_json_loads(self.citations_json, []),
            "warnings": _safe_json_loads(self.warnings_json, []),
            "rag_evidence": _safe_json_loads(self.rag_evidence_json, []),
            "imaging_references": _safe_json_loads(self.imaging_refs_json, []),
            "ecg_references": _safe_json_loads(self.ecg_refs_json, []),
            "features": _safe_json_loads(self.features_json, []),
            "diagnoses": _safe_json_loads(self.diagnoses_json, []),
            "uncertainties": _safe_json_loads(self.uncertainties_json, []),
            "per_source_narrative": _safe_json_loads(self.per_source_narrative_json, {}),
            "citation_notes": _safe_json_loads(self.citation_notes_json, {}),
            "fallback_level": self.fallback_level,
            "fallback_level_max": self.fallback_level_max,
            "scribe_iterations": self.scribe_iterations,
            "critique_iterations": self.critique_iterations,
            "human_review_needed": self.human_review_needed,
            "human_review_reason": self.human_review_reason,
            "error_message": self.error_message,
            "duration_ms": self.duration_ms,
            "generated_at": self.generated_at,
        }


# ---------------------------------------------------------------------------
# 连接管理
# ---------------------------------------------------------------------------
_DB_PATH_CACHE: Optional[str] = None
# NOTE: _INIT_LOCK 必须懒创建，绑定到调用时的 event loop；否则测试环境里
# 每个 test 独立 loop 会触发 "bound to a different event loop"。
_INIT_LOCK: Optional[asyncio.Lock] = None
_INITIALIZED = False


def _get_init_lock() -> asyncio.Lock:
    """返回当前 event loop 上的 init lock（懒创建）。"""

    global _INIT_LOCK
    if _INIT_LOCK is None:
        _INIT_LOCK = asyncio.Lock()
    return _INIT_LOCK


def _resolve_db_path() -> str:
    """从 settings 拿 SQLite 路径，父目录不存在时自动创建。"""

    global _DB_PATH_CACHE
    if _DB_PATH_CACHE is not None:
        return _DB_PATH_CACHE
    settings = get_settings()
    p = Path(settings.app.db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    _DB_PATH_CACHE = str(p)
    return _DB_PATH_CACHE


def reset_db_path_cache() -> None:
    """测试用：清缓存以便切换到 tmp_path。"""

    global _DB_PATH_CACHE, _INITIALIZED, _INIT_LOCK
    _DB_PATH_CACHE = None
    _INITIALIZED = False
    _INIT_LOCK = None  # 让下一次 ensure_schema 在新 loop 上重建 lock


@asynccontextmanager
async def _connect() -> AsyncIterator[aiosqlite.Connection]:
    """获得 aiosqlite 连接（每次调用 open/close；SQLite 单文件模式够用）。

    WAL 模式一次性在 :func:`ensure_schema` 中启用；这里只开连接。
    ``timeout=30`` 让并发写者最多等 30s 排队，避免撞 database is locked。
    """

    await ensure_schema()
    db_path = _resolve_db_path()
    conn = await aiosqlite.connect(db_path, timeout=30.0)
    try:
        await conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = aiosqlite.Row
        yield conn
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cases (
    case_id         TEXT PRIMARY KEY,
    title           TEXT NOT NULL DEFAULT '',
    source_type     TEXT NOT NULL DEFAULT 'server',
    chief_complaint TEXT NOT NULL DEFAULT '',
    data_dir        TEXT NOT NULL DEFAULT '',
    file_count      INTEGER NOT NULL DEFAULT 0,
    parsed_json     TEXT NOT NULL DEFAULT '',
    parsed_mtime    REAL NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cases_source ON cases(source_type, created_at DESC);

CREATE TABLE IF NOT EXISTS reports (
    case_id                TEXT PRIMARY KEY,
    status                 TEXT NOT NULL,
    report_md              TEXT NOT NULL DEFAULT '',
    sections_md_json       TEXT NOT NULL DEFAULT '{}',
    citations_json         TEXT NOT NULL DEFAULT '[]',
    warnings_json          TEXT NOT NULL DEFAULT '[]',
    rag_evidence_json      TEXT NOT NULL DEFAULT '[]',
    imaging_refs_json      TEXT NOT NULL DEFAULT '[]',
    ecg_refs_json          TEXT NOT NULL DEFAULT '[]',
    features_json          TEXT NOT NULL DEFAULT '[]',
    diagnoses_json             TEXT NOT NULL DEFAULT '[]',
    uncertainties_json         TEXT NOT NULL DEFAULT '[]',
    per_source_narrative_json  TEXT NOT NULL DEFAULT '{}',
    citation_notes_json    TEXT NOT NULL DEFAULT '{}',
    fallback_level         TEXT NOT NULL DEFAULT 'json',
    fallback_level_max     TEXT NOT NULL DEFAULT 'json',
    scribe_iterations      INTEGER NOT NULL DEFAULT 0,
    critique_iterations    INTEGER NOT NULL DEFAULT 0,
    human_review_needed    INTEGER NOT NULL DEFAULT 0,
    human_review_reason    TEXT NOT NULL DEFAULT '',
    error_message          TEXT NOT NULL DEFAULT '',
    duration_ms            INTEGER NOT NULL DEFAULT 0,
    generated_at           TEXT NOT NULL,
    FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status, generated_at DESC);
"""


async def ensure_schema() -> None:
    """启动时调一次（idempotent）；测试 fixture 也可显式调。

    同时启用 WAL 模式（并发读写不打架），避免每次连接都设一遍触发锁。
    """

    global _INITIALIZED
    if _INITIALIZED:
        return
    async with _get_init_lock():
        if _INITIALIZED:
            return
        db_path = _resolve_db_path()
        conn = await aiosqlite.connect(db_path, timeout=30.0)
        try:
            # WAL: 允许多写者/多读者并发；journal 写入不阻塞读。
            # 只在 schema 初始化时设一次；WAL 状态会持久保存到数据库文件。
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            await conn.executescript(_SCHEMA_SQL)
            # 幂等迁移：老 db 里 cases 表可能没有 parsed_json / parsed_mtime。
            # SQLite 不支持 ADD COLUMN IF NOT EXISTS，先查列后决定是否加。
            cur = await conn.execute("PRAGMA table_info(cases);")
            existing_cols = {row[1] for row in await cur.fetchall()}
            if "parsed_json" not in existing_cols:
                await conn.execute("ALTER TABLE cases ADD COLUMN parsed_json TEXT NOT NULL DEFAULT '';")
                logger.info("storage.migrate added cases.parsed_json")
            if "parsed_mtime" not in existing_cols:
                await conn.execute("ALTER TABLE cases ADD COLUMN parsed_mtime REAL NOT NULL DEFAULT 0;")
                logger.info("storage.migrate added cases.parsed_mtime")
            # 幂等迁移：reports 表新增 3 列（会议 2026-07-15 新格式）
            cur = await conn.execute("PRAGMA table_info(reports);")
            report_cols = {row[1] for row in await cur.fetchall()}
            if "diagnoses_json" not in report_cols:
                await conn.execute("ALTER TABLE reports ADD COLUMN diagnoses_json TEXT NOT NULL DEFAULT '[]';")
                logger.info("storage.migrate added reports.diagnoses_json")
            if "uncertainties_json" not in report_cols:
                await conn.execute("ALTER TABLE reports ADD COLUMN uncertainties_json TEXT NOT NULL DEFAULT '[]';")
                logger.info("storage.migrate added reports.uncertainties_json")
            if "per_source_narrative_json" not in report_cols:
                await conn.execute("ALTER TABLE reports ADD COLUMN per_source_narrative_json TEXT NOT NULL DEFAULT '{}';")
                logger.info("storage.migrate added reports.per_source_narrative_json")
            if "citation_notes_json" not in report_cols:
                await conn.execute("ALTER TABLE reports ADD COLUMN citation_notes_json TEXT NOT NULL DEFAULT '{}';")
                logger.info("storage.migrate added reports.citation_notes_json")
            await conn.commit()
            _INITIALIZED = True
            logger.info("storage.ensure_schema done", extra={"db_path": db_path})
        finally:
            await conn.close()


# ---------------------------------------------------------------------------
# cases DAO
# ---------------------------------------------------------------------------
async def upsert_case(record: CaseRecord) -> None:
    """插入或更新病例（case_id 冲突时覆盖 title/chief_complaint/file_count 等）。"""

    now = _utcnow_iso()
    if not record.created_at:
        record.created_at = now
    record.updated_at = now

    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO cases (case_id, title, source_type, chief_complaint,
                               data_dir, file_count,
                               parsed_json, parsed_mtime,
                               created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                title = excluded.title,
                source_type = excluded.source_type,
                chief_complaint = excluded.chief_complaint,
                data_dir = excluded.data_dir,
                file_count = excluded.file_count,
                parsed_json = excluded.parsed_json,
                parsed_mtime = excluded.parsed_mtime,
                updated_at = excluded.updated_at
            """,
            (
                record.case_id,
                record.title,
                record.source_type,
                record.chief_complaint,
                record.data_dir,
                record.file_count,
                record.parsed_json,
                record.parsed_mtime,
                record.created_at,
                record.updated_at,
            ),
        )
        await conn.commit()


async def update_case_parsed_cache(
    case_id: str, *, parsed_json: str, parsed_mtime: float,
) -> bool:
    """仅更新 parsed_json + parsed_mtime + updated_at；不改其他字段。"""

    async with _connect() as conn:
        cur = await conn.execute(
            "UPDATE cases SET parsed_json = ?, parsed_mtime = ?, updated_at = ? "
            "WHERE case_id = ?",
            (parsed_json, parsed_mtime, _utcnow_iso(), case_id),
        )
        await conn.commit()
        return cur.rowcount > 0


async def clear_case_parsed_cache(case_id: str) -> bool:
    """手动"重新解析"接口：把 parsed_json / parsed_mtime 清零。"""

    return await update_case_parsed_cache(
        case_id, parsed_json="", parsed_mtime=0.0,
    )


async def get_case(case_id: str) -> Optional[CaseRecord]:
    async with _connect() as conn:
        cur = await conn.execute(
            "SELECT * FROM cases WHERE case_id = ?", (case_id,)
        )
        row = await cur.fetchone()
        return _row_to_case(row) if row else None


def _sync_get_case_data_dir(case_id: str) -> Optional[str]:
    """同步读取 cases 表某 case 的 data_dir 字段。

    专供 :func:`backend.api.diagnosis_service._safe_case_dir` 兜底 external
    path 场景使用（那是同步上下文，不能 await）。用标准库 sqlite3 直连。
    schema 已 ensure；只读单行，几毫秒开销。
    """

    import sqlite3
    try:
        p = _resolve_db_path()
        conn = sqlite3.connect(p, timeout=5.0)
        try:
            cur = conn.execute("SELECT data_dir FROM cases WHERE case_id = ?", (case_id,))
            row = cur.fetchone()
            if row and row[0]:
                return str(row[0])
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        pass
    return None


async def list_cases(
    *,
    source_type: Optional[str] = None,
    limit: int = 200,
) -> List[CaseRecord]:
    """按 updated_at DESC 列表；可选按 source_type 过滤。"""

    async with _connect() as conn:
        if source_type:
            cur = await conn.execute(
                "SELECT * FROM cases WHERE source_type = ? "
                "ORDER BY updated_at DESC LIMIT ?",
                (source_type, limit),
            )
        else:
            cur = await conn.execute(
                "SELECT * FROM cases ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            )
        rows = await cur.fetchall()
        return [_row_to_case(r) for r in rows]


async def delete_case(case_id: str) -> bool:
    async with _connect() as conn:
        cur = await conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
        await conn.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# reports DAO
# ---------------------------------------------------------------------------
async def upsert_report(record: ReportRecord) -> None:
    """插入或更新报告（case_id 主键；同一病例只保留最新一份）。"""

    if not record.generated_at:
        record.generated_at = _utcnow_iso()

    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO reports (
                case_id, status, report_md, sections_md_json,
                citations_json, warnings_json, rag_evidence_json,
                imaging_refs_json, ecg_refs_json, features_json,
                diagnoses_json, uncertainties_json, per_source_narrative_json,
                citation_notes_json,
                fallback_level, fallback_level_max,
                scribe_iterations, critique_iterations,
                human_review_needed, human_review_reason,
                error_message, duration_ms, generated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                status = excluded.status,
                report_md = excluded.report_md,
                sections_md_json = excluded.sections_md_json,
                citations_json = excluded.citations_json,
                warnings_json = excluded.warnings_json,
                rag_evidence_json = excluded.rag_evidence_json,
                imaging_refs_json = excluded.imaging_refs_json,
                ecg_refs_json = excluded.ecg_refs_json,
                features_json = excluded.features_json,
                diagnoses_json = excluded.diagnoses_json,
                uncertainties_json = excluded.uncertainties_json,
                per_source_narrative_json = excluded.per_source_narrative_json,
                citation_notes_json = excluded.citation_notes_json,
                fallback_level = excluded.fallback_level,
                fallback_level_max = excluded.fallback_level_max,
                scribe_iterations = excluded.scribe_iterations,
                critique_iterations = excluded.critique_iterations,
                human_review_needed = excluded.human_review_needed,
                human_review_reason = excluded.human_review_reason,
                error_message = excluded.error_message,
                duration_ms = excluded.duration_ms,
                generated_at = excluded.generated_at
            """,
            (
                record.case_id,
                record.status,
                record.report_md,
                record.sections_md_json,
                record.citations_json,
                record.warnings_json,
                record.rag_evidence_json,
                record.imaging_refs_json,
                record.ecg_refs_json,
                record.features_json,
                record.diagnoses_json,
                record.uncertainties_json,
                record.per_source_narrative_json,
                record.citation_notes_json,
                record.fallback_level,
                record.fallback_level_max,
                record.scribe_iterations,
                record.critique_iterations,
                1 if record.human_review_needed else 0,
                record.human_review_reason,
                record.error_message,
                record.duration_ms,
                record.generated_at,
            ),
        )
        await conn.commit()


async def get_report(case_id: str) -> Optional[ReportRecord]:
    async with _connect() as conn:
        cur = await conn.execute(
            "SELECT * FROM reports WHERE case_id = ?", (case_id,)
        )
        row = await cur.fetchone()
        return _row_to_report(row) if row else None


async def list_reports(*, limit: int = 200) -> List[ReportRecord]:
    async with _connect() as conn:
        cur = await conn.execute(
            "SELECT * FROM reports ORDER BY generated_at DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [_row_to_report(r) for r in rows]


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------
def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_case(row: aiosqlite.Row) -> CaseRecord:
    # 兼容旧 db（parsed_json/parsed_mtime 列缺失时给默认值）
    try:
        parsed_json = row["parsed_json"]
    except (KeyError, IndexError):
        parsed_json = ""
    try:
        parsed_mtime = row["parsed_mtime"]
    except (KeyError, IndexError):
        parsed_mtime = 0.0
    return CaseRecord(
        case_id=row["case_id"],
        title=row["title"],
        source_type=row["source_type"],
        chief_complaint=row["chief_complaint"],
        data_dir=row["data_dir"],
        file_count=row["file_count"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        parsed_json=parsed_json or "",
        parsed_mtime=float(parsed_mtime or 0.0),
    )


def _row_to_report(row: aiosqlite.Row) -> ReportRecord:
    # 用 dict-like 访问兼容 sqlite3.Row + 缺列
    keys = row.keys() if hasattr(row, "keys") else []
    def _get(k, default):
        try:
            return row[k] if (not keys or k in keys) else default
        except (IndexError, KeyError):
            return default
    return ReportRecord(
        case_id=row["case_id"],
        status=row["status"],
        report_md=row["report_md"],
        sections_md_json=row["sections_md_json"],
        citations_json=row["citations_json"],
        warnings_json=row["warnings_json"],
        rag_evidence_json=row["rag_evidence_json"],
        imaging_refs_json=row["imaging_refs_json"],
        ecg_refs_json=row["ecg_refs_json"],
        features_json=row["features_json"],
        diagnoses_json=_get("diagnoses_json", "[]"),
        uncertainties_json=_get("uncertainties_json", "[]"),
        per_source_narrative_json=_get("per_source_narrative_json", "{}"),
        citation_notes_json=_get("citation_notes_json", "{}"),
        fallback_level=row["fallback_level"],
        fallback_level_max=row["fallback_level_max"],
        scribe_iterations=row["scribe_iterations"],
        critique_iterations=row["critique_iterations"],
        human_review_needed=bool(row["human_review_needed"]),
        human_review_reason=row["human_review_reason"],
        error_message=row["error_message"],
        duration_ms=row["duration_ms"],
        generated_at=row["generated_at"],
    )


def _safe_json_loads(text: str, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


__all__ = [
    "CaseRecord",
    "ReportRecord",
    "ensure_schema",
    "reset_db_path_cache",
    "_sync_get_case_data_dir",
    "upsert_case",
    "update_case_parsed_cache",
    "clear_case_parsed_cache",
    "get_case",
    "list_cases",
    "delete_case",
    "upsert_report",
    "get_report",
    "list_reports",
]
