"""
backend.core.workflow
---------------------

LangGraph 状态机编排。对标 ARCHITECTURE.md §三：

    "系统基于有向无环图结合条件边的状态机运行"

以及 §2.2 外环回调：

    "Critique 发现'未考虑患者肝功能异常' -> 逆向回调给 RAG Query Agent
     -> RAG Agent 叠加'肝功能不全'标签重新检索
     -> 再次交由撰写 Agent 更新报告。"

拓扑
~~~~
::

                    ┌───────────────┐
                    │  orchestrator │  ── 数据缺失 ──> END
                    └──────┬────────┘
                           ▼
                    ┌───────────────┐
                    │   specialist  │  ── 抽取失败 ──> END
                    └──────┬────────┘
                           ▼
                    ┌───────────────┐
        ┌──────────►│   rag_query   │  ── RAG 挂了 ──> END
        │           └──────┬────────┘
        │                  ▼
        │           ┌───────────────┐
        │  ┌───────►│    scribe     │
        │  │        └──────┬────────┘
        │  │               ▼
        │  │        ┌───────────────┐
        │  │        │   critique    │  ── passed=True ──> END
        │  │        └──────┬────────┘  ── human review ──> END
        │  │               │
        │  │  reroute=rag_query
        │  │  add_tags→pending_query_tags
        │  └───────────────┤
        │                  │
        │      reroute=scribe (直连 scribe，不再检索)
        └──────────────────┘

核心不变量
~~~~~~~~~~
- **迭代硬上限**：Critique 内部对 ``get_max_critique_callbacks()`` 做拦截；
  外层 ``recursion_limit`` 作为最后一道保险丝。
- **状态字段 append 语义**：features / evidence / rag_queries /
  critique_feedback / errors 由 :mod:`state` 的 reducer 完成累积；
  workflow 层只负责路由决策，不修改数据。
- **观测点**：条件边路由函数在做出决定时会立即发日志，配合每个 Agent
  内部的 begin/done 日志，可以完整重放一次会话的路径。
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph

from backend.agents.critique_agent import critique_node
from backend.agents.exam_specialist_agent import exam_specialist_node
from backend.agents.history_specialist_agent import history_specialist_node
from backend.agents.lab_specialist_agent import lab_specialist_node
from backend.agents.orchestrator_agent import orchestrator_node
from backend.agents.rag_query_agent import rag_query_node
from backend.agents.scribe_agent import scribe_node
from backend.agents.specialist_agent import specialist_node
from backend.agents.vision_specialist_agent import vision_specialist_node
from backend.core.state import (
    CritiqueFeedback,
    PatientState,
    RawDataBundle,
    get_max_critique_callbacks,
    initial_state,
    snapshot,
)
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)


# 节点名与 Agent 的对应关系。集中在此，便于 workflow.py 单点维护。
NODE_ORCHESTRATOR = "orchestrator"
NODE_SPECIALIST = "specialist"                   # MONO 模式（旧）
NODE_HISTORY_SPECIALIST = "history_specialist"   # SPLIT 模式（新）
NODE_LAB_SPECIALIST = "lab_specialist"           # SPLIT 模式（新）
NODE_EXAM_SPECIALIST = "exam_specialist"         # SPLIT 模式（新）
NODE_VISION_SPECIALIST = "vision_specialist"
NODE_RAG_QUERY = "rag_query"
NODE_SCRIBE = "scribe"
NODE_CRITIQUE = "critique"


def _get_specialist_mode() -> str:
    """读取 SPECIALIST_MODE 环境变量。

    - ``split``（默认，2026-07-17 起）：4 agent 分工 —— history → fan-out
      [lab, exam, vision] → fan-in → rag_query
    - ``mono``：旧单 agent 路径 —— specialist → vision → rag_query
    """

    mode = (os.getenv("SPECIALIST_MODE") or "split").strip().lower()
    if mode not in ("split", "mono"):
        logger.warning(
            "workflow.SPECIALIST_MODE unknown, fallback to split",
            extra={"got": mode},
        )
        return "split"
    return mode

# LangGraph 递归深度上限。粗略估算最坏路径：
#   orchestrator(1) + specialist(1) + [rag_query + scribe + critique] * (max_callbacks+1)
# 再留出充足富余，防止死循环。给上限一个"安全垫"。
def _compute_default_recursion_limit(max_callbacks: int | None = None) -> int:
    if max_callbacks is None:
        max_callbacks = get_max_critique_callbacks()
    return 4 + 3 * (max_callbacks + 1) + 10


#: 兼容常量：进程启动瞬间的默认值；变更 env 后请优先使用
#: :func:`_compute_default_recursion_limit`。
DEFAULT_RECURSION_LIMIT: int = _compute_default_recursion_limit()


# ---------------------------------------------------------------------------
# 条件边路由
# ---------------------------------------------------------------------------
def _terminal_reasons(state: PatientState) -> Optional[str]:
    """若状态已进入终止条件，返回一个可读的原因字符串；否则 None。"""

    if state.get("human_review_needed"):
        return f"human_review_needed: {state.get('human_review_reason')}"
    status = state.get("status")
    if status in ("failed", "done", "needs_human"):
        return f"terminal_status={status}"
    return None


def _route_after_orchestrator(state: PatientState) -> str:
    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route orchestrator -> END",
            extra={"reason": reason},
        )
        return "end"
    logger.info("workflow.route orchestrator -> specialist")
    return "specialist"


def _route_after_specialist(state: PatientState) -> str:
    """Specialist 完成后 → VisionSpecialist（若有影像资产）→ RAG"""

    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route specialist -> END",
            extra={"reason": reason},
        )
        return "end"
    feature_count = len(state.get("features") or [])
    if feature_count == 0:
        logger.warning(
            "workflow.route specialist -> vision_specialist (with zero features)",
        )
    else:
        logger.info(
            "workflow.route specialist -> vision_specialist",
            extra={"feature_count": feature_count},
        )
    return "vision_specialist"


def _route_after_vision_specialist(state: PatientState) -> str:
    """VisionSpecialist 完成后 → RAG"""

    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route vision_specialist -> END",
            extra={"reason": reason},
        )
        return "end"
    feature_count = len(state.get("features") or [])
    logger.info(
        "workflow.route vision_specialist -> rag_query",
        extra={"feature_count": feature_count},
    )
    return "rag_query"


# ---------------------------------------------------------------------------
# SPLIT 模式路由（2026-07-17 会议）
# ---------------------------------------------------------------------------
def _route_after_history_split(state: PatientState) -> List[str]:
    """history_specialist 完成后 fan-out 到 lab / exam / vision 3 个并行 agent。

    ⚠ 返回 list 触发 LangGraph fan-out（同一 super-step 里 3 个 node 并发）；
    3 个 agent 在下一 super-step 汇入 rag_query（barrier）。
    """

    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route history_specialist -> END",
            extra={"reason": reason},
        )
        return ["end"]
    logger.info(
        "workflow.route history_specialist -> [lab, exam, vision] (fan-out)",
        extra={
            "patient_context_chars": len(state.get("patient_context") or ""),
            "features_so_far": len(state.get("features") or []),
        },
    )
    return ["lab_specialist", "exam_specialist", "vision_specialist"]


def _route_after_lab_specialist(state: PatientState) -> str:
    """SPLIT 模式：lab_specialist 完成 → rag_query（fan-in barrier）。"""

    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning("workflow.route lab_specialist -> END", extra={"reason": reason})
        return "end"
    return "rag_query"


def _route_after_exam_specialist(state: PatientState) -> str:
    """SPLIT 模式：exam_specialist 完成 → rag_query（fan-in barrier）。"""

    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning("workflow.route exam_specialist -> END", extra={"reason": reason})
        return "end"
    return "rag_query"


def _route_after_rag_query(state: PatientState) -> str:
    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route rag_query -> END",
            extra={"reason": reason},
        )
        return "end"
    evidence_count = len(state.get("evidence") or [])
    if evidence_count == 0:
        # RAG 没查到；仍进 scribe，让 scribe 尝试生成"证据缺失"型报告，
        # Critique 会将其判定为不合格并转人工。
        logger.warning(
            "workflow.route rag_query -> scribe (zero evidence)",
        )
    else:
        logger.info(
            "workflow.route rag_query -> scribe",
            extra={"evidence_count": evidence_count},
        )
    return "scribe"


def _route_after_scribe(state: PatientState) -> str:
    reason = _terminal_reasons(state)
    if reason is not None:
        logger.warning(
            "workflow.route scribe -> END",
            extra={"reason": reason},
        )
        return "end"
    logger.info(
        "workflow.route scribe -> critique",
        extra={"scribe_iterations": state.get("scribe_iterations")},
    )
    return "critique"


def _route_after_critique(state: PatientState) -> str:
    """核心分流：外环回调、通过、或人机协同。"""

    if state.get("human_review_needed"):
        logger.warning(
            "workflow.route critique -> END (human_review)",
            extra={"reason": state.get("human_review_reason")},
        )
        return "end"

    feedbacks = state.get("critique_feedback") or []
    if not feedbacks:
        # 理论上不应发生：Critique 一定会 append 一条 feedback。
        logger.error("workflow.route critique -> END (no feedback recorded)")
        return "end"

    last = feedbacks[-1]
    if not isinstance(last, CritiqueFeedback):
        logger.error(
            "workflow.route critique feedback wrong type",
            extra={"got_type": type(last).__name__},
        )
        return "end"

    if last.passed:
        logger.info(
            "workflow.route critique -> END (passed)",
            extra={"iteration": last.critique_iteration},
        )
        return "end"

    if last.reroute_to == "rag_query":
        logger.info(
            "workflow.route critique -> rag_query (callback)",
            extra={
                "iteration": last.critique_iteration,
                "add_tags": last.add_tags,
                "n_issues": len(last.issues),
            },
        )
        return "rag_query"
    if last.reroute_to == "scribe":
        logger.info(
            "workflow.route critique -> scribe (rewrite)",
            extra={
                "iteration": last.critique_iteration,
                "n_issues": len(last.issues),
                "n_invalid_citations": len(last.invalid_citations),
            },
        )
        return "scribe"

    # passed=False 且未指定 reroute：交由人工兜底
    logger.warning(
        "workflow.route critique -> END (failed without reroute)",
        extra={"iteration": last.critique_iteration},
    )
    return "end"


# ---------------------------------------------------------------------------
# 图构造
# ---------------------------------------------------------------------------
def build_workflow(
    *,
    checkpointer: Optional[BaseCheckpointSaver] = None,
):
    """构造 LangGraph 状态机并返回已编译的 graph。

    根据环境变量 ``SPECIALIST_MODE`` 分派两种拓扑：

    - ``split``（默认）：orchestrator → history_specialist →
      [lab_specialist, exam_specialist, vision_specialist] (fan-out) →
      rag_query (barrier fan-in) → scribe → critique
    - ``mono``（回滚用）：orchestrator → specialist → vision_specialist →
      rag_query → scribe → critique

    Parameters
    ----------
    checkpointer:
        可选的持久化 saver。传入即可实现挂起/续跑。
    """

    mode = _get_specialist_mode()
    logger.info(
        "workflow.build begin",
        extra={
            "checkpointer": type(checkpointer).__name__ if checkpointer else None,
            "max_critique_callbacks": get_max_critique_callbacks(),
            "specialist_mode": mode,
        },
    )

    graph = StateGraph(PatientState)
    graph.add_node(NODE_ORCHESTRATOR, orchestrator_node)
    graph.add_node(NODE_VISION_SPECIALIST, vision_specialist_node)
    graph.add_node(NODE_RAG_QUERY, rag_query_node)
    graph.add_node(NODE_SCRIBE, scribe_node)
    graph.add_node(NODE_CRITIQUE, critique_node)
    graph.set_entry_point(NODE_ORCHESTRATOR)

    if mode == "split":
        graph.add_node(NODE_HISTORY_SPECIALIST, history_specialist_node)
        graph.add_node(NODE_LAB_SPECIALIST, lab_specialist_node)
        graph.add_node(NODE_EXAM_SPECIALIST, exam_specialist_node)

        # orchestrator → history_specialist
        graph.add_conditional_edges(
            NODE_ORCHESTRATOR,
            _route_after_orchestrator,
            {"specialist": NODE_HISTORY_SPECIALIST, "end": END},
        )
        # history → fan-out [lab, exam, vision]
        graph.add_conditional_edges(
            NODE_HISTORY_SPECIALIST,
            _route_after_history_split,
            {
                "lab_specialist": NODE_LAB_SPECIALIST,
                "exam_specialist": NODE_EXAM_SPECIALIST,
                "vision_specialist": NODE_VISION_SPECIALIST,
                "end": END,
            },
        )
        # lab / exam / vision → rag_query (LangGraph barrier: 3 者都完成后 rag 执行一次)
        graph.add_conditional_edges(
            NODE_LAB_SPECIALIST,
            _route_after_lab_specialist,
            {"rag_query": NODE_RAG_QUERY, "end": END},
        )
        graph.add_conditional_edges(
            NODE_EXAM_SPECIALIST,
            _route_after_exam_specialist,
            {"rag_query": NODE_RAG_QUERY, "end": END},
        )
        graph.add_conditional_edges(
            NODE_VISION_SPECIALIST,
            _route_after_vision_specialist,
            {"rag_query": NODE_RAG_QUERY, "end": END},
        )
    else:
        # MONO 回滚路径（保留旧行为）
        graph.add_node(NODE_SPECIALIST, specialist_node)
        graph.add_conditional_edges(
            NODE_ORCHESTRATOR,
            _route_after_orchestrator,
            {"specialist": NODE_SPECIALIST, "end": END},
        )
        graph.add_conditional_edges(
            NODE_SPECIALIST,
            _route_after_specialist,
            {"vision_specialist": NODE_VISION_SPECIALIST, "end": END},
        )
        graph.add_conditional_edges(
            NODE_VISION_SPECIALIST,
            _route_after_vision_specialist,
            {"rag_query": NODE_RAG_QUERY, "end": END},
        )

    # rag_query → scribe → critique（两种模式共用）
    graph.add_conditional_edges(
        NODE_RAG_QUERY,
        _route_after_rag_query,
        {"scribe": NODE_SCRIBE, "end": END},
    )
    graph.add_conditional_edges(
        NODE_SCRIBE,
        _route_after_scribe,
        {"critique": NODE_CRITIQUE, "end": END},
    )
    graph.add_conditional_edges(
        NODE_CRITIQUE,
        _route_after_critique,
        {
            "rag_query": NODE_RAG_QUERY,
            "scribe": NODE_SCRIBE,
            "end": END,
        },
    )

    compiled = graph.compile(checkpointer=checkpointer)
    logger.info("workflow.build done", extra={"specialist_mode": mode})
    return compiled


# ---------------------------------------------------------------------------
# 运行入口
# ---------------------------------------------------------------------------
def _make_config(
    *,
    trace_id: str,
    recursion_limit: int,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """组装 LangGraph 运行时 config，含 checkpoint thread_id 与递归上限。"""

    cfg: Dict[str, Any] = {
        "configurable": {"thread_id": trace_id},
        "recursion_limit": recursion_limit,
    }
    if extra:
        cfg.update(extra)
    return cfg


async def run_workflow(
    *,
    patient_id: str,
    raw_data: RawDataBundle,
    trace_id: str,
    compiled_graph,
    recursion_limit: int = DEFAULT_RECURSION_LIMIT,
    extra_config: Optional[Dict[str, Any]] = None,
) -> PatientState:
    """一次性阻塞执行整个状态机，返回终态 :class:`PatientState`。

    适用于非流式的批量场景（例如离线复盘 / 单元测试）。
    """

    state = initial_state(
        patient_id=patient_id,
        raw_data=raw_data,
        trace_id=trace_id,
    )
    config = _make_config(
        trace_id=trace_id,
        recursion_limit=recursion_limit,
        extra=extra_config,
    )

    token = bind_context(trace_id=trace_id, patient_id=patient_id)
    try:
        logger.info(
            "workflow.run begin",
            extra={
                "recursion_limit": recursion_limit,
                "n_xml": len(raw_data.xml_documents),
                "n_dicom": len(raw_data.dicom_series),
                "n_ecg": len(raw_data.ecg_records),
            },
        )
        final_state = await compiled_graph.ainvoke(state, config=config)
        logger.info(
            "workflow.run done",
            extra={
                "final_status": final_state.get("status"),
                "human_review_needed": final_state.get("human_review_needed"),
                "scribe_iterations": final_state.get("scribe_iterations"),
                "critique_iterations": final_state.get("critique_iterations"),
                "fallback_level_max": final_state.get("fallback_level_max"),
                "n_features": len(final_state.get("features") or []),
                "n_evidence": len(final_state.get("evidence") or []),
                "n_errors": len(final_state.get("errors") or []),
            },
        )
        return final_state
    except Exception:
        logger.exception("workflow.run failed")
        raise
    finally:
        reset_context(token)


async def stream_workflow(
    *,
    patient_id: str,
    raw_data: RawDataBundle,
    trace_id: str,
    compiled_graph,
    recursion_limit: int = DEFAULT_RECURSION_LIMIT,
    extra_config: Optional[Dict[str, Any]] = None,
):
    """流式执行：按节点粒度 yield 状态增量，供 SSE 前端消费。

    Yields
    ------
    tuple[str, dict]:
        ``(node_name, partial_state_snapshot)``；``__end__`` 事件由 LangGraph
        自身发出，此处一并透传。
    """

    state = initial_state(
        patient_id=patient_id,
        raw_data=raw_data,
        trace_id=trace_id,
    )
    config = _make_config(
        trace_id=trace_id,
        recursion_limit=recursion_limit,
        extra=extra_config,
    )

    token = bind_context(trace_id=trace_id, patient_id=patient_id)
    try:
        logger.info("workflow.stream begin", extra={"recursion_limit": recursion_limit})
        async for update in compiled_graph.astream(
            state, config=config, stream_mode="updates"
        ):
            # LangGraph update 形如 {node_name: partial_state_dict}
            for node_name, node_delta in update.items():
                logger.info(
                    "workflow.stream chunk",
                    extra={
                        "node": node_name,
                        "delta_keys": list(node_delta.keys()) if isinstance(node_delta, dict) else None,
                    },
                )
                yield node_name, node_delta
        logger.info("workflow.stream done")
    except Exception:
        logger.exception("workflow.stream failed")
        raise
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 诊断辅助：打印终态摘要
# ---------------------------------------------------------------------------
def summarize_final_state(state: PatientState) -> Dict[str, Any]:
    """把终态压成一份可日志/审计的紧凑字典（不含 raw_data 明细）。"""

    snap = snapshot(state, include_raw=False)
    # 只保留关键指标
    keys = (
        "trace_id",
        "patient_id",
        "status",
        "scribe_iterations",
        "critique_iterations",
        "fallback_level_max",
        "human_review_needed",
        "human_review_reason",
        "raw_data_summary",
    )
    result = {k: snap.get(k) for k in keys}
    result["n_features"] = len(snap.get("features") or [])
    result["n_evidence"] = len(snap.get("evidence") or [])
    result["n_rag_queries"] = len(snap.get("rag_queries") or [])
    result["n_critique_feedback"] = len(snap.get("critique_feedback") or [])
    result["n_errors"] = len(snap.get("errors") or [])
    return result


__all__ = [
    "build_workflow",
    "run_workflow",
    "stream_workflow",
    "summarize_final_state",
    "DEFAULT_RECURSION_LIMIT",
    "NODE_ORCHESTRATOR",
    "NODE_SPECIALIST",
    "NODE_HISTORY_SPECIALIST",
    "NODE_LAB_SPECIALIST",
    "NODE_EXAM_SPECIALIST",
    "NODE_VISION_SPECIALIST",
    "NODE_RAG_QUERY",
    "NODE_SCRIBE",
    "NODE_CRITIQUE",
]
