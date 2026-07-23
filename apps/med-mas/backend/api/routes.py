"""
backend.api.routes
------------------

FastAPI 路由。对标 ARCHITECTURE.md §五：

    "提供流式接口向上级前端提供支撑"

以及 §2.2 人机协同：

    "在产生低置信度推理，或 L2 围栏触发拦截时，系统暂停状态机，
     将当前上下文挂起，通过回调接口请求主治医生进行干预审批。"

端点
~~~~
- ``POST /v1/diagnose``               —— 同步执行整个状态机。
- ``POST /v1/diagnose/stream``        —— SSE 流式，按节点粒度推送。
- ``GET  /v1/diagnose/{trace_id}``    —— 查询当前 State（挂起时会返回
  ``human_review.needed=true``）。
- ``POST /v1/diagnose/{trace_id}/resume`` —— 主治医生审批回调。
- ``GET  /healthz``                    —— 服务健康检查。

铁律
~~~~
- 路由只做协议转换（HTTP <-> State）与请求上下文注入；
  业务逻辑必须走 workflow / agents，绝不在路由内直接调 LLM/RAG。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request, status
from sse_starlette.sse import EventSourceResponse

from backend import __version__
from backend.api.schemas import (
    CritiqueFeedbackPayload,
    DiagnoseRequest,
    DiagnoseResponse,
    ErrorLogPayload,
    EvidencePayload,
    FeaturePayload,
    HealthResponse,
    HumanReviewDecision,
    HumanReviewInfo,
    ImagingReferencePayload,
    EcgReferencePayload,
    ReportPayload,
    StreamEnvelope,
)
from backend.core.checkpointer import get_checkpointer_backend, is_persistent
from backend.core.config import get_settings
from backend.core.state import (
    ClinicalFeature,
    CritiqueFeedback,
    ErrorLog,
    EvidenceItem,
    PatientState,
    SOAPReport,
    initial_state,
)
from backend.core.workflow import (
    DEFAULT_RECURSION_LIMIT,
    stream_workflow,
)
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

router = APIRouter()

# 流式心跳间隔：即使模型停滞也要间歇性发一条 event，
# 防止上级前端 / 反代（nginx）判定连接空闲而 KILL。
_HEARTBEAT_INTERVAL_SECONDS = 15.0


# ---------------------------------------------------------------------------
# 公共辅助
# ---------------------------------------------------------------------------
def _get_graph(request: Request):
    graph = getattr(request.app.state, "compiled_graph", None)
    if graph is None:
        # startup 未完成或已被 shutdown。
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="workflow not initialized",
        )
    return graph


def _new_trace_id(client_trace_id: Optional[str] = None) -> str:
    if client_trace_id:
        # 服务端仍拼一个前缀，便于日志区分来源。
        return f"t_ext_{client_trace_id[:32]}"
    return "t_" + uuid.uuid4().hex[:16]


def _thread_config(trace_id: str, *, recursion_limit: int = DEFAULT_RECURSION_LIMIT) -> Dict[str, Any]:
    return {
        "configurable": {"thread_id": trace_id},
        "recursion_limit": recursion_limit,
    }


def _feature_to_payload(f: ClinicalFeature) -> FeaturePayload:
    return FeaturePayload(
        specialty=f.specialty,
        source=f.source,
        name=f.name,
        value=f.value,
        unit=f.unit,
        reference_range=f.reference_range,
        abnormality=f.abnormality,
        severity=f.severity,
        evidence_anchor=f.evidence_anchor,
    )


def _evidence_to_payload(e: EvidenceItem) -> EvidencePayload:
    return EvidencePayload(
        evidence_id=e.evidence_id,
        source_title=e.source_title,
        grade=e.grade,
        retrieval_blocked=e.retrieval_blocked,
        blocked_reason=e.blocked_reason,
        score=e.score,
        snippet=e.snippet,
    )


def _report_to_payload(r: SOAPReport) -> ReportPayload:
    return ReportPayload(
        subjective=r.subjective,
        objective=r.objective,
        assessment=r.assessment,
        plan=r.plan,
        report_md=r.report_md,
        sections_md=dict(r.sections_md),
        citations=list(r.citations),
        warnings=list(r.warnings),
        fallback_level=r.fallback_level,
    )


def _critique_to_payload(c: CritiqueFeedback) -> CritiqueFeedbackPayload:
    return CritiqueFeedbackPayload(
        critique_iteration=c.critique_iteration,
        passed=c.passed,
        severity=c.severity,
        issues=list(c.issues),
        guidance=c.guidance,
        reroute_to=c.reroute_to,
        add_tags=list(c.add_tags),
        invalid_citations=list(c.invalid_citations),
        triggers_human_review=c.triggers_human_review,
    )


def _error_to_payload(e: ErrorLog) -> ErrorLogPayload:
    return ErrorLogPayload(
        where=e.where,
        kind=e.kind,
        message=e.message,
        severity=e.severity,
        at=e.at,
    )


def _project_state(state: PatientState, *, trace_id: str) -> DiagnoseResponse:
    """把内部 State 投影为对外 :class:`DiagnoseResponse`。"""

    features_raw: List[ClinicalFeature] = list(state.get("features") or [])
    evidence_raw: List[EvidenceItem] = list(state.get("evidence") or [])
    critique_raw: List[CritiqueFeedback] = list(state.get("critique_feedback") or [])
    errors_raw: List[ErrorLog] = list(state.get("errors") or [])
    draft: Optional[SOAPReport] = state.get("report_draft")

    # 从 raw_data.dicom_series 收集 AI 影像所见对外投影
    imaging_refs: List[ImagingReferencePayload] = []
    ecg_refs: List[EcgReferencePayload] = []
    raw_data = state.get("raw_data")
    if raw_data is not None:
        for ser in getattr(raw_data, "dicom_series", []) or []:
            image_paths = [a.path for a in (ser.image_assets or []) if a.path]
            if not ser.ai_findings:
                # 无 AI 所见时也暴露一条 reference（只带图片路径与元信息）
                if image_paths:
                    imaging_refs.append(ImagingReferencePayload(
                        series_id=ser.series_id,
                        modality=ser.modality,
                        body_part=ser.body_part,
                        series_description=ser.series_description,
                        image_paths=image_paths[:20],
                    ))
                continue
            for f in ser.ai_findings:
                imaging_refs.append(ImagingReferencePayload(
                    series_id=ser.series_id,
                    modality=ser.modality,
                    body_part=ser.body_part,
                    series_description=ser.series_description,
                    finding_id=f.finding_id,
                    narrative=f.narrative,
                    quantitative=list(f.quantitative),
                    detected_findings=list(f.detected_findings),
                    consistency_with_xml_report=f.consistency_with_xml_report,
                    retrieval_blocked=f.retrieval_blocked,
                    image_paths=image_paths[:20],
                ))

        # 从 raw_data.ecg_records 收集 ECG AI 判读对外投影（结构对齐 imaging）
        for rec in getattr(raw_data, "ecg_records", []) or []:
            ecg_image_paths = [a.path for a in (rec.image_assets or []) if a.path]
            sig = getattr(rec, "signal_artifact", None)
            sampling_hz = float(sig.sampling_frequency_hz) if sig else (
                float(rec.sampling_rate_hz) if rec.sampling_rate_hz else None
            )
            duration_s = float(sig.duration_seconds) if sig else (
                float(rec.duration_seconds) if rec.duration_seconds else None
            )
            lead_count = int(sig.num_leads) if sig else rec.lead_count

            if not rec.ai_findings:
                # 无 AI 判读时也暴露一条 reference（供前端展示 signal/image 元信息）
                if ecg_image_paths or sig is not None:
                    ecg_refs.append(EcgReferencePayload(
                        record_id=rec.record_id,
                        image_paths=ecg_image_paths[:8],
                        lead_count=lead_count,
                        sampling_frequency_hz=sampling_hz,
                        duration_seconds=duration_s,
                    ))
                continue
            for f in rec.ai_findings:
                ecg_refs.append(EcgReferencePayload(
                    record_id=rec.record_id,
                    finding_id=f.finding_id,
                    narrative=f.narrative,
                    quantitative=list(f.quantitative),
                    detected_findings=list(f.detected_findings),
                    consistency_with_xml_report=f.consistency_with_xml_report,
                    retrieval_blocked=f.retrieval_blocked,
                    image_paths=ecg_image_paths[:8],
                    lead_count=lead_count,
                    sampling_frequency_hz=sampling_hz,
                    duration_seconds=duration_s,
                ))

    human_needed = bool(state.get("human_review_needed", False))
    return DiagnoseResponse(
        trace_id=trace_id,
        patient_id=str(state.get("patient_id") or "unknown"),
        status=str(state.get("status") or "unknown"),
        report=_report_to_payload(draft) if draft else None,
        fallback_level_max=str(state.get("fallback_level_max", "json")),
        retrieval_blocked=bool(state.get("retrieval_blocked", False)),
        features=[_feature_to_payload(f) for f in features_raw],
        evidence=[_evidence_to_payload(e) for e in evidence_raw],
        critique_feedback=[_critique_to_payload(c) for c in critique_raw],
        errors=[_error_to_payload(e) for e in errors_raw],
        imaging_references=imaging_refs,
        ecg_references=ecg_refs,
        scribe_iterations=int(state.get("scribe_iterations", 0)),
        critique_iterations=int(state.get("critique_iterations", 0)),
        human_review=HumanReviewInfo(
            needed=human_needed,
            reason=state.get("human_review_reason") if human_needed else None,
            resume_endpoint=(
                f"/v1/diagnose/{trace_id}/resume" if human_needed else None
            ),
        ),
    )


async def _get_state_values(graph, trace_id: str) -> Optional[PatientState]:
    """通过 checkpointer 拉一次状态；未找到则返回 None。"""

    config = _thread_config(trace_id)
    snapshot = await graph.aget_state(config)
    if snapshot is None:
        return None
    values = getattr(snapshot, "values", None)
    if not values:
        return None
    return values  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# 同步接口
# ---------------------------------------------------------------------------
@router.post(
    "/v1/diagnose",
    response_model=DiagnoseResponse,
    summary="同步执行医疗诊断状态机",
)
async def diagnose_sync(payload: DiagnoseRequest, request: Request) -> DiagnoseResponse:
    graph = _get_graph(request)
    trace_id = _new_trace_id(payload.client_trace_id)

    token = bind_context(
        request_id=request.headers.get("x-request-id"),
        trace_id=trace_id,
        patient_id=payload.patient_id,
    )
    try:
        logger.info(
            "api.diagnose_sync begin",
            extra={
                "n_xml": len(payload.raw_bundle.xml_documents),
                "n_dicom": len(payload.raw_bundle.dicom_series),
                "n_ecg": len(payload.raw_bundle.ecg_records),
                "client_trace_id": payload.client_trace_id,
            },
        )

        state = initial_state(
            patient_id=payload.patient_id,
            raw_data=payload.raw_bundle,
            trace_id=trace_id,
        )
        try:
            final_state = await graph.ainvoke(state, config=_thread_config(trace_id))
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "api.diagnose_sync failed",
                extra={"exc_type": type(exc).__name__},
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"workflow failed: {type(exc).__name__}: {str(exc)[:200]}",
            )

        response = _project_state(final_state, trace_id=trace_id)
        logger.info(
            "api.diagnose_sync done",
            extra={
                "final_status": response.status,
                "human_review_needed": response.human_review.needed,
                "fallback_level_max": response.fallback_level_max,
                "n_features": len(response.features),
                "n_evidence": len(response.evidence),
            },
        )
        return response
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 流式接口 (SSE)
# ---------------------------------------------------------------------------
def _envelope(event: str, trace_id: str, payload: Dict[str, Any]) -> Dict[str, str]:
    """封装 sse-starlette 期望的 dict 格式。"""

    env = StreamEnvelope(event=event, trace_id=trace_id, payload=payload)
    return {
        "event": event,
        "data": env.model_dump_json(),
    }


def _serialize_delta(node_name: str, delta: Any) -> Dict[str, Any]:
    """把 LangGraph 增量 dict 里的 Pydantic 对象降级成 JSON-friendly 结构。"""

    if not isinstance(delta, dict):
        return {"raw": repr(delta)[:400]}

    summary: Dict[str, Any] = {"node": node_name, "keys": list(delta.keys())}
    # 摘要式字段（比完整 dump 便宜）
    if "status" in delta:
        summary["status"] = delta["status"]
    if "scribe_iterations" in delta:
        summary["scribe_iterations"] = delta["scribe_iterations"]
    if "critique_iterations" in delta:
        summary["critique_iterations"] = delta["critique_iterations"]
    if "retrieval_blocked" in delta:
        summary["retrieval_blocked"] = bool(delta["retrieval_blocked"])
    if "fallback_level_max" in delta:
        summary["fallback_level_max"] = delta["fallback_level_max"]
    if "features" in delta:
        summary["n_features_delta"] = len(delta["features"] or [])
    if "evidence" in delta:
        summary["n_evidence_delta"] = len(delta["evidence"] or [])
    if "errors" in delta:
        summary["n_errors_delta"] = len(delta["errors"] or [])
    return summary


@router.post(
    "/v1/diagnose/stream",
    summary="SSE 流式执行诊断状态机",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def diagnose_stream(payload: DiagnoseRequest, request: Request):
    graph = _get_graph(request)
    trace_id = _new_trace_id(payload.client_trace_id)

    request_id = request.headers.get("x-request-id")
    ctx = {
        "request_id": request_id,
        "trace_id": trace_id,
        "patient_id": payload.patient_id,
    }

    async def _generator() -> AsyncIterator[Dict[str, str]]:
        token = bind_context(**ctx)
        try:
            logger.info(
                "api.diagnose_stream begin",
                extra={
                    "n_xml": len(payload.raw_bundle.xml_documents),
                    "n_dicom": len(payload.raw_bundle.dicom_series),
                    "n_ecg": len(payload.raw_bundle.ecg_records),
                },
            )
            yield _envelope(
                "workflow.begin",
                trace_id,
                {
                    "patient_id": payload.patient_id,
                    "started_at": datetime.now(timezone.utc).isoformat(),
                },
            )

            try:
                async for node_name, delta in stream_workflow(
                    patient_id=payload.patient_id,
                    raw_data=payload.raw_bundle,
                    trace_id=trace_id,
                    compiled_graph=graph,
                ):
                    yield _envelope(
                        "node.done",
                        trace_id,
                        _serialize_delta(node_name, delta),
                    )

                    # 特殊事件：Scribe 出稿即刻推送 report.partial
                    if isinstance(delta, dict) and delta.get("report_draft"):
                        draft = delta["report_draft"]
                        if isinstance(draft, SOAPReport):
                            yield _envelope(
                                "report.partial",
                                trace_id,
                                {"report": _report_to_payload(draft).model_dump()},
                            )

                    # Critique 反馈即刻推送
                    if isinstance(delta, dict) and delta.get("critique_feedback"):
                        for fb in delta["critique_feedback"] or []:
                            if isinstance(fb, CritiqueFeedback):
                                yield _envelope(
                                    "critique.feedback",
                                    trace_id,
                                    {"feedback": _critique_to_payload(fb).model_dump()},
                                )

                    # 人机协同触发
                    if isinstance(delta, dict) and delta.get("human_review_needed"):
                        yield _envelope(
                            "human_review",
                            trace_id,
                            {
                                "reason": delta.get("human_review_reason"),
                                "resume_endpoint": f"/v1/diagnose/{trace_id}/resume",
                            },
                        )
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "api.diagnose_stream failed mid-stream",
                    extra={"exc_type": type(exc).__name__},
                )
                yield _envelope(
                    "error",
                    trace_id,
                    {"kind": type(exc).__name__, "message": str(exc)[:400]},
                )
                return

            # 结束后拉一次终态，推送 final
            final_values = await _get_state_values(graph, trace_id)
            if final_values is not None:
                response = _project_state(final_values, trace_id=trace_id)
                if response.report is not None:
                    yield _envelope(
                        "report.final",
                        trace_id,
                        {"report": response.report.model_dump()},
                    )
                yield _envelope(
                    "workflow.done",
                    trace_id,
                    {
                        "status": response.status,
                        "human_review_needed": response.human_review.needed,
                        "fallback_level_max": response.fallback_level_max,
                        "scribe_iterations": response.scribe_iterations,
                        "critique_iterations": response.critique_iterations,
                    },
                )
            else:
                logger.error("api.diagnose_stream cannot fetch final state")
                yield _envelope(
                    "workflow.done",
                    trace_id,
                    {"status": "unknown"},
                )
            logger.info("api.diagnose_stream done")
        finally:
            reset_context(token)

    return EventSourceResponse(
        _generator(),
        ping=_HEARTBEAT_INTERVAL_SECONDS,
    )


# ---------------------------------------------------------------------------
# 状态查询
# ---------------------------------------------------------------------------
@router.get(
    "/v1/diagnose/{trace_id}",
    response_model=DiagnoseResponse,
    summary="查询当前会话状态",
)
async def diagnose_get(trace_id: str, request: Request) -> DiagnoseResponse:
    graph = _get_graph(request)
    token = bind_context(trace_id=trace_id)
    try:
        values = await _get_state_values(graph, trace_id)
        if values is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"trace_id not found: {trace_id}",
            )
        return _project_state(values, trace_id=trace_id)
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 人机协同回调
# ---------------------------------------------------------------------------
@router.post(
    "/v1/diagnose/{trace_id}/resume",
    response_model=DiagnoseResponse,
    summary="主治医生审批回调",
)
async def diagnose_resume(
    trace_id: str,
    decision: HumanReviewDecision,
    request: Request,
) -> DiagnoseResponse:
    graph = _get_graph(request)
    token = bind_context(
        trace_id=trace_id,
        request_id=request.headers.get("x-request-id"),
    )
    try:
        values = await _get_state_values(graph, trace_id)
        if values is None:
            logger.warning("api.resume trace not found")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"trace_id not found: {trace_id}",
            )
        if not values.get("human_review_needed"):
            logger.warning(
                "api.resume not awaiting review",
                extra={"status": values.get("status")},
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="session is not awaiting human review",
            )

        logger.info(
            "api.resume begin",
            extra={
                "decision": decision.decision,
                "reviewer_id": decision.reviewer_id,
                "notes_len": len(decision.notes or ""),
                "has_override": decision.override_report is not None,
            },
        )

        cfg = _thread_config(trace_id)

        if decision.decision == "reject":
            await graph.aupdate_state(
                cfg,
                {
                    "status": "failed",
                    "human_review_needed": False,
                    "human_review_reason": (
                        f"rejected by {decision.reviewer_id}: {decision.notes}".strip()
                    ),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        elif decision.decision == "approve":
            await graph.aupdate_state(
                cfg,
                {
                    "status": "done",
                    "human_review_needed": False,
                    "human_review_reason": (
                        f"approved by {decision.reviewer_id}: {decision.notes}".strip()
                    ),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        else:  # modify
            if decision.override_report is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="'modify' decision requires override_report",
                )
            over = decision.override_report
            replaced = SOAPReport(
                subjective=over.subjective,
                objective=over.objective,
                assessment=over.assessment,
                plan=over.plan,
                report_md=getattr(over, "report_md", "") or "",
                sections_md=dict(getattr(over, "sections_md", {}) or {}),
                citations=list(over.citations),
                warnings=list(over.warnings) + [
                    f"[human_override] by {decision.reviewer_id}: {decision.notes}"
                ],
                fallback_level="human",
                scribe_iteration=int(values.get("scribe_iterations", 0)),
            )
            await graph.aupdate_state(
                cfg,
                {
                    "status": "done",
                    "human_review_needed": False,
                    "human_review_reason": (
                        f"modified by {decision.reviewer_id}: {decision.notes}".strip()
                    ),
                    "report_draft": replaced,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )

        # 拉回最终状态
        final_values = await _get_state_values(graph, trace_id)
        if final_values is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="failed to reload state after resume",
            )

        response = _project_state(final_values, trace_id=trace_id)
        logger.info(
            "api.resume done",
            extra={
                "final_status": response.status,
                "decision": decision.decision,
            },
        )
        return response
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------
@router.get("/healthz", response_model=HealthResponse)
async def healthz(request: Request) -> HealthResponse:
    settings = get_settings()
    backend_name = get_checkpointer_backend()
    graph_ready = getattr(request.app.state, "compiled_graph", None) is not None

    if not graph_ready or backend_name == "uninitialized":
        health_status = "degraded"
    else:
        health_status = "ok"

    return HealthResponse(
        status=health_status,
        version=__version__,
        checkpointer_backend=backend_name,
        persistent=is_persistent(),
        llm_endpoint=settings.llm.base_url,
        rag_endpoint=settings.rag.base_url,
        rag_enabled=bool(settings.rag.enabled),
        llm_model=settings.llm.model_name,
    )


__all__ = ["router"]
