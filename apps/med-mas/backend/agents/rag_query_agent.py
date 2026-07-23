"""
backend.agents.rag_query_agent
------------------------------

RAG Query Agent（知识检索智能体）。对标 ARCHITECTURE.md §三：

    "将患者特征画像转化为规范的查询向量，调用 UltraRAG 获取核心指南、
     补充证据（A1/A2级文档）。严格解析 RAG 返回的 evidence_id 与
     retrieval_blocked 字段。"

以及 §2.2 外环回调：

    "Critique 发现'未考虑患者肝功能异常' -> 逆向回调给 RAG Query Agent
     -> RAG Agent 叠加'肝功能不全'标签重新检索"

节点职责
~~~~~~~~
1. 从 :attr:`PatientState.features` 组装规范查询文本与主要标签。
2. 合并 :attr:`PatientState.pending_query_tags`（由 Critique 回调塞入）
   到本次检索标签中，随后清空该字段。
3. 调用 :class:`RAGClient.retrieve`，把返回的 evidence append 到 State。
4. 若任何一条 evidence 命中阻断，置 ``retrieval_blocked=True``。

铁律
~~~~
- 所有 RAG 调用走 :func:`get_rag_client`；禁止直接 httpx。
- 不引入 LLM；本节点仅负责检索。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from backend.core.config import get_settings
from backend.core.event_bus import publish_event
from backend.prompts.registry import get_prompt, register_default
from backend.core.state import (
    ClinicalFeature,
    PatientState,
    RAGQuery,
    make_error,
)
from backend.utils.logger import bind_context, get_logger, reset_context
from backend.utils.rag_client import RAGError, get_rag_client

logger = get_logger(__name__)

NODE_NAME = "rag_query"

# 单次查询文本最大长度（字符），防止 RAG 侧超长。
_QUERY_MAX_CHARS = 2000
# 参与查询组装的最大特征条数（按严重度优先）。
_FEATURE_LIMIT = 30


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 节点入口
# ---------------------------------------------------------------------------
async def rag_query_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：根据特征画像检索证据。"""

    token = bind_context(
        node=NODE_NAME,
        agent="rag_query_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        features: Sequence[ClinicalFeature] = state.get("features") or []
        pending_tags: List[str] = list(state.get("pending_query_tags") or [])
        triggered_by = "critique_callback" if pending_tags else "rag_query_agent"

        # RAG 总开关关闭：不访问外部服务，也不发 rag.* 进度事件（前端按
        # RAG_ENABLED 隐藏「RAG 检索」相关字样）；空证据继续后续 scribe。
        if not get_settings().rag.enabled:
            logger.info(
                "rag_query.skipped",
                extra={
                    "reason": "RAG_ENABLED=false",
                    "triggered_by": triggered_by,
                    "feature_count": len(features),
                    "pending_tags": pending_tags,
                },
            )
            # 无 RAG 字样的过渡进度，避免前端停在「影像判读完成」
            publish_event("plan.prepare", {"reason": "rag_disabled"})
            return {
                "status": "evidence_ready",
                "updated_at": _utcnow_iso(),
                "pending_query_tags": [],
                # evidence 用 operator.add；不传则保持专科侧已有列表（通常为空）
            }

        # 下面才是真实检索路径；关闭时已 return，不会发 rag.* 事件。
        # （保留注释便于对照 progress_tracker / 前端事件表）

        logger.info(
            "rag_query.begin",
            extra={
                "feature_count": len(features),
                "pending_tags": pending_tags,
                "triggered_by": triggered_by,
            },
        )
        publish_event("rag.begin", {
            "feature_count": len(features),
            "pending_tags": pending_tags,
            "triggered_by": triggered_by,
        })

        if not features and not pending_tags:
            logger.warning("rag_query.no features and no pending tags; skip retrieval")
            return {
                "status": "evidence_ready",
                "updated_at": _utcnow_iso(),
                "pending_query_tags": [],
                "errors": [
                    make_error(
                        where=NODE_NAME,
                        kind="NoQuerySource",
                        message="no features and no pending tags to build query",
                        severity="warn",
                    )
                ],
            }

        query_text, feature_tags = _build_query(features)
        tags = _dedup_preserve_order([*feature_tags, *pending_tags])

        query_id = "q_" + uuid.uuid4().hex[:8]
        rag_query_record = RAGQuery(
            query_id=query_id,
            query_text=query_text,
            tags=tags,
            top_k=get_settings().rag.top_k,
            triggered_by=triggered_by,
        )

        logger.info(
            "rag_query.query built",
            extra={
                "query_id": query_id,
                "query_chars": len(query_text),
                "tags": tags,
                "top_k": rag_query_record.top_k,
            },
        )

        rag_client = await get_rag_client()
        try:
            result = await rag_client.retrieve(
                query_text=query_text,
                tags=tags,
                query_id=query_id,
                purpose="initial_search" if triggered_by == "rag_query_agent"
                else "critique_callback",
            )
        except RAGError as exc:
            logger.exception(
                "rag_query.retrieve failed",
                extra={"exc_type": type(exc).__name__},
            )
            return {
                "status": "failed",
                "updated_at": _utcnow_iso(),
                "human_review_needed": True,
                "human_review_reason": f"rag_query: RAG unavailable ({type(exc).__name__})",
                "rag_queries": [rag_query_record],
                "pending_query_tags": [],
                "errors": [
                    make_error(
                        where=NODE_NAME,
                        kind=type(exc).__name__,
                        message=str(exc)[:400],
                        severity="critical",
                    )
                ],
            }

        # ---- 组装 partial state 更新 ------------------------------------
        current_blocked = bool(state.get("retrieval_blocked", False))
        merged_blocked = current_blocked or result.retrieval_blocked

        logger.info(
            "rag_query.done",
            extra={
                "hit_count": result.hit_count,
                "dropped": result.dropped,
                "blocked_count": result.blocked_count,
                "any_blocked": result.retrieval_blocked,
                "merged_blocked": merged_blocked,
                "attempts": result.attempts,
                "latency_ms": result.latency_ms,
            },
        )
        publish_event("rag.done", {
            "hit_count": result.hit_count,
            "blocked_count": result.blocked_count,
            "any_blocked": bool(result.retrieval_blocked),
        })

        partial: Dict[str, Any] = {
            "status": "evidence_ready",
            "updated_at": _utcnow_iso(),
            "rag_queries": [rag_query_record],
            "evidence": result.items,
            "retrieval_blocked": merged_blocked,
            # 消费 pending_query_tags：无论成功与否都清空，避免下次误触发。
            "pending_query_tags": [],
        }

        # 命中数过低时，写一条 warn 让 Critique 决定是否升级到 human review。
        if result.hit_count == 0:
            partial["errors"] = [
                make_error(
                    where=NODE_NAME,
                    kind="ZeroEvidence",
                    message="RAG returned zero valid evidence items",
                    severity="warn",
                    context={"query_id": query_id, "tags": tags},
                )
            ]
        elif result.dropped > 0:
            partial.setdefault("errors", []).append(
                make_error(
                    where=NODE_NAME,
                    kind="EvidenceItemsDropped",
                    message=f"{result.dropped} items dropped due to missing/invalid evidence_id",
                    severity="warn",
                    context={"query_id": query_id, "dropped": result.dropped},
                )
            )

        return partial
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 帮助函数
# ---------------------------------------------------------------------------
_SEVERITY_RANK = {"severe": 3, "moderate": 2, "mild": 1, None: 0}
_ABN_RANK = {"critical": 3, "high": 2, "low": 2, "abnormal": 1, "unknown": 0, "normal": -1}


def _feature_priority(f: ClinicalFeature) -> int:
    """把 abnormality + severity 汇总为一个可比较的优先级。"""

    return _ABN_RANK.get(f.abnormality, 0) * 4 + _SEVERITY_RANK.get(f.severity, 0)


def _build_query(features: Sequence[ClinicalFeature]) -> tuple[str, List[str]]:
    """把最严重的若干特征拼装成一段可读查询文本，并返回 tag 集合。"""

    ranked = sorted(features, key=_feature_priority, reverse=True)[:_FEATURE_LIMIT]

    lines: List[str] = []
    tags_set: Dict[str, None] = {}  # 用 dict 保序去重

    for f in ranked:
        # 组一条紧凑的自然语言描述
        value_part = ""
        if f.value:
            value_part = f" 值={f.value}{f.unit or ''}"
        ref_part = f"，参考范围={f.reference_range}" if f.reference_range else ""
        severity_part = f"，严重度={f.severity}" if f.severity else ""
        lines.append(
            f"- [{f.specialty}/{f.source}] {f.name}: 异常方向={f.abnormality}"
            f"{severity_part}{value_part}{ref_part}"
        )
        tags_set[f.specialty] = None
        # 把指标名本身作为 tag 也加入，便于 embedding 侧命中
        tags_set[f.name] = None

    header = get_prompt("RAG_QUERY_HEADER", _DEFAULT_RAG_QUERY_HEADER)
    text = header + "\n".join(lines)
    if len(text) > _QUERY_MAX_CHARS:
        logger.warning(
            "rag_query.query truncated",
            extra={"original_chars": len(text), "kept_chars": _QUERY_MAX_CHARS},
        )
        text = text[:_QUERY_MAX_CHARS]
    return text, list(tags_set.keys())


def _dedup_preserve_order(items: Sequence[str]) -> List[str]:
    seen: Dict[str, None] = {}
    for it in items:
        if not it:
            continue
        seen.setdefault(it.strip(), None)
    return list(seen.keys())


__all__ = ["rag_query_node", "NODE_NAME"]

# 默认 RAG 查询前缀（发给 UltraRAG 之前拼在特征清单前面）
_DEFAULT_RAG_QUERY_HEADER = (
    "以下为患者的异常临床特征，请检索最相关的诊疗指南与循证依据：\n"
)

register_default(
    "RAG_QUERY_HEADER",
    _DEFAULT_RAG_QUERY_HEADER,
    category="rag",
    agent_node="rag",
    display_name="知识检索 · 检索前缀",
    description=(
        "**这段文字做什么**：拼在患者异常指标清单前面，告诉知识库（RAG）"
        "要根据这些特征帮我们找相关的诊疗指南。\n\n"
        "**修改后会有什么变化**：\n"
        "- 换措辞可能让检索到的指南片段更贴近某个方向（例如强调"
        "\"心血管紧急处理\"或\"术前评估\"）\n"
        "- 完全空着或改成无关文字，检索质量会明显下降\n\n"
        "**注意**：修改后 **不要删掉末尾的换行符**（\\n），否则清单会挤在同一行。"
    ),
)
