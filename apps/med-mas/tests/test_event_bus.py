"""tests.test_event_bus

覆盖 :mod:`backend.core.event_bus`：
- publish 未绑定时静默丢弃（不抛异常）
- bind_event_bus 后 publish → consumer 端能拿到
- 队列满时丢老留新
"""

from __future__ import annotations

import asyncio

import pytest

from backend.core.event_bus import (
    EventBus,
    bind_event_bus,
    publish_event,
    reset_event_bus,
)


@pytest.mark.asyncio
async def test_publish_without_bind_is_silent():
    """未绑定 bus 时 publish 应该静默返回，不抛异常。"""

    # 无 try/except：只要不 raise 就算通过
    publish_event("vision.begin", {"n_series": 3})


@pytest.mark.asyncio
async def test_publish_after_bind_delivers_to_consumer():
    bus = EventBus(maxsize=16)
    token = bind_event_bus(bus)
    try:
        publish_event("vision.series.begin", {"idx": 1, "total": 3})
        publish_event("vision.series.done", {"idx": 1, "total": 3})
        publish_event("scribe.done", {"final_iteration": 2})

        # 三条事件按顺序抽出
        ev1 = await asyncio.wait_for(bus.get(), timeout=1.0)
        ev2 = await asyncio.wait_for(bus.get(), timeout=1.0)
        ev3 = await asyncio.wait_for(bus.get(), timeout=1.0)
        assert ev1["kind"] == "vision.series.begin"
        assert ev1["payload"]["idx"] == 1
        assert ev2["kind"] == "vision.series.done"
        assert ev3["kind"] == "scribe.done"
    finally:
        reset_event_bus(token)


@pytest.mark.asyncio
async def test_queue_full_drops_oldest():
    """队列满时应丢弃最老，保证 publish 不阻塞。"""

    bus = EventBus(maxsize=2)
    token = bind_event_bus(bus)
    try:
        publish_event("e1", {"i": 1})
        publish_event("e2", {"i": 2})
        publish_event("e3", {"i": 3})  # 应挤掉 e1
        publish_event("e4", {"i": 4})  # 应挤掉 e2

        got = []
        while True:
            try:
                ev = bus._q.get_nowait()  # type: ignore[attr-defined]
                got.append(ev["kind"])
            except asyncio.QueueEmpty:
                break

        assert got == ["e3", "e4"]
    finally:
        reset_event_bus(token)


@pytest.mark.asyncio
async def test_close_bus_stops_delivery():
    bus = EventBus()
    token = bind_event_bus(bus)
    try:
        bus.close()
        publish_event("after.close", {})
        # 队列应仍为空
        assert bus._q.empty()  # type: ignore[attr-defined]
        assert bus.closed
    finally:
        reset_event_bus(token)
