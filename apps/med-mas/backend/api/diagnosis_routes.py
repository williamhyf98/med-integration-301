"""
backend.api.diagnosis_routes
----------------------------

FastAPI 路由：``/api/diagnosis/*`` 6 个接口 + 批处理接口。契约完全对齐
组长前端 ``DiagnosisWorkspace.jsx`` 已使用的 URL / form / response 结构，
后端实现细节委托给 :mod:`backend.api.diagnosis_service`。

约定
~~~~
- 前缀：``/api``（组长前端通过 vite proxy 或 VITE_API_BASE 指向本后端）
- 所有 endpoint 都是异步；SQLite 落盘用 aiosqlite（不阻塞事件循环）
- ``generate-plan`` 不管 workflow 走 done 还是 needs_human，只要有
  ``report_draft`` 都 200 返回，前端可基于 ``human_review_needed``
  展示"需人工复核"蓝牌
"""

from __future__ import annotations

import asyncio
import io
import json
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sse_starlette.sse import EventSourceResponse

from backend.core.event_bus import EventBus, bind_event_bus, reset_event_bus

from backend.api.diagnosis_service import (
    build_source_view,
    dicom_to_png_bytes,
    generate_plan_for_case,
    parse_case_dir,
    parse_case_dir_cached,
    run_batch,
    save_upload_case,
    scan_external_path,
    scan_server_cases,
    scan_uploaded_cases,
    _data_root,
    _get_case_root,
    _resolve_case_file,
    _safe_case_dir,
)
from backend.api.schemas import (
    DiagnosisBatchRequest,
    DiagnosisBatchResponse,
    DiagnosisCaseBrief,
    DiagnosisCaseListResponse,
    DiagnosisGeneratePlanResponse,
    DiagnosisParseSourcesResponse,
    DiagnosisSampleCaseResponse,
)
from backend.core.storage import (
    CaseRecord,
    clear_case_parsed_cache,
    get_case,
    get_report,
    list_cases,
    upsert_case,
)
from backend.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["diagnosis"])


@router.get(
    "/models",
    summary="列出 dialogue 注册表中的可用模型（只读同步）",
)
async def list_models() -> Dict[str, Any]:
    from backend.utils.dialogue_models import list_models as _list_models

    models, default_model = _list_models()
    return {"models": models, "default_model": default_model}


# ---------------------------------------------------------------------------
# 1) GET /api/diagnosis/cases
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/cases",
    response_model=DiagnosisCaseListResponse,
    summary="列出服务器端病例（含前端已上传的 upload_* 病例）",
)
async def diagnosis_list_cases() -> DiagnosisCaseListResponse:
    """扫描 APP_DATA_ROOT + APP_UPLOADS_DIR 下的目录，
    每个直接子目录视为一个 case。同时把新发现的 case 落到 SQLite。"""

    server_items = await scan_server_cases()
    upload_items = await scan_uploaded_cases()

    # 从 SQLite 拉每例最新报告状态
    all_cases_from_db = {c.case_id: c for c in await list_cases(limit=500)}
    briefs: List[DiagnosisCaseBrief] = []

    for src, items in (("server", server_items), ("upload", upload_items)):
        for it in items:
            cid = it["case_id"]
            db_rec = all_cases_from_db.get(cid)
            report = await get_report(cid)
            briefs.append(DiagnosisCaseBrief(
                case_id=cid,
                title=(db_rec.title if db_rec else None) or f"病例 {cid}",
                source_type=src,
                categories=it.get("categories", []),
                file_count=it.get("file_count", 0),
                has_report=report is not None,
                report_status=(report.status if report else None),
                updated_at=(db_rec.updated_at if db_rec else None),
            ))

    return DiagnosisCaseListResponse(base=str(_data_root()), cases=briefs)


# ---------------------------------------------------------------------------
# 1b) POST /api/diagnosis/scan-path —— 扫描服务器任意绝对路径
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/scan-path",
    summary="扫描服务器指定绝对路径下的病例子目录",
)
async def diagnosis_scan_path(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """扫描 ``payload['root']`` 绝对路径下的直接子目录，每个含 4 类子目录之一
    的目录视为一个 case，登记进 SQLite。返回 ``{base, cases, warning}``。

    典型用法：操作员在前端输入共享存储上的数据集根路径（例如
    ``/data/hospital/cases/``），一次性把该路径下多个病例入队，
    无需拖拽或上传，避免大数据量拖拽卡死。
    """

    root = str((payload or {}).get("root") or "").strip()
    if not root:
        raise HTTPException(status_code=400, detail="root path is required")
    result = await scan_external_path(root)
    # 加各例最新报告状态（供前端渲染 has_report / report_status）
    from backend.core.storage import get_report
    for it in result.get("cases", []):
        rec = await get_report(it["case_id"])
        it["has_report"] = rec is not None
        it["report_status"] = rec.status if rec else None
    return result


# ---------------------------------------------------------------------------
# 2) GET /api/diagnosis/sample-case?case_id=xxx
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/sample-case",
    response_model=DiagnosisSampleCaseResponse,
    summary="读取服务器/上传病例目录，解析为 sources + summaries",
)
async def diagnosis_sample_case(
    case_id: str = Query(..., description="服务器已有的 case_id 或 upload_<uuid>"),
) -> DiagnosisSampleCaseResponse:
    # 先确保 case 在 SQLite 里登记（后续 parsed_json 缓存需要）
    case_dir = _safe_case_dir(case_id)
    rec = await get_case(case_id)
    if rec is None:
        src_type = "upload" if case_id.startswith("upload_") else "server"
        await upsert_case(CaseRecord(
            case_id=case_id,
            title=f"{'上传' if src_type == 'upload' else '真实'}病例 {case_id}",
            source_type=src_type,
            data_dir=str(case_dir),
        ))
    parsed = await parse_case_dir_cached(case_id)
    rec = await get_case(case_id)
    title = (rec.title if rec else None) or f"真实病例 {case_id}"
    chief = rec.chief_complaint if rec else ""
    return DiagnosisSampleCaseResponse(
        case_id=case_id,
        title=title,
        chief_complaint=chief,
        sources=parsed.get("sources", []),
        summaries=parsed.get("summaries", []),
    )


# ---------------------------------------------------------------------------
# 3b) POST /api/diagnosis/reparse/{case_id} —— 手动清缓存 + 重新解析
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/reparse/{case_id}",
    response_model=DiagnosisSampleCaseResponse,
    summary="手动重新解析（清缓存后强制重跑 parse_case_dir）",
)
async def diagnosis_reparse_case(case_id: str) -> DiagnosisSampleCaseResponse:
    # 让 _safe_case_dir 做路径校验
    _safe_case_dir(case_id)
    await clear_case_parsed_cache(case_id)
    parsed = await parse_case_dir_cached(case_id, force=True)
    rec = await get_case(case_id)
    title = (rec.title if rec else None) or f"真实病例 {case_id}"
    chief = rec.chief_complaint if rec else ""
    return DiagnosisSampleCaseResponse(
        case_id=case_id,
        title=title,
        chief_complaint=chief,
        sources=parsed.get("sources", []),
        summaries=parsed.get("summaries", []),
    )


# ---------------------------------------------------------------------------
# 3) POST /api/diagnosis/parse-sources
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/parse-sources",
    response_model=DiagnosisParseSourcesResponse,
    summary="用户上传多份文件（含文件夹）后落盘并解析",
)
async def diagnosis_parse_sources(
    files: List[UploadFile] = File(default=[]),
    rel_paths: str = Form("[]"),
) -> DiagnosisParseSourcesResponse:
    try:
        rels = json.loads(rel_paths) if rel_paths else []
        if not isinstance(rels, list):
            rels = []
    except Exception:  # noqa: BLE001
        rels = []

    # 与前端约定：rel_paths 长度 = files 数量（一一对应）
    rels = [str(x) if x is not None else "" for x in rels]
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="no files uploaded",
        )

    case_dir = await save_upload_case(files, rels)
    case_id = case_dir.name
    # parse_case_dir 是同步（pydicom 读元数据可能 500ms+），卸载到线程池
    parsed = await asyncio.to_thread(parse_case_dir, case_dir)
    sources = parsed.get("sources", [])
    summaries = parsed.get("summaries", [])

    warning: Optional[str] = None
    if not sources:
        warning = (
            "未扫描到病例分类子目录（应至少含 医学影像/检查报告/检验报告/文书资料 "
            "中的一个）。上传目录已保存为 "
            f"{case_id}，请检查目录结构后重新上传（推荐：拖入含 4 类子目录的病例根目录）。"
        )
        logger.warning(
            "diagnosis.parse_sources empty_sources",
            extra={"case_id": case_id, "case_dir": str(case_dir)},
        )

    return DiagnosisParseSourcesResponse(
        case_id=case_id,
        sources=sources,
        summaries=summaries,
        warning=warning,
    )


# ---------------------------------------------------------------------------
# 4) GET /api/diagnosis/source-view
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/source-view",
    summary="查看某份资料：XML 返回全文；影像子目录返回 DICOM 列表",
)
async def diagnosis_source_view(
    case_id: str = Query(...),
    rel: str = Query(...),
):
    # build_source_view 里 _render_aecg_png (matplotlib ~1s) / dicom_meta 都是
    # 同步 CPU 密集，直接 return 会 block event loop 导致其他 API（Prompt 设置 /
    # Excel 导出 / 批量 SSE 事件推送）在生成期间被阻塞
    return await asyncio.to_thread(build_source_view, case_id, rel)


# ---------------------------------------------------------------------------
# 5) GET /api/diagnosis/dicom-frame
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/dicom-frame",
    summary="把某个 DICOM 文件的指定帧渲染成 PNG 返回",
)
async def diagnosis_dicom_frame(
    case_id: str = Query(...),
    rel: str = Query(...),
    frame: int = Query(0, ge=0),
    max_side: int = Query(1024, ge=64, le=2048),
) -> StreamingResponse:
    target = _resolve_case_file(case_id, rel)
    if target.suffix.lower() not in (".dcm", ".dicom"):
        raise HTTPException(status_code=400, detail="Not a DICOM file")
    try:
        # 卸载到线程池：pydicom + PIL 每次可能 100-500ms
        png = await asyncio.to_thread(
            dicom_to_png_bytes, target, frame=frame, max_side=max_side,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"DICOM render failed: {exc}")
    return StreamingResponse(
        io.BytesIO(png),
        media_type="image/png",
        headers={"Cache-Control": "max-age=3600"},
    )


# ---------------------------------------------------------------------------
# 5b) GET /api/diagnosis/raster-image
# ---------------------------------------------------------------------------
# 比赛数据允许"医学影像"下直接放 PNG/JPG/BMP（非 DICOM），前端「查看」
# 需要能显示这类普通位图。这个 endpoint 就是把 case_dir 下的 raster 文件
# 按原字节返回，避免暴露 file://（受 _resolve_case_file 路径穿越保护）。
@router.get(
    "/diagnosis/raster-image",
    summary="返回 case_dir 内 PNG/JPG/BMP 原文件字节",
)
async def diagnosis_raster_image(
    case_id: str = Query(...),
    rel: str = Query(...),
) -> StreamingResponse:
    target = _resolve_case_file(case_id, rel)
    ext = target.suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".bmp"):
        raise HTTPException(status_code=400, detail="Not a raster image")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    try:
        data = target.read_bytes()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"read failed: {exc}")
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".bmp": "image/bmp",
    }[ext]
    return StreamingResponse(
        io.BytesIO(data),
        media_type=media,
        headers={"Cache-Control": "max-age=3600"},
    )


# ---------------------------------------------------------------------------
# 6) POST /api/diagnosis/generate-plan
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/generate-plan",
    response_model=DiagnosisGeneratePlanResponse,
    summary="从 case_id 触发完整 workflow，返回 9 段诊疗方案",
)
async def diagnosis_generate_plan(
    request: Request,
    case_id: str = Form(""),
    case_title: str = Form(""),
    chief_complaint: str = Form(""),
    summaries_json: str = Form("[]"),
    model: str = Form(""),
    enable_rag: bool = Form(True),
    rag_top_k: int = Form(6),
    rag_corpus: str = Form(""),
    max_tokens: int = Form(0),
) -> DiagnosisGeneratePlanResponse:
    """核心生成接口。

    - **``case_id`` 必填**：后端根据 case_id 从磁盘目录读完整 bundle 跑
      workflow（对齐"服务器 case 优先"策略）。前端上传后拿到的
      ``upload_<uuid>`` 也是合法的 case_id。
    - ``summaries_json`` **被忽略**：前端摘要仅用于左侧展示；后端从
      case_dir 直接跑完整 workflow 保证产出质量最优（Vision Specialist
      要看到 DICOM/ECG 原文件）。
    - ``model``：dialogue 注册表内部模型 id；空则用 dialogue 默认模型。
    - ``rag_corpus / max_tokens`` 保留兼容前端 form，实际由后端 workflow 内部统一决策。
    """

    trace_id = request.headers.get("x-request-id")
    if not case_id:
        raise HTTPException(status_code=400, detail="case_id is required")

    resp = await generate_plan_for_case(
        case_id=case_id,
        chief_complaint=chief_complaint,
        trace_id=trace_id,
        model=model,
    )
    return DiagnosisGeneratePlanResponse(**resp)


# ---------------------------------------------------------------------------
# 6b) POST /api/diagnosis/generate-plan/stream —— SSE 实时进度
# ---------------------------------------------------------------------------
_SSE_HEARTBEAT_SEC = 15
_SSE_QUEUE_MAX = 512


def _sse_envelope(event: str, trace_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """sse-starlette 期望的 dict 格式。"""

    body = {"event": event, "trace_id": trace_id, "payload": payload or {}}
    return {"event": event, "data": json.dumps(body, ensure_ascii=False)}


@router.post(
    "/diagnosis/generate-plan/stream",
    summary="SSE 流式 generate-plan：实时推送 orchestrator/vision/rag/scribe/critique 进度",
)
async def diagnosis_generate_plan_stream(
    request: Request,
    case_id: str = Form(""),
    chief_complaint: str = Form(""),
    model: str = Form(""),
) -> EventSourceResponse:
    """SSE 版 generate-plan。

    事件流
    ~~~~~~
    - ``workflow.begin`` / ``workflow.done`` / ``workflow.error``
    - ``orchestrator.begin`` / ``orchestrator.done``
    - ``specialist.begin`` / ``specialist.done``
    - ``vision.begin`` / ``vision.series.begin`` / ``vision.series.done``
      / ``vision.ecg.begin`` / ``vision.ecg.done`` / ``vision.done``
    - ``rag.begin`` / ``rag.done``
    - ``scribe.iter.begin`` / ``scribe.done``
    - ``critique.iter.begin`` / ``critique.iter.done``
    - ``report.final`` —— 携带完整 DiagnosisGeneratePlanResponse
    """

    if not case_id:
        raise HTTPException(status_code=400, detail="case_id is required")

    trace_id = request.headers.get("x-request-id") or f"sse_{uuid.uuid4().hex[:12]}"

    async def _generator() -> AsyncIterator[Dict[str, str]]:
        bus = EventBus(maxsize=_SSE_QUEUE_MAX)
        token = bind_event_bus(bus)
        # workflow.begin
        yield _sse_envelope("workflow.begin", trace_id, {
            "case_id": case_id, "trace_id": trace_id,
        })

        async def _run() -> Dict[str, Any]:
            try:
                return await generate_plan_for_case(
                    case_id=case_id,
                    chief_complaint=chief_complaint,
                    trace_id=trace_id,
                    model=model,
                )
            finally:
                bus.close()

        run_task = asyncio.create_task(_run())

        try:
            while True:
                get_task = asyncio.create_task(bus.get())
                done, _pending = await asyncio.wait(
                    {run_task, get_task},
                    return_when=asyncio.FIRST_COMPLETED,
                    timeout=_SSE_HEARTBEAT_SEC,
                )

                if get_task in done:
                    ev = get_task.result()
                    yield _sse_envelope(
                        ev.get("kind", "unknown"),
                        trace_id,
                        ev.get("payload") or {},
                    )
                else:
                    get_task.cancel()

                # workflow 结束：把队列剩余事件抽干后退出
                if run_task.done():
                    while True:
                        try:
                            ev = bus._q.get_nowait()  # type: ignore[attr-defined]
                        except asyncio.QueueEmpty:
                            break
                        yield _sse_envelope(
                            ev.get("kind", "unknown"),
                            trace_id,
                            ev.get("payload") or {},
                        )
                    break

            # 出结果 or 抛异常
            try:
                resp = run_task.result()
                yield _sse_envelope("report.final", trace_id, resp)
                yield _sse_envelope("workflow.done", trace_id, {
                    "status": resp.get("status"),
                    "human_review_needed": bool(resp.get("human_review_needed", False)),
                    "human_review_reason": resp.get("human_review_reason") or "",
                })
            except Exception as exc:  # noqa: BLE001
                yield _sse_envelope("workflow.error", trace_id, {
                    "kind": type(exc).__name__,
                    "message": str(exc)[:400],
                })
        finally:
            reset_event_bus(token)
            if not run_task.done():
                run_task.cancel()

    return EventSourceResponse(_generator(), ping=_SSE_HEARTBEAT_SEC)


# ---------------------------------------------------------------------------
# 7) POST /api/diagnosis/batch —— 批量并发
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/batch",
    response_model=DiagnosisBatchResponse,
    summary="批量并发跑一组 case_id（默认并发 8，可覆盖）",
)
async def diagnosis_batch(payload: DiagnosisBatchRequest) -> DiagnosisBatchResponse:
    result = await run_batch(payload.case_ids, concurrency=payload.concurrency)
    return DiagnosisBatchResponse(**result)


# ---------------------------------------------------------------------------
# 7b) POST /api/diagnosis/batch-status —— 批量拉状态（轮询用）
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/batch-status",
    summary="批量查询一组 case_id 的实时进度 + 最终报告状态（前端轮询，替代多例 SSE）",
)
async def diagnosis_batch_status(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """返回每例：
    - **progress**：实时子步骤（`sub_status` / `progress_pct` / `event_name`），
      来自内存 progress_tracker，粒度与 SSE 事件一样细
    - **report**：`status` / `human_review_needed` 等最终结果字段（若已落库）

    前端在批量场景每 1-2s 轮询一次此 endpoint 即可拿到所有例的实时进度，
    浏览器只占 1 个 HTTP slot，其他操作（查看影像/编辑/Prompt 设置）完全
    不受影响；后端 vLLM Semaphore 可任意提高并发数。
    """

    case_ids = (payload or {}).get("case_ids") or []
    if not isinstance(case_ids, list) or not case_ids:
        raise HTTPException(status_code=400, detail="case_ids required")

    from backend.core.progress_tracker import get_many as _pt_get_many
    progress_map = _pt_get_many([cid for cid in case_ids if isinstance(cid, str)])

    out: List[Dict[str, Any]] = []
    for cid in case_ids:
        if not isinstance(cid, str):
            continue
        rec = await get_report(cid)
        prog = progress_map.get(cid) or {}
        out.append({
            "case_id": cid,
            # 实时进度（内存）
            "stage": prog.get("stage") or ("done" if rec else "pending"),
            "sub_status": prog.get("sub_status") or ("完成" if rec else "排队中…"),
            "progress_pct": int(prog.get("progress_pct") or (100 if rec else 0)),
            "event_name": prog.get("event_name") or "",
            "progress_updated_at": prog.get("updated_at"),
            "progress_error": prog.get("error"),
            # 最终报告状态（SQLite）
            "has_report": rec is not None,
            "status": rec.status if rec else None,
            "human_review_needed": bool(getattr(rec, "human_review_needed", False)) if rec else False,
            "human_review_reason": rec.human_review_reason if rec else None,
            "duration_ms": rec.duration_ms if rec else 0,
            "generated_at": rec.generated_at if rec else None,
        })
    return {"items": out}


# ---------------------------------------------------------------------------
# 8) GET /api/diagnosis/report/{case_id} —— 前端刷新时拉最新报告（避免重跑）
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/report/{case_id}",
    summary="从 SQLite 读某例最新报告（无则 404）",
)
async def diagnosis_get_report(case_id: str):
    rec = await get_report(case_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"no report for {case_id}")
    return rec.to_dict()


# ---------------------------------------------------------------------------
# 8a) GET /api/diagnosis/export-pdf —— 导出单例辅助诊断报告 PDF
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/export-pdf",
    summary="导出病例辅助诊断报告为 PDF",
)
async def diagnosis_export_pdf(
    case_id: str = Query(..., description="已生成报告的 case_id"),
) -> Response:
    """根据 SQLite 中最新报告生成医院风格 PDF（不依赖比赛平台）。"""

    from backend.utils.pdf_exporter import build_case_answer_pdf

    rec = await get_report(case_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"no report for {case_id}")
    case = await get_case(case_id)
    meta = {
        "case_id": case_id,
        "case_title": (case.title if case else "") or f"病例 {case_id}",
        "chief_complaint": (case.chief_complaint if case else "") or "",
    }
    try:
        pdf_bytes = build_case_answer_pdf(rec.to_dict(), meta)
    except Exception as exc:
        logger.exception("export-pdf failed", extra={"case_id": case_id})
        raise HTTPException(status_code=500, detail=f"PDF 生成失败：{exc}") from exc

    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in case_id) or "case"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}_report.pdf"',
        },
    )


# ---------------------------------------------------------------------------
# 8a2) GET /api/diagnosis/export-md —— 与 PDF 同源的 Markdown
# ---------------------------------------------------------------------------
@router.get(
    "/diagnosis/export-md",
    summary="导出病例辅助诊断报告为 Markdown（与 PDF 正文同源）",
)
async def diagnosis_export_md(
    case_id: str = Query(..., description="已生成报告的 case_id"),
) -> Response:
    """与 export-pdf 使用同一套 DocBlock；RAG 关闭时不含「RAG 引用」章。"""

    from backend.utils.report_document import build_case_answer_md

    rec = await get_report(case_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"no report for {case_id}")
    case = await get_case(case_id)
    meta = {
        "case_id": case_id,
        "case_title": (case.title if case else "") or f"病例 {case_id}",
        "chief_complaint": (case.chief_complaint if case else "") or "",
    }
    try:
        md_text = build_case_answer_md(rec.to_dict(), meta)
    except Exception as exc:
        logger.exception("export-md failed", extra={"case_id": case_id})
        raise HTTPException(status_code=500, detail=f"Markdown 生成失败：{exc}") from exc

    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in case_id) or "case"
    payload = ("\ufeff" + md_text).encode("utf-8")
    return Response(
        content=payload,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}_report.md"',
        },
    )


# ---------------------------------------------------------------------------
# 8b) PUT /api/diagnosis/report/{case_id} —— 医生编辑后保存
# ---------------------------------------------------------------------------
@router.put(
    "/diagnosis/report/{case_id}",
    summary="医生修改后保存报告（覆盖 report_md 与 sections_md）",
)
async def diagnosis_update_report(
    case_id: str,
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """把医生前端编辑后的 report_md（+ 可选 sections_md）写回 SQLite。
    其他字段（citations / evidence / features 等）保留原值。"""

    from backend.core.storage import upsert_report, ReportRecord
    existing = await get_report(case_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"no report to update: {case_id}")
    report_md = str((payload or {}).get("report_md") or "")
    if not report_md.strip():
        raise HTTPException(status_code=400, detail="report_md 不能为空")
    # sections_md 可选：若前端一并传入就覆盖，否则保留旧值
    sections_json = existing.sections_md_json
    if isinstance(payload.get("sections_md"), dict):
        sections_json = json.dumps(payload["sections_md"], ensure_ascii=False)

    new_rec = ReportRecord(
        case_id=case_id,
        status=existing.status,
        report_md=report_md,
        sections_md_json=sections_json,
        citations_json=existing.citations_json,
        warnings_json=existing.warnings_json,
        rag_evidence_json=existing.rag_evidence_json,
        imaging_refs_json=existing.imaging_refs_json,
        ecg_refs_json=existing.ecg_refs_json,
        features_json=existing.features_json,
        # 2026-07-18 bug 修复：PUT 时必须透传这 4 个字段，否则 dataclass 会用
        # 默认值 "[]" / "{}" 覆盖，导致 PDF 里"分源摘要"变空、结构化诊断丢失。
        diagnoses_json=existing.diagnoses_json,
        uncertainties_json=existing.uncertainties_json,
        per_source_narrative_json=existing.per_source_narrative_json,
        citation_notes_json=existing.citation_notes_json,
        fallback_level=existing.fallback_level,
        fallback_level_max=existing.fallback_level_max,
        scribe_iterations=existing.scribe_iterations,
        critique_iterations=existing.critique_iterations,
        human_review_needed=existing.human_review_needed,
        human_review_reason=existing.human_review_reason,
        error_message=existing.error_message,
        duration_ms=existing.duration_ms,
        generated_at=existing.generated_at,
    )
    await upsert_report(new_rec)
    return {
        "case_id": case_id,
        "saved": True,
        "report_md_chars": len(report_md),
    }


# ---------------------------------------------------------------------------
# 8c) POST /api/diagnosis/regenerate-treatment
#     用户在前端修改诊断后，一键让 LLM 根据新诊断 + 本病例数据重生"治疗方案"
#     部分。不重跑完整 workflow（不再触发 orchestrator/vision/rag），只做
#     一次 chat_json 的极简调用，返回纯文本治疗方案。
# ---------------------------------------------------------------------------
@router.post(
    "/diagnosis/regenerate-treatment",
    summary="根据医生修改后的诊断文本，重新生成治疗方案（单次 LLM 调用）",
)
async def diagnosis_regenerate_treatment(
    case_id: str = Form(...),
    diagnosis_text: str = Form(...),
) -> Dict[str, Any]:
    """输入：case_id + 用户改过的诊断文本；
    输出：{treatment_text: str}（不含 [引用] 数字，纯文本便于医生复核编辑）
    """

    if not diagnosis_text.strip():
        raise HTTPException(status_code=400, detail="diagnosis_text 不能为空")

    # 拉本病例的已存报告作为背景（features / per_source_narrative）
    existing = await get_report(case_id)
    features_summary = ""
    per_source_summary = ""
    if existing is not None:
        try:
            feats = json.loads(existing.features_json or "[]")
        except (json.JSONDecodeError, ValueError):
            feats = []
        # 抓关键几条异常特征拼成短文本
        top_feats = []
        for f in (feats or [])[:20]:
            n = f.get("name") or ""
            v = f.get("value") or ""
            u = f.get("unit") or ""
            ab = f.get("abnormality") or ""
            if not n:
                continue
            arrow = {"high": "↑", "low": "↓", "critical": "⚠"}.get(ab, "")
            top_feats.append(f"- {n} {v}{(' ' + u) if u else ''} {arrow}".strip())
        features_summary = "\n".join(top_feats)
        try:
            per_source = json.loads(existing.per_source_narrative_json or "{}")
        except (json.JSONDecodeError, ValueError):
            per_source = {}
        parts = []
        for k in ("history", "lab", "exam", "imaging"):
            v = per_source.get(k)
            if v:
                parts.append(f"[{k}]\n{v}")
        per_source_summary = "\n\n".join(parts)

    # 组 LLM 消息
    system_prompt = (
        "你是临床决策助手。医生已修订好诊断意见。请根据"
        "医生的最新诊断 + 本例的关键异常与分源摘要，生成【治疗方案】文本。\n\n"
        "严格约束：\n"
        "1. 只输出治疗方案纯文本，不使用 markdown 标题 / 表格 / 加粗；不要输出 [1] [2] 引用符号\n"
        "2. 分 3 段：\n"
        "   【建议补充检查】：接下来应该做的检查项目（一行一个）\n"
        "   【初步治疗建议】：药物/手术/生活方式干预（一行一个）\n"
        "   【转诊 / 分级救治】：是否需要专科会诊、门诊/住院层级\n"
        "3. 每条建议要具体、可执行；如涉及药物写明途径与剂量范围\n"
        "4. 若诊断中有多条并列诊断，逐条给建议；并存在冲突的用药请显式提示注意事项\n"
        "5. 结尾单起一行：\"本方案为 AI 辅助生成，最终以主治医生判断为准。\""
    )
    user_content = (
        f"【医生修订后的诊断】\n{diagnosis_text.strip()}\n\n"
        f"【关键异常特征（供参考）】\n{features_summary or '（无）'}\n\n"
        f"【分源摘要（供参考）】\n{per_source_summary or '（无）'}\n\n"
        "请输出治疗方案纯文本。"
    )

    from backend.utils.llm_client import get_llm_client
    client = await get_llm_client()
    try:
        resp = await client.chat(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            purpose="regenerate_treatment",
            temperature=0.2,
            max_tokens=1500,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"LLM 调用失败：{exc}")

    text = (resp.content or "").strip()
    # 二道保险：清掉 [1][1,2] 引用
    import re as _re
    text = _re.sub(r"\[\d+(?:\s*[,，、\s]\s*\d+)*\]", "", text).strip()

    return {
        "case_id": case_id,
        "treatment_text": text,
        "chars": len(text),
    }


__all__ = ["router"]
