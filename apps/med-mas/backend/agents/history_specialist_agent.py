"""
backend.agents.history_specialist_agent
---------------------------------------

**SPLIT 模式** 流水线的第 1 个 agent：只分析病史/文书类原始数据。

输出：
- ``features``（source=history）
- ``per_source_narrative.history``
- ``patient_context``（供下游 lab / exam / vision 3 个 agent 参考）
"""

from __future__ import annotations

from typing import Any, Dict

from backend.agents._specialist_common import (
    build_history_summary,
    extract_per_source_narrative_raw,
    make_fail,
    parse_features,
    utcnow_iso,
)
from backend.core.event_bus import publish_event
from backend.core.state import (
    PatientState,
    RawDataBundle,
    escalate_fallback,
    make_error,
)
from backend.parsers.source_narrative import (
    assemble_per_source_narrative,
    build_report_catalog,
    format_catalog_for_prompt,
)
from backend.prompts.history_specialist_prompt import (
    JSON_SCHEMA_HISTORY_SPECIALIST,
    REGEX_FALLBACKS_HISTORY_SPECIALIST,
    build_history_specialist_messages,
)
from backend.utils.llm_client import get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "history_specialist"


async def history_specialist_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：只分析病史，输出病史 features + narrative + patient_context。"""

    token = bind_context(
        node=NODE_NAME,
        agent=NODE_NAME,
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        raw_data = state.get("raw_data")
        patient_id = state.get("patient_id") or "unknown"

        logger.info("history_specialist.begin", extra={
            "has_raw_data": raw_data is not None,
            "n_xml": len(raw_data.xml_documents) if isinstance(raw_data, RawDataBundle) else 0,
        })
        publish_event("history_specialist.begin", {})

        if not isinstance(raw_data, RawDataBundle):
            logger.error("history_specialist.raw_data invalid")
            return make_fail(
                NODE_NAME,
                reason="history_specialist: raw_data invalid",
                error=make_error(
                    where=NODE_NAME,
                    kind="RawDataInvalid",
                    message="raw_data is not RawDataBundle",
                    severity="critical",
                ),
            )

        # 构造病史类 raw_summary（不含 lab/exam/imaging）
        raw_summary = build_history_summary(raw_data)
        # 白名单只暴露 history 字段（供 prompt 参考格式）
        catalog = build_report_catalog(raw_data)
        catalog_block = format_catalog_for_prompt({
            "history": catalog.get("history") or [],
            "lab": [],
            "exam": [],
            "imaging": [],
        })

        # 调 LLM
        client = await get_llm_client()
        messages = build_history_specialist_messages(
            patient_id=patient_id,
            raw_summary=raw_summary,
            catalog_block=catalog_block,
        )
        response = await client.chat_json(
            messages=messages,
            regex_fallbacks=REGEX_FALLBACKS_HISTORY_SPECIALIST,
            json_schema=JSON_SCHEMA_HISTORY_SPECIALIST,
            purpose="history_specialist_extract",
        )
        features, parse_errors = parse_features(
            response, node_name=NODE_NAME, expected_source="history",
        )

        # 抽 patient_context 和 narrative
        data = response.data or {}
        patient_context = ""
        if isinstance(data, dict):
            pc = data.get("patient_context")
            if isinstance(pc, str) and pc.strip():
                patient_context = pc.strip()
            else:
                # regex 兜底
                pc_regex = data.get("patient_context")  # 已经取过；无需二次
        if not patient_context and isinstance(data, dict):
            # regex_fallbacks 里的 patient_context 会被 chat_json 塞到 data 顶层
            pc2 = data.get("patient_context")
            if isinstance(pc2, str) and pc2.strip():
                patient_context = pc2.strip()

        per_source_raw = extract_per_source_narrative_raw(response)
        per_source = assemble_per_source_narrative(per_source_raw, catalog)
        # 只保留 history 段（其他段不由本 agent 负责，避免 reducer 洗掉别 agent 的输出）
        per_source_history_only = {"history": per_source.get("history", "")}

        current_max_fallback = state.get("fallback_level_max", "json")
        new_max_fallback = escalate_fallback(current_max_fallback, response.fallback_level)

        logger.info("history_specialist.done", extra={
            "feature_count": len(features),
            "llm_attempts": response.attempts,
            "llm_latency_ms": response.latency_ms,
            "fallback_level": response.fallback_level,
            "patient_context_chars": len(patient_context),
            "history_narr_chars": len(per_source_history_only.get("history") or ""),
        })
        publish_event("history_specialist.done", {
            "feature_count": len(features),
            "patient_context_chars": len(patient_context),
        })

        partial: Dict[str, Any] = {
            "status": "features_extracted",
            "updated_at": utcnow_iso(),
            "features": features,
            "per_source_narrative": per_source_history_only,
            "patient_context": patient_context or "（病史 agent 未提供）",
            "fallback_level_max": new_max_fallback,
        }
        if parse_errors:
            partial["errors"] = parse_errors
        return partial
    finally:
        reset_context(token)


__all__ = ["history_specialist_node", "NODE_NAME"]
