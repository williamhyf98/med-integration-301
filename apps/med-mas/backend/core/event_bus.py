"""
backend.core.event_bus
----------------------

轻量 in-process 事件广播总线。用于把 workflow 内部（vision/scribe/critique）
的进度事件透传给 SSE endpoint。

设计约束
~~~~~~~~
- **不侵入 workflow 图结构**：LangGraph 节点里想广播事件时，只需
  ``publish_event(kind, payload)``；不需要引用 SSE endpoint 或任何 web 对象。
- **ContextVar 隔离**：每次 SSE 请求进入 workflow 前 ``bind_event_bus()``
  绑定自己的 asyncio.Queue；同一进程内多个并发 SSE 请求互不干扰。
- **未绑定时静默丢弃**：非 SSE 场景（例如 ``run_from_data.py`` 或 pytest
  用 mock LLM 跑 workflow）不会因缺失 bus 而报错。
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar, Token
from typing import Any, Dict, Optional


_CURRENT_BUS: ContextVar[Optional["EventBus"]] = ContextVar(
    "med_mas_event_bus", default=None,
)


class EventBus:
    """一个 async 队列包装：workflow 内部 publish，SSE endpoint 端 consume。"""

    def __init__(self, maxsize: int = 256) -> None:
        self._q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        self._closed = False

    def put_nowait(self, event: Dict[str, Any]) -> None:
        """非阻塞入队。队列满时丢弃最老，保证 workflow 不被阻塞。"""

        if self._closed:
            return
        try:
            self._q.put_nowait(event)
        except asyncio.QueueFull:
            # 丢弃最老一条腾位子
            try:
                _ = self._q.get_nowait()
                self._q.put_nowait(event)
            except Exception:
                pass

    async def get(self) -> Dict[str, Any]:
        return await self._q.get()

    def close(self) -> None:
        self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed


def bind_event_bus(bus: EventBus) -> Token:
    """把当前协程/task 绑定到一个 bus。用 ``reset_event_bus(token)`` 恢复。"""

    return _CURRENT_BUS.set(bus)


def reset_event_bus(token: Token) -> None:
    _CURRENT_BUS.reset(token)


def publish_event(kind: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """workflow 内部广播事件。未绑定 bus 时静默丢弃。

    同时把事件转发给全局 :mod:`backend.core.progress_tracker`，让
    ``POST /api/diagnosis/batch-status`` 前端轮询可拿到最新进度
    （批量场景下前端不再需要为每例开 SSE，只需 1 个短轮询请求即可）。
    """

    # 1. 全局 progress tracker（批量轮询用）— 无 bus 时也生效
    try:
        from backend.core.progress_tracker import record_event
        record_event(None, kind, payload)  # case_id 从 log context 取
    except Exception:  # noqa: BLE001
        pass

    # 2. per-request EventBus（单例 SSE 用）
    bus = _CURRENT_BUS.get()
    if bus is None or bus.closed:
        return
    ev: Dict[str, Any] = {"kind": kind}
    if payload:
        ev["payload"] = payload
    bus.put_nowait(ev)


__all__ = [
    "EventBus",
    "bind_event_bus",
    "reset_event_bus",
    "publish_event",
]
