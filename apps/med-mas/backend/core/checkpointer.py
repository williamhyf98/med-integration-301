"""
backend.core.checkpointer
-------------------------

LangGraph 状态机的持久化 saver 管理。对标 ARCHITECTURE.md §四：

    "后端服务：FastAPI（提供异步的流式生成与打断回调接口），
     Redis / PostgreSQL。"

以及 §2.2 人机协同回调：

    "在产生低置信度推理，或 L2 围栏触发拦截时，系统暂停状态机，
     将当前上下文挂起，通过回调接口请求主治医生进行干预审批。"

后端选择策略
~~~~~~~~~~~~
按优先级依次尝试，任何一步失败会记录 warn 并回退到下一档：

1. **PostgreSQL**（推荐生产）: 通过 :attr:`StorageSettings.postgres_dsn` 启用。
2. **Redis**（默认，快，短平快场景）: 通过 :attr:`StorageSettings.redis_url` 启用。
3. **InMemory**（开发/单测）: 无外部依赖，进程死则数据丢。

铁律
~~~~
- 本模块 **不** 感知业务；只负责把一个 :class:`BaseCheckpointSaver`
  的实例交给 :mod:`workflow`。
- 生命周期由 FastAPI 的 startup/shutdown 显式调用
  :func:`initialize_checkpointer` 与 :func:`close_checkpointer` 管理。
"""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import Optional

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from backend.core.config import StorageSettings, get_settings
from backend.utils.logger import get_logger, redact

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 后端标识
# ---------------------------------------------------------------------------
BACKEND_POSTGRES = "postgres"
BACKEND_REDIS = "redis"
BACKEND_MEMORY = "memory"


# ---------------------------------------------------------------------------
# 进程级单例状态
# ---------------------------------------------------------------------------
_saver: Optional[BaseCheckpointSaver] = None
_backend: Optional[str] = None
_exit_stack: Optional[AsyncExitStack] = None
_init_lock: asyncio.Lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# 初始化 / 关闭
# ---------------------------------------------------------------------------
async def initialize_checkpointer(
    *,
    storage: Optional[StorageSettings] = None,
    force: bool = False,
) -> BaseCheckpointSaver:
    """按配置选择并初始化 checkpoint saver。

    该函数应在 FastAPI 的 startup 事件中 **恰好被调用一次**。

    Parameters
    ----------
    storage:
        可选覆盖，默认使用 :func:`get_settings` 中的 storage 配置。
    force:
        允许重新初始化（关闭旧 saver）。测试专用，生产禁用。
    """

    global _saver, _backend, _exit_stack

    async with _init_lock:
        if _saver is not None and not force:
            logger.info(
                "checkpointer.initialize skip (already initialized)",
                extra={"backend": _backend},
            )
            return _saver

        if _saver is not None and force:
            logger.warning("checkpointer.initialize force reset")
            await _close_locked()

        storage = storage or get_settings().storage
        _exit_stack = AsyncExitStack()

        # ---- 1. Postgres --------------------------------------------------
        if storage.postgres_dsn:
            saver = await _try_postgres(storage=storage, stack=_exit_stack)
            if saver is not None:
                _saver = saver
                _backend = BACKEND_POSTGRES
                logger.info(
                    "checkpointer.initialized",
                    extra={"backend": _backend, "dsn": redact(storage.postgres_dsn, keep=4)},
                )
                return _saver

        # ---- 2. Redis -----------------------------------------------------
        if storage.redis_url:
            saver = await _try_redis(storage=storage, stack=_exit_stack)
            if saver is not None:
                _saver = saver
                _backend = BACKEND_REDIS
                logger.info(
                    "checkpointer.initialized",
                    extra={"backend": _backend, "url": redact(storage.redis_url, keep=4)},
                )
                return _saver

        # ---- 3. InMemory 兜底 --------------------------------------------
        logger.warning(
            "checkpointer.fallback to memory saver "
            "(no persistent backend available; suspended sessions will be lost on restart)"
        )
        _saver = MemorySaver()
        _backend = BACKEND_MEMORY
        return _saver


async def close_checkpointer() -> None:
    """在 FastAPI shutdown 中显式关闭 saver 与其底层连接池。"""

    async with _init_lock:
        await _close_locked()


async def _close_locked() -> None:
    global _saver, _backend, _exit_stack
    if _exit_stack is not None:
        try:
            await _exit_stack.aclose()
        except Exception:  # noqa: BLE001
            logger.exception("checkpointer.close exit stack failed")
    _saver = None
    _backend = None
    _exit_stack = None
    logger.info("checkpointer.closed")


# ---------------------------------------------------------------------------
# 后端探测
# ---------------------------------------------------------------------------
async def _try_postgres(
    *, storage: StorageSettings, stack: AsyncExitStack
) -> Optional[BaseCheckpointSaver]:
    """尝试构建 AsyncPostgresSaver；失败则返回 None。"""

    try:
        # 官方推荐路径；具体子模块在 langgraph>=0.2 稳定。
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # type: ignore
    except ImportError as exc:
        logger.warning(
            "checkpointer.postgres unavailable (module not installed)",
            extra={"exc": str(exc)[:200]},
        )
        return None

    try:
        cm = AsyncPostgresSaver.from_conn_string(storage.postgres_dsn)
        saver = await stack.enter_async_context(cm)
        # setup() 幂等地建表；失败则退出到下一档。
        await saver.setup()
        logger.info("checkpointer.postgres connected & setup ok")
        return saver
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "checkpointer.postgres init failed",
            extra={"exc_type": type(exc).__name__, "exc": str(exc)[:400]},
        )
        return None


async def _try_redis(
    *, storage: StorageSettings, stack: AsyncExitStack
) -> Optional[BaseCheckpointSaver]:
    """尝试构建 AsyncRedisSaver；失败则返回 None。"""

    # langgraph-checkpoint-redis 目前 API 有多种命名，逐个探测。
    saver_cls = None
    import_error: Optional[str] = None
    for module_path, cls_name in (
        ("langgraph.checkpoint.redis.aio", "AsyncRedisSaver"),
        ("langgraph.checkpoint.redis", "AsyncRedisSaver"),
        ("langgraph.checkpoint.redis", "RedisSaver"),
    ):
        try:
            module = __import__(module_path, fromlist=[cls_name])
            saver_cls = getattr(module, cls_name, None)
            if saver_cls is not None:
                break
        except ImportError as exc:
            import_error = str(exc)
            continue

    if saver_cls is None:
        logger.warning(
            "checkpointer.redis unavailable (module not installed)",
            extra={"last_import_error": import_error},
        )
        return None

    try:
        # 大多数实现暴露 from_conn_string / from_url 二者其一。
        factory = getattr(saver_cls, "from_conn_string", None) or getattr(
            saver_cls, "from_url", None
        )
        if factory is None:
            logger.error("checkpointer.redis missing factory method")
            return None
        cm_or_saver = factory(storage.redis_url)
        # 兼容"context manager"与"直接返回实例"两种约定。
        if hasattr(cm_or_saver, "__aenter__"):
            saver = await stack.enter_async_context(cm_or_saver)
        else:
            saver = cm_or_saver
        # 部分版本需要 setup()
        setup_fn = getattr(saver, "setup", None)
        if callable(setup_fn):
            result = setup_fn()
            if asyncio.iscoroutine(result):
                await result
        logger.info("checkpointer.redis connected ok")
        return saver
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "checkpointer.redis init failed",
            extra={"exc_type": type(exc).__name__, "exc": str(exc)[:400]},
        )
        return None


# ---------------------------------------------------------------------------
# 访问器
# ---------------------------------------------------------------------------
def get_checkpointer() -> BaseCheckpointSaver:
    """同步获取当前 saver。必须在 :func:`initialize_checkpointer` 之后调用。"""

    if _saver is None:
        raise RuntimeError(
            "Checkpointer not initialized. "
            "Call `await initialize_checkpointer()` in app startup first."
        )
    return _saver


def get_checkpointer_backend() -> str:
    """返回当前后端标识：postgres / redis / memory / uninitialized。"""

    return _backend or "uninitialized"


def is_persistent() -> bool:
    """当前后端是否具备跨进程持久化能力。用于 /healthz 与人工审核提示。"""

    return _backend in (BACKEND_POSTGRES, BACKEND_REDIS)


__all__ = [
    "BACKEND_POSTGRES",
    "BACKEND_REDIS",
    "BACKEND_MEMORY",
    "initialize_checkpointer",
    "close_checkpointer",
    "get_checkpointer",
    "get_checkpointer_backend",
    "is_persistent",
]
