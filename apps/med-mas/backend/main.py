"""
backend.main
------------

FastAPI 服务入口。对标 ARCHITECTURE.md §四：

    "后端服务：FastAPI（提供异步的流式生成与打断回调接口），
     Redis / PostgreSQL。"

启动/关闭生命周期
~~~~~~~~~~~~~~~~~
- **startup**：
    1. :func:`configure_logging`  —— 单点日志配置；此前的日志会补齐。
    2. :func:`initialize_checkpointer` —— 建立 Postgres / Redis / memory saver。
    3. :func:`ensure_schema` —— 建 SQLite cases / reports 表。
    4. :func:`get_llm_client` / :func:`get_rag_client` —— 预热出站客户端，
       避免第一次业务请求承担 TCP 建连时延。
    5. :func:`build_workflow`  —— 编译 LangGraph，落到 ``app.state.compiled_graph``。
- **shutdown**：
    反向清理 —— 关闭 checkpointer / LLM / RAG 连接池。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend import __version__
from backend.api.diagnosis_routes import router as diagnosis_router
from backend.api.prompts_routes import router as prompts_router
from backend.api.routes import router as api_router
from backend.core.checkpointer import (
    close_checkpointer,
    get_checkpointer,
    get_checkpointer_backend,
    initialize_checkpointer,
)
from backend.core.config import get_settings
from backend.core.storage import ensure_schema as ensure_storage_schema
from backend.core.workflow import build_workflow
from backend.utils.llm_client import get_llm_client
from backend.utils.logger import configure_logging, get_logger
from backend.utils.rag_client import get_rag_client

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan hook：串起所有基建组件。"""

    # 1) 日志必须最先配置，以便后续所有 startup 阶段日志也走统一格式。
    configure_logging()
    settings = get_settings()
    logger.info(
        "app.startup begin",
        extra={
            "version": __version__,
            "env": settings.app.env,
            "log_level": settings.app.log_level,
            "config_safe": settings.to_safe_dict(),
        },
    )

    # 2) checkpointer
    try:
        await initialize_checkpointer()
        backend_name = get_checkpointer_backend()
        logger.info(
            "app.startup checkpointer ready",
            extra={"backend": backend_name},
        )
        # 显式警告：memory saver 不持久化，进程重启会丢失挂起的 human_review
        # 会话与所有 checkpoint。生产环境务必上 Redis / Postgres。
        if backend_name == "memory":
            banner_lines = [
                "",
                "  ============================================================",
                "  ⚠️  CHECKPOINTER = MEMORY (非持久化)                     ",
                "     进程重启将丢失所有挂起的 human_review 会话与 checkpoint",
                "     生产环境请配置 STORAGE_REDIS_URL 或 STORAGE_POSTGRES_DSN",
                "  ============================================================",
                "",
            ]
            for line in banner_lines:
                logger.warning(line)
    except Exception:  # noqa: BLE001
        logger.exception("app.startup checkpointer init failed")
        raise

    # 3) SQLite 前端病例/报告存储表（idempotent）
    try:
        await ensure_storage_schema()
        logger.info(
            "app.startup storage schema ready",
            extra={"db_path": settings.app.db_path},
        )
    except Exception:  # noqa: BLE001
        logger.exception("app.startup storage schema init failed")
        raise

    # 3) 出站客户端预热
    try:
        await get_llm_client()
        await get_rag_client()
        logger.info("app.startup outbound clients ready")
    except Exception:  # noqa: BLE001
        logger.exception("app.startup outbound clients preload failed")
        # 客户端预热失败不阻止服务启动：允许后续按需重试。

    # 4) 编译 LangGraph，把持有的 saver 注入
    try:
        checkpointer = get_checkpointer()
        compiled = build_workflow(checkpointer=checkpointer)
        app.state.compiled_graph = compiled
        logger.info("app.startup workflow compiled")
    except Exception:  # noqa: BLE001
        logger.exception("app.startup workflow compile failed")
        raise

    logger.info("app.startup done — accepting traffic")

    try:
        yield
    finally:
        logger.info("app.shutdown begin")
        # 反向清理
        try:
            llm_client = await get_llm_client()
            await llm_client.aclose()
        except Exception:  # noqa: BLE001
            logger.exception("app.shutdown llm client close failed")
        try:
            rag_client = await get_rag_client()
            await rag_client.aclose()
        except Exception:  # noqa: BLE001
            logger.exception("app.shutdown rag client close failed")
        try:
            await close_checkpointer()
        except Exception:  # noqa: BLE001
            logger.exception("app.shutdown checkpointer close failed")
        logger.info("app.shutdown done")


# ---------------------------------------------------------------------------
# FastAPI 实例
# ---------------------------------------------------------------------------
def create_app() -> FastAPI:
    """工厂函数：便于测试 / 多实例部署。"""

    settings = get_settings()

    app = FastAPI(
        title="med-mas backend",
        version=__version__,
        summary="医疗多智能体系统 · 后端服务",
        description=(
            "基于 Qwen3.5-122B + UltraRAG + LangGraph 的临床诊断多智能体系统。"
            "参见 ARCHITECTURE.md。"
        ),
        lifespan=lifespan,
        # 在 prod 生成默认关闭交互式 docs（可在 nginx 侧再控制访问）。
        docs_url="/docs" if settings.app.env != "prod" else None,
        redoc_url="/redoc" if settings.app.env != "prod" else None,
    )

    # CORS：由上游医疗系统统一前端调用；生产建议由 gateway 承担 CORS。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 原生 /v1/diagnose 路由（保留）+ 前端 /api/diagnosis/* 路由 + /api/prompts/* 路由
    app.include_router(api_router)
    app.include_router(diagnosis_router)
    app.include_router(prompts_router)

    # ---- 静态文件挂载 ----------------------------------------------------
    # /static/derived  → data/derived/  (DICOM PNG / ECG PNG / US MP4)
    # /static/uploads  → data/uploads/  (前端上传的原始病例文件)
    # /static/data     → APP_DATA_ROOT/  (服务器已有病例的原始文件)
    _mount_static_safely(app, "/static/derived", "data/derived", "static-derived")
    _mount_static_safely(app, "/static/uploads", settings.app.uploads_dir, "static-uploads")
    _mount_static_safely(app, "/static/data", settings.app.data_root, "static-data")

    # 生产/演示：若前端已 build，直接挂 dist/ 到 /  一体访问
    # （无需另起 Vite dev server；避免服务器 Node 版本太旧跑不了 Vite 7）
    _mount_static_safely_html(app, "/", "frontend/dist", "frontend-dist")

    return app


def _mount_static_safely(app: FastAPI, url_path: str, disk_path: str, name: str) -> None:
    """StaticFiles 需要目录已存在；不存在就创建，创建失败降级为警告。"""

    try:
        p = Path(disk_path)
        p.mkdir(parents=True, exist_ok=True)
        app.mount(url_path, StaticFiles(directory=str(p)), name=name)
        logger.info(
            "app.static mounted",
            extra={"url": url_path, "dir": str(p), "name": name},
        )
    except Exception:  # noqa: BLE001
        logger.exception("app.static mount failed", extra={"url": url_path, "dir": disk_path})


def _mount_static_safely_html(app: FastAPI, url_path: str, disk_path: str, name: str) -> None:
    """挂载 SPA build 目录（含 index.html）。**disk_path 不存在时静默跳过**——
    首次 clone 或未 build 前端时不影响后端启动；build 后重启即可生效。"""

    p = Path(disk_path)
    if not p.exists() or not (p / "index.html").exists():
        logger.info(
            "app.static frontend/dist not found, skipping SPA mount",
            extra={"dir": str(p)},
        )
        return
    try:
        app.mount(url_path, StaticFiles(directory=str(p), html=True), name=name)
        logger.info(
            "app.static SPA mounted",
            extra={"url": url_path, "dir": str(p), "name": name},
        )
    except Exception:  # noqa: BLE001
        logger.exception("app.static SPA mount failed", extra={"dir": str(p)})


# ASGI 入口（``uvicorn backend.main:app``）
app = create_app()


# ---------------------------------------------------------------------------
# CLI 便捷入口：``python -m backend.main``
# ---------------------------------------------------------------------------
def _main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=settings.app.host,
        port=settings.app.port,
        log_level=settings.app.log_level.lower(),
        # uvicorn 的日志会被我们统一的 configure_logging 收编
        access_log=False,
    )


if __name__ == "__main__":
    _main()
