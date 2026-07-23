"""
backend.utils.logger
--------------------

统一日志中枢。目标：**让每一条日志都能被单向串起来**。

设计要点
~~~~~~~~
1. **上下文透传**：使用 :class:`contextvars.ContextVar` 保存
   ``request_id / patient_id / node / attempt`` 等字段，跨 async 边界
   （FastAPI 请求 → LangGraph 节点 → LLM 调用）无损传递。
2. **双格式输出**：``APP_LOG_FORMAT=json`` 走结构化 JSON（生产），
   否则走彩色人读格式（本地/调试）。
3. **静默噪音**：``uvicorn.access`` / ``httpx`` / ``openai`` 等第三方
   库的 INFO 级日志被压到 WARNING，避免淹没业务事件。
4. **强制单点配置**：整个进程只允许 :func:`configure_logging` 调用一次；
   业务模块只用 ``logger = logging.getLogger(__name__)`` 即可自动继承。

典型用法
~~~~~~~~
::

    # main.py 启动阶段
    configure_logging()

    # 进入 FastAPI 请求
    with log_context(request_id="req_xxx", patient_id="FA001"):
        await workflow.ainvoke(state)

    # Agent 内部
    logger = logging.getLogger(__name__)
    logger.info("specialist extracted %d features", len(features))
    # -> 自动带上 request_id / patient_id / node 等字段
"""

from __future__ import annotations

import json
import logging
import logging.config
import os
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Dict, Iterator, Mapping, Optional

from backend.core.config import get_settings

# ---------------------------------------------------------------------------
# 上下文变量：跨 async 边界透传
# ---------------------------------------------------------------------------
_LOG_CONTEXT: ContextVar[Dict[str, Any]] = ContextVar("med_mas_log_context", default={})


# 需要在日志里默认展示的上下文字段（有序）。
# 未在此列出的 kwargs 也会附加，但排在这些之后。
_ORDERED_CONTEXT_KEYS = (
    "request_id",
    "patient_id",
    "node",
    "agent",
    "attempt",
    "llm_request_id",
    "fallback_level",
)


def bind_context(**kwargs: Any) -> Token:
    """在当前上下文追加/覆盖字段，返回 :class:`Token` 供 :func:`reset_context`。

    大多数情况下更推荐 :func:`log_context` 上下文管理器。
    """

    current = dict(_LOG_CONTEXT.get())
    current.update({k: v for k, v in kwargs.items() if v is not None})
    return _LOG_CONTEXT.set(current)


def reset_context(token: Token) -> None:
    _LOG_CONTEXT.reset(token)


def get_context() -> Dict[str, Any]:
    return dict(_LOG_CONTEXT.get())


def clear_context() -> None:
    _LOG_CONTEXT.set({})


@contextmanager
def log_context(**kwargs: Any) -> Iterator[Dict[str, Any]]:
    """临时绑定日志上下文，退出时自动回滚。

    ::

        with log_context(request_id="abc", node="specialist"):
            logger.info("start extracting features")
    """

    token = bind_context(**kwargs)
    try:
        yield get_context()
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# Logging Filter / Formatter
# ---------------------------------------------------------------------------
class _ContextInjectingFilter(logging.Filter):
    """把 :data:`_LOG_CONTEXT` 中的字段挂到每条 LogRecord 上。"""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        ctx = _LOG_CONTEXT.get()
        # 保留字段：不要覆盖 LogRecord 内建字段
        for key, value in ctx.items():
            if not hasattr(record, key):
                setattr(record, key, value)
        # 让 formatter 能拿到完整的 context dict
        record.log_context = ctx
        return True


class _JsonFormatter(logging.Formatter):
    """结构化 JSON formatter，适合送入 ELK / Loki。"""

    _RESERVED = {
        "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
        "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
        "created", "msecs", "relativeCreated", "thread", "threadName",
        "processName", "process", "message", "log_context",
    }

    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        payload: Dict[str, Any] = {
            "ts": _format_timestamp(record.created),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
        }
        ctx = getattr(record, "log_context", None) or {}
        if ctx:
            payload["ctx"] = ctx
        # 允许业务代码用 logger.info("...", extra={"foo": 1}) 附加字段
        for key, value in record.__dict__.items():
            if key in self._RESERVED or key.startswith("_"):
                continue
            if key in payload or key in ctx:
                continue
            try:
                json.dumps(value)  # 探测可序列化
                payload[key] = value
            except (TypeError, ValueError):
                payload[key] = repr(value)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False)


class _HumanFormatter(logging.Formatter):
    """彩色可读 formatter。TTY 下用 ANSI，否则退回无色。"""

    _LEVEL_COLORS = {
        "DEBUG": "\033[36m",     # cyan
        "INFO": "\033[32m",      # green
        "WARNING": "\033[33m",   # yellow
        "ERROR": "\033[31m",     # red
        "CRITICAL": "\033[1;31m",  # bold red
    }
    _RESET = "\033[0m"
    _DIM = "\033[2m"
    _CYAN = "\033[36m"

    def __init__(self, *, use_color: bool) -> None:
        super().__init__()
        self._use_color = use_color

    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        ts = time.strftime("%H:%M:%S", time.localtime(record.created)) + f".{int(record.msecs):03d}"
        level = record.levelname
        color = self._LEVEL_COLORS.get(level, "") if self._use_color else ""
        reset = self._RESET if self._use_color else ""
        dim = self._DIM if self._use_color else ""
        cyan = self._CYAN if self._use_color else ""

        ctx = getattr(record, "log_context", None) or {}
        ctx_parts = []
        for key in _ORDERED_CONTEXT_KEYS:
            if key in ctx and ctx[key] is not None:
                ctx_parts.append(f"{key}={ctx[key]}")
        for key, value in ctx.items():
            if key in _ORDERED_CONTEXT_KEYS:
                continue
            ctx_parts.append(f"{key}={value}")
        ctx_str = f" {cyan}[{' '.join(ctx_parts)}]{reset}" if ctx_parts else ""

        base = (
            f"{dim}{ts}{reset} "
            f"{color}{level:<7}{reset} "
            f"{dim}{record.name}:{record.funcName}:{record.lineno}{reset}"
            f"{ctx_str} "
            f"{record.getMessage()}"
        )
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


# ---------------------------------------------------------------------------
# 配置入口
# ---------------------------------------------------------------------------
_CONFIGURED: bool = False


def configure_logging(
    *,
    level: Optional[str] = None,
    fmt: Optional[str] = None,
    force: bool = False,
) -> None:
    """一次性配置根 logger。

    Parameters
    ----------
    level:
        覆盖 :attr:`AppSettings.log_level`。
    fmt:
        ``"json"`` 或 ``"human"``。默认按环境自动选择：
        非 tty / prod 环境走 json，其余走 human。
    force:
        允许重复配置（测试用）。
    """

    global _CONFIGURED
    if _CONFIGURED and not force:
        return

    settings = get_settings()
    level = (level or settings.app.log_level).upper()

    if fmt is None:
        env_fmt = os.getenv("APP_LOG_FORMAT")
        if env_fmt:
            fmt = env_fmt.lower()
        elif settings.app.env == "prod" or not sys.stderr.isatty():
            fmt = "json"
        else:
            fmt = "human"

    if fmt == "json":
        formatter: logging.Formatter = _JsonFormatter()
    else:
        formatter = _HumanFormatter(use_color=sys.stderr.isatty())

    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(formatter)
    handler.addFilter(_ContextInjectingFilter())

    root = logging.getLogger()
    # 清空既有 handler，避免 uvicorn / pytest 预置的处理器叠加。
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)

    # 压制吵闹的第三方库
    for noisy in (
        "uvicorn.access",
        "uvicorn.error",
        "httpx",
        "httpcore",
        "openai",
        "openai._base_client",
        "asyncio",
    ):
        logging.getLogger(noisy).setLevel(
            logging.WARNING if level in {"INFO", "DEBUG"} else level
        )

    _CONFIGURED = True

    logging.getLogger(__name__).info(
        "logging configured: level=%s format=%s env=%s",
        level,
        fmt,
        settings.app.env,
    )


def get_logger(name: str) -> logging.Logger:
    """薄封装，便于以后统一切换（例如切到 structlog）。"""

    return logging.getLogger(name)


# ---------------------------------------------------------------------------
# 帮助函数
# ---------------------------------------------------------------------------
def _format_timestamp(created: float) -> str:
    lt = time.localtime(created)
    ms = int((created - int(created)) * 1000)
    return time.strftime("%Y-%m-%dT%H:%M:%S", lt) + f".{ms:03d}"


def redact(value: Optional[str], *, keep: int = 2) -> Optional[str]:
    """脱敏一个字符串（保留前后 ``keep`` 个字符），供日志/健康检查使用。"""

    if value is None:
        return None
    if len(value) <= keep * 2:
        return "***"
    return f"{value[:keep]}***{value[-keep:]}"


def snapshot_context(extra: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """获取当前上下文 + 额外字段的合并快照。

    用于把上下文塞进异步任务（例如 ``asyncio.create_task`` 之前）。
    """

    snap = get_context()
    if extra:
        snap.update({k: v for k, v in extra.items() if v is not None})
    return snap


__all__ = [
    "configure_logging",
    "get_logger",
    "log_context",
    "bind_context",
    "reset_context",
    "get_context",
    "clear_context",
    "snapshot_context",
    "redact",
]
