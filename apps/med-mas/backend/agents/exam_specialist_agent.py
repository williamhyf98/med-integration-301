"""
backend.agents.exam_specialist_agent
------------------------------------

**SPLIT 模式** 流水线第 2 组之一（与 lab / vision 并行）：只分析检查报告
文字结论（心电图/超声/X光/CT/MRI 等医生撰写的所见与结论段落）。

输入：``state.patient_context``（病史 agent 提供的患者背景）
输出：``features``（source=exam） + ``per_source_narrative.exam``
"""

from __future__ import annotations

from typing import Any, Dict

from backend.agents._specialist_common import (
    build_exam_summary,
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
from backend.prompts.exam_specialist_prompt import (
    JSON_SCHEMA_EXAM_SPECIALIST,
    REGEX_FALLBACKS_EXAM_SPECIALIST,
    build_exam_specialist_messages,
)
from backend.utils.llm_client import get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "exam_specialist"


async def exam_specialist_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：只分析检查报告文字结论。"""

    token = bind_context(
        node=NODE_NAME,
        agent=NODE_NAME,
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        raw_data = state.get("raw_data")
        patient_id = state.get("patient_id") or "unknown"
        patient_context = state.get("patient_context") or ""

        logger.info("exam_specialist.begin", extra={
            "has_raw_data": raw_data is not None,
            "n_xml": len(raw_data.xml_documents) if isinstance(raw_data, RawDataBundle) else 0,
            "has_patient_context": bool(patient_context),
        })
        publish_event("exam_specialist.begin", {})

        if not isinstance(raw_data, RawDataBundle):
            return make_fail(
                NODE_NAME,
                reason="exam_specialist: raw_data invalid",
                error=make_error(
                    where=NODE_NAME,
                    kind="RawDataInvalid",
                    message="raw_data is not RawDataBundle",
                    severity="critical",
                ),
            )

        raw_summary = build_exam_summary(raw_data)
        catalog = build_report_catalog(raw_data)
        catalog_block = format_catalog_for_prompt({
            "history": [],
            "lab": [],
            "exam": catalog.get("exam") or [],
            "imaging": [],
        })

        client = await get_llm_client()
        messages = build_exam_specialist_messages(
            patient_id=patient_id,
            raw_summary=raw_summary,
            catalog_block=catalog_block,
            patient_context=patient_context,
        )
        response = await client.chat_json(
            messages=messages,
            regex_fallbacks=REGEX_FALLBACKS_EXAM_SPECIALIST,
            json_schema=JSON_SCHEMA_EXAM_SPECIALIST,
            purpose="exam_specialist_extract",
        )
        features, parse_errors = parse_features(
            response, node_name=NODE_NAME, expected_source="exam",
        )

        per_source_raw = extract_per_source_narrative_raw(response)
        per_source = assemble_per_source_narrative(per_source_raw, catalog)
        per_source_exam_only = {"exam": per_source.get("exam", "")}

        current_max_fallback = state.get("fallback_level_max", "json")
        new_max_fallback = escalate_fallback(current_max_fallback, response.fallback_level)

        logger.info("exam_specialist.done", extra={
            "feature_count": len(features),
            "llm_attempts": response.attempts,
            "llm_latency_ms": response.latency_ms,
            "fallback_level": response.fallback_level,
            "exam_narr_chars": len(per_source_exam_only.get("exam") or ""),
        })
        publish_event("exam_specialist.done", {"feature_count": len(features)})

        partial: Dict[str, Any] = {
            "status": "features_extracted",
            "updated_at": utcnow_iso(),
            "features": features,
            "per_source_narrative": per_source_exam_only,
            "fallback_level_max": new_max_fallback,
        }
        if parse_errors:
            partial["errors"] = parse_errors
        return partial
    finally:
        reset_context(token)


__all__ = ["exam_specialist_node", "NODE_NAME"]
