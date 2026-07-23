"""
backend.core.progress_tracker
-----------------------------

**跨请求的全局进度追踪**。让前端可以每 1-2 秒调 ``POST /api/diagnosis/
batch-status`` 一次性拿多个 case 的最新进度，而不用每例开一个 SSE 长
连接（浏览器同域 HTTP/1.1 最多 6 slot，SSE 长时间占用会挤压其他 API）。

设计
~~~~
- **内存字典**：``_PROGRESS: Dict[case_id, CaseProgress]``；单进程 asyncio
  单线程访问天然安全，不需要 Lock
- **单调递增**：progress_pct 只增不减，避免刷新时倒退
- **事件 → 中文短语 + 百分比**：与前端 ``estimateSseProgress`` 权重表
  完全对齐，用户在 SSE 单例和批量轮询两种模式看到的措辞一致
- **自动清理**：case 完成 30 分钟后自动 evict，避免内存无限增长
- **不与 EventBus 冲突**：EventBus 是 per-request ContextVar 隔离（供单例
  SSE 用）；本模块是全局字典（供批量轮询用）。两者并行不干扰。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.utils.logger import get_context, get_logger

logger = get_logger("progress_tracker")

# 30 分钟后完成的 case 从内存清掉
_EVICT_AFTER_SEC = 30 * 60


@dataclass
class CaseProgress:
    case_id: str
    stage: str = "pending"            # pending | running | done | failed
    event_name: str = ""              # 最近一个 SSE 事件名（供 debug）
    sub_status: str = "排队中…"       # 前端可读中文
    progress_pct: int = 0             # 0-100（单调递增）
    updated_at: str = ""              # ISO 8601 utc
    started_at: float = field(default_factory=time.time)
    error: Optional[str] = None


_PROGRESS: Dict[str, CaseProgress] = {}


def _fmt(event_name: str, payload: Dict[str, Any]) -> tuple[Optional[str], Optional[int]]:
    """事件 → (中文短语, 百分比 int)；与前端 estimateSseProgress 对齐。"""

    p = payload or {}
    idx = p.get("idx")
    total = p.get("total")

    if event_name == "workflow.begin":          return "工作流启动…", 1
    if event_name == "orchestrator.begin":      return "整理原始数据…", 3
    if event_name == "orchestrator.dicom.begin":
        return f"影像转码开始（{p.get('n_series_pending', 0)} 个 series）", 5
    if event_name == "orchestrator.dicom.src.begin":
        pct = int(5 + max(0, (idx or 0) - 0.5) / max(1, total or 1) * 25)
        return f"影像转码 {idx}/{total} · {p.get('label', '')}", pct
    if event_name == "orchestrator.dicom.src.done":
        pct = int(5 + (idx or 0) / max(1, total or 1) * 25)
        return f"影像转码 {idx}/{total} 完成", pct
    if event_name == "orchestrator.dicom.done":
        return f"影像转码完成（图 {p.get('n_images_total', 0)}·视频 {p.get('n_videos_total', 0)}）", 30
    if event_name == "orchestrator.ecg.begin":
        return f"心电波形渲染开始（{p.get('n_pending', 0)} 条）", 31
    if event_name == "orchestrator.ecg.rec.begin":
        return f"心电渲染 {idx}/{total} 中…", 32
    if event_name == "orchestrator.ecg.rec.done":
        return f"心电渲染 {idx}/{total} 完成", 33
    if event_name == "orchestrator.ecg.done":   return "心电波形渲染完成", 34
    if event_name == "orchestrator.done":       return "原始数据已整理", 35

    if event_name == "specialist.begin":        return "专家智能体分析中…", 36
    if event_name == "specialist.done":
        return f"专家智能体完成（{p.get('feature_count', 0)} 项特征）", 45

    if event_name == "vision.begin":            return f"影像判读开始（{p.get('n_series', 0)} 个 series）", 46
    if event_name == "vision.series.begin":
        pct = int(46 + max(0, (idx or 0) - 0.5) / max(1, total or 1) * 15)
        return f"影像判读 {(idx or 0)+1}/{total} 中…", pct
    if event_name == "vision.series.done":
        pct = int(46 + ((idx or 0) + 1) / max(1, total or 1) * 15)
        return f"影像判读 {(idx or 0)+1}/{total} 完成", pct
    if event_name == "vision.ecg.begin":        return f"心电图判读 {(idx or 0)+1}/{total} 中…", 60
    if event_name == "vision.ecg.done":         return f"心电图判读 {(idx or 0)+1}/{total} 完成", 61
    if event_name == "vision.done":             return "影像判读完成", 62

    # RAG 关闭时节点不发 rag.*；若仍收到带 skipped 的事件也不展示 RAG 字样。
    if event_name == "rag.begin":
        if p.get("skipped"):
            return None, None
        return "RAG 检索证据…", 63
    if event_name == "rag.done":
        if p.get("skipped"):
            return None, None
        return f"RAG 检索完成（命中 {p.get('hit_count', 0)}）", 65

    # RAG 跳过后 / 进入撰写前的过渡文案（无「RAG」字样）
    if event_name == "plan.prepare":
        return "开始撰写方案…", 65

    if event_name == "scribe.iter.begin":
        it = p.get("iteration", 1); mx = p.get("max", 3)
        pct = int(65 + (it - 1) / max(1, mx) * 20)
        return f"方案撰写 第 {it}/{mx} 次…", pct
    if event_name == "scribe.done":             return f"方案撰写完成（共 {p.get('final_iteration', 1)} 次）", 88

    if event_name == "critique.iter.begin":     return f"质控审查 第 {p.get('iteration', 1)}/{p.get('max', '?')} 次…", 90
    if event_name == "critique.iter.done":
        passed = p.get("passed", False)
        if passed: return "质控通过", 95
        return (f"质控回改 → {p.get('reroute_to')}" if p.get("reroute_to")
                else "质控提示（已合入）"), 95

    if event_name == "workflow.done":           return "完成", 100
    if event_name == "workflow.error":          return f"失败：{p.get('message', 'unknown')}", None

    return None, None


def start_case(case_id: str) -> None:
    """在 generate_plan_for_case 入口调用，初始化一条 running 记录。"""

    if not case_id:
        return
    _evict_stale()
    _PROGRESS[case_id] = CaseProgress(
        case_id=case_id, stage="running",
        sub_status="排队中…", progress_pct=1,
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


def record_event(case_id: Optional[str], event_name: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """workflow agent 里 publish_event 时同时调这个。case_id 为 None 则
    从 log context 里拿（bind_context(case_id=...) 已铺遍所有 agent）。"""

    if not case_id:
        case_id = get_context().get("case_id") or ""
    if not case_id:
        return  # 单例测试等场景无 case_id 就跳过
    p = _PROGRESS.get(case_id)
    if p is None:
        p = CaseProgress(case_id=case_id, stage="running")
        _PROGRESS[case_id] = p
    sub, pct = _fmt(event_name, payload or {})
    p.event_name = event_name
    p.updated_at = datetime.now(timezone.utc).isoformat()
    if sub:
        p.sub_status = sub
    if pct is not None:
        # 单调递增
        p.progress_pct = max(p.progress_pct, min(100, pct))


def mark_done(case_id: str, *, human_review_needed: bool = False) -> None:
    p = _PROGRESS.get(case_id)
    if p is None:
        return
    p.stage = "done"
    p.progress_pct = 100
    p.sub_status = "完成（需人工复核）" if human_review_needed else "完成"
    p.updated_at = datetime.now(timezone.utc).isoformat()


def mark_failed(case_id: str, error: str) -> None:
    p = _PROGRESS.get(case_id)
    if p is None:
        p = CaseProgress(case_id=case_id)
        _PROGRESS[case_id] = p
    p.stage = "failed"
    p.error = error
    p.sub_status = f"失败：{error[:80]}"
    p.updated_at = datetime.now(timezone.utc).isoformat()


def get_many(case_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """给 batch-status endpoint 用：一次拿一堆 case 的当前进度。"""

    out: Dict[str, Dict[str, Any]] = {}
    for cid in case_ids:
        p = _PROGRESS.get(cid)
        if not p:
            continue
        out[cid] = {
            "stage": p.stage,
            "sub_status": p.sub_status,
            "progress_pct": p.progress_pct,
            "event_name": p.event_name,
            "updated_at": p.updated_at,
            "error": p.error,
        }
    return out


def _evict_stale() -> None:
    """把完成/失败超 30 分钟的记录清掉，控制内存。"""

    now = time.time()
    to_del = [cid for cid, p in _PROGRESS.items()
              if p.stage in ("done", "failed") and (now - p.started_at) > _EVICT_AFTER_SEC]
    for cid in to_del:
        _PROGRESS.pop(cid, None)


def clear_all() -> None:
    """仅测试用。"""

    _PROGRESS.clear()


__all__ = [
    "CaseProgress", "start_case", "record_event",
    "mark_done", "mark_failed", "get_many", "clear_all",
]
