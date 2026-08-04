"""
backend.agents.vision_specialist_agent
--------------------------------------

VisionSpecialist —— 多模态影像专科智能体。对标 ARCHITECTURE.md §三的
"Specialist Agents（专科智能体集群）"，专门处理 DICOM 影像。

节点职责
~~~~~~~~
1. 对每个含 ``image_assets`` 的 :class:`RawDicomSeries` **一次**多模态 LLM 调用
2. 走 :func:`image_context_budget.prepare_bundle_for_context` 挑关键帧（避免 33 张全塞）
3. 从 :attr:`RawXmlDocument` 里抓对应科室的检查报告文本，塞给 VLM 做**交叉验证**
4. 结果解析为 :class:`DicomAiFinding`，
   ``finding_id = "img_" + sha1(series_id + narrative)[:12]``
5. 挂回 :class:`RawDicomSeries.ai_findings`，并聚合成 :class:`ClinicalFeature`
   （source=imaging）写入 State，供 RAG / Scribe 消费

铁律
~~~~
- 所有多模态 LLM 调用走 :meth:`LLMClient.chat_multimodal_json`（图片-only，视频禁用）
- 所有 prompt 从 :mod:`backend.prompts.vision_prompt` 加载
- ``DICOM_ENABLE_VISION_SPECIALIST=false`` 时直接跳过（用于低成本场景）
- 单个 series 失败 → 写 error，不中断 workflow
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.core.config import get_settings
from backend.core.event_bus import publish_event
from backend.core.state import (
    ClinicalFeature,
    DicomAiFinding,
    EcgAiFinding,
    PatientState,
    RawDataBundle,
    RawDicomSeries,
    RawEcgRecord,
    RawXmlDocument,
    escalate_fallback,
    make_error,
)
from backend.prompts.vision_prompt import (
    JSON_SCHEMA_VISION,
    REGEX_FALLBACKS_VISION,
    build_vision_messages,
)
from backend.utils.llm_client import LLMResponse, get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "vision_specialist"

# 单次 vision 调用的图片上限（防止一 series 33 张全塞）；
# 具体最终数由 image_context_budget 综合上下文再决定，此为硬顶。
_MAX_IMAGES_PER_SERIES = 12

# raw_summary 里 patient_context 抽取的字符上限
_PATIENT_CTX_MAX_CHARS = 800
# XML 报告文本抽取的字符上限
_XML_REPORT_MAX_CHARS = 1500


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 节点入口
# ---------------------------------------------------------------------------
async def vision_specialist_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：对每个含图片资产的 DICOM series 生成 AI 影像所见。"""

    token = bind_context(
        node=NODE_NAME,
        agent="vision_specialist_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        settings = get_settings().dicom
        if not settings.enable_vision_specialist:
            logger.info("vision_specialist skipped (DICOM_ENABLE_VISION_SPECIALIST=false)")
            return {"updated_at": _utcnow_iso()}

        raw_data = state.get("raw_data")
        if not isinstance(raw_data, RawDataBundle):
            logger.warning("vision_specialist: raw_data invalid, skip")
            return {"updated_at": _utcnow_iso()}

        # 只处理有图片资产的 series
        target_series: List[RawDicomSeries] = [
            s for s in raw_data.dicom_series if s.image_assets
        ]
        if not target_series:
            logger.info("vision_specialist: no series with image_assets, skip")
            return {"updated_at": _utcnow_iso()}

        # SPLIT 模式（2026-07-17 起）：patient_context 由 history_specialist_agent
        # 提前抽好塞到 state。若为空（MONO 模式或历史无病史文书）→ 用本地兜底抽取
        patient_context = (state.get("patient_context") or "").strip()
        if not patient_context:
            patient_context = _build_patient_context(raw_data, state)

        logger.info(
            "vision_specialist.begin",
            extra={
                "n_series_with_images": len(target_series),
                "n_images_total": sum(len(s.image_assets) for s in target_series),
            },
        )
        publish_event("vision.begin", {
            "n_series": len(target_series),
        })

        # 逐 series 调用
        new_series_list: List[RawDicomSeries] = list(raw_data.dicom_series)
        new_features: List[ClinicalFeature] = []
        errors: List[Any] = []
        fallback_max = state.get("fallback_level_max", "json")

        client = await get_llm_client()

        # DICOM series 并发调用 VLM
        # 单例内部 5 次 VLM 调用（3 DICOM series + 2 ECG record）串行时约 84s；
        # 改用 asyncio.gather 并发后压到最长的那一次（~15-30s）。
        # 全局 in-flight 上限受 LLMClient 的 Semaphore(LLM_MAX_CONCURRENT_REQUESTS)
        # 保护，不会打爆 vLLM。
        async def _process_one_series(idx: int, ser: RawDicomSeries) -> Dict[str, Any]:
            """单个 DICOM series 的 VLM 判读；返回 {series_id, finding|None, error|None,
            features, fallback_level, patient_context_used}"""
            out: Dict[str, Any] = {
                "series_id": ser.series_id,
                "finding": None,
                "error": None,
                "features": [],
                "fallback_level": "json",
            }
            iter_token = bind_context(series_id=ser.series_id[:24])
            try:
                xml_report = _find_matching_xml_report(raw_data.xml_documents, ser)
                image_paths = _select_images_for_vision(ser)
                video_paths = _select_videos_for_vision(ser)

                logger.info(
                    "vision_specialist.series begin",
                    extra={
                        "idx": idx,
                        "modality": ser.modality,
                        "n_images_selected": len(image_paths),
                        "n_videos_selected": len(video_paths),
                        "xml_report_chars": len(xml_report),
                    },
                )
                publish_event("vision.series.begin", {
                    "idx": idx,
                    "total": len(target_series),
                    "modality": ser.modality,
                    "series_id": ser.series_id,
                })

                system_prompt, text_parts, images = build_vision_messages(
                    series_id=ser.series_id,
                    modality=ser.modality,
                    body_part=ser.body_part,
                    series_description=ser.series_description,
                    manufacturer=ser.manufacturer,
                    image_paths=image_paths,
                    patient_context=patient_context,
                    xml_report_context=xml_report,
                )

                try:
                    resp: LLMResponse = await client.chat_multimodal_json(
                        system_prompt=system_prompt,
                        text_parts=text_parts,
                        image_paths=images,
                        video_paths=video_paths,
                        regex_fallbacks=REGEX_FALLBACKS_VISION,
                        json_schema=JSON_SCHEMA_VISION,
                        purpose=f"vision_specialist.series{idx}",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "vision_specialist.series LLM call failed",
                        extra={"idx": idx, "exc_type": type(exc).__name__},
                    )
                    out["error"] = make_error(
                        where=NODE_NAME,
                        kind="VisionLLMFailed",
                        message=f"{type(exc).__name__}: {str(exc)[:200]}",
                        severity="warn",
                        context={"series_id": ser.series_id, "modality": ser.modality},
                    )
                    return out

                out["fallback_level"] = resp.fallback_level

                finding = _parse_finding(
                    data=resp.data or {},
                    series=ser,
                    image_paths=image_paths,
                    fallback_level=resp.fallback_level,
                )
                if finding is None:
                    out["error"] = make_error(
                        where=NODE_NAME,
                        kind="VisionFindingUnparseable",
                        message=(
                            "cannot assemble DicomAiFinding at "
                            f"fallback={resp.fallback_level}"
                        ),
                        severity="warn",
                        context={"series_id": ser.series_id},
                    )
                    return out

                out["finding"] = finding
                out["features"] = _finding_to_features(finding, series=ser)

                logger.info(
                    "vision_specialist.series done",
                    extra={
                        "idx": idx,
                        "finding_id": finding.finding_id,
                        "n_quantitative": len(finding.quantitative),
                        "n_detected": len(finding.detected_findings),
                        "consistency": finding.consistency_with_xml_report,
                        "retrieval_blocked": finding.retrieval_blocked,
                        "fallback_level": resp.fallback_level,
                    },
                )
                publish_event("vision.series.done", {
                    "idx": idx,
                    "total": len(target_series),
                    "series_id": ser.series_id,
                    "finding_id": finding.finding_id,
                })
                return out
            finally:
                reset_context(iter_token)

        # 并发处理所有 series（LLMClient 全局 Semaphore 会限流）
        series_results = await asyncio.gather(
            *(_process_one_series(i, s) for i, s in enumerate(target_series)),
            return_exceptions=False,  # 内部已 catch，无需 return_exceptions
        )

        # 汇总：把结果按顺序合并到 new_series_list / new_features / errors / fallback_max
        for result in series_results:
            fallback_max = escalate_fallback(fallback_max, result.get("fallback_level", "json"))
            if result.get("error") is not None:
                errors.append(result["error"])
            finding = result.get("finding")
            if finding is not None:
                series_i = _find_series_index(new_series_list, result["series_id"])
                if series_i is not None:
                    ss = new_series_list[series_i]
                    new_series_list[series_i] = ss.model_copy(update={
                        "ai_findings": list(ss.ai_findings) + [finding],
                    })
                new_features.extend(result.get("features", []))

        # 组合返回 partial state
        # 重要：raw_data 需要用 model_copy 替换整个 dicom_series
        new_raw_data = raw_data.model_copy(update={"dicom_series": new_series_list})

        # ---- 处理 ECG image 资产（同事验证：ECG 图片是可判读输入）---------
        new_ecg_records, ecg_features, ecg_errors, fallback_max = await _process_ecg_records(
            client=client,
            raw_data=new_raw_data,
            patient_context=patient_context,
            fallback_max=fallback_max,
        )
        if new_ecg_records is not None:
            new_raw_data = new_raw_data.model_copy(update={"ecg_records": new_ecg_records})
            new_features.extend(ecg_features)
            errors.extend(ecg_errors)

        any_blocked = any(
            f.retrieval_blocked for s in new_series_list for f in s.ai_findings
        ) or any(
            f.retrieval_blocked
            for r in (new_ecg_records or raw_data.ecg_records)
            for f in getattr(r, "ai_findings", []) or []
        )

        # 2026-07-17：拼 findings 成 imaging narrative，供中栏"分源摘要"影像板块展示
        #   格式：`<modality/身体部位>：<narrative 首句>`，一份 series 一行
        #   ECG 单独一段（保留波形自然语言判读）
        imaging_narr_lines: list[str] = []
        for ser in new_series_list:
            for f in getattr(ser, "ai_findings", []) or []:
                modality = (getattr(f, "modality", None) or ser.modality or "影像").strip()
                body = (getattr(f, "body_part", None) or ser.body_part or "").strip()
                narr = (getattr(f, "narrative", None) or "").strip()
                if not narr:
                    continue
                # 只取 narr 首 2 句，避免中栏爆长
                first = " ".join(narr.replace("\n", " ").split())[:200]
                label = modality + (f"（{body}）" if body else "")
                imaging_narr_lines.append(f"{label}：{first}")
        for rec in (new_ecg_records or raw_data.ecg_records):
            for f in getattr(rec, "ai_findings", []) or []:
                narr = (getattr(f, "narrative", None) or "").strip()
                if not narr:
                    continue
                first = " ".join(narr.replace("\n", " ").split())[:200]
                imaging_narr_lines.append(f"心电波形：{first}")
        imaging_narrative = "\n".join(imaging_narr_lines).strip()

        logger.info(
            "vision_specialist.done",
            extra={
                "n_findings": sum(len(s.ai_findings) for s in new_series_list),
                "n_ecg_findings": sum(
                    len(getattr(r, "ai_findings", []) or [])
                    for r in (new_ecg_records or raw_data.ecg_records)
                ),
                "n_features_added": len(new_features),
                "any_blocked": any_blocked,
                "fallback_level_max_out": fallback_max,
                "n_errors": len(errors),
                "imaging_narr_chars": len(imaging_narrative),
            },
        )
        publish_event("vision.done", {
            "n_features": len(new_features),
            "any_blocked": bool(any_blocked),
        })

        partial: Dict[str, Any] = {
            "raw_data": new_raw_data,
            "features": new_features,
            "fallback_level_max": fallback_max,
            "updated_at": _utcnow_iso(),
        }
        # 若拼出了 imaging narrative，就写回 per_source_narrative（LangGraph
        # reducer 会 merge，不会覆盖其他 agent 写的 history/lab/exam 段）
        if imaging_narrative:
            partial["per_source_narrative"] = {"imaging": imaging_narrative}
        if any_blocked:
            partial["retrieval_blocked"] = True
        if errors:
            partial["errors"] = errors
        return partial
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _build_patient_context(raw_data: RawDataBundle, state: PatientState) -> str:
    """从 XML documents 里抽出患者上下文摘要（性别/年龄/科室/主诉一览）。"""

    parts: List[str] = []
    seen: set = set()
    for doc in raw_data.xml_documents:
        p = doc.parsed if isinstance(doc.parsed, dict) else {}
        patient = p.get("patient") if isinstance(p.get("patient"), dict) else {}
        enc = p.get("encounter") if isinstance(p.get("encounter"), dict) else {}
        gender = patient.get("gender")
        age = patient.get("age") if isinstance(patient.get("age"), dict) else None
        age_v = age.get("value") if age else None
        dept = enc.get("department") or enc.get("district")

        line_bits = []
        if gender:
            line_bits.append(str(gender))
        if age_v:
            line_bits.append(f"{age_v}岁")
        if dept and dept not in seen:
            line_bits.append(f"科室={dept}")
            seen.add(dept)
        if line_bits:
            snippet = "，".join(line_bits)
            if snippet not in seen:
                parts.append(snippet)
                seen.add(snippet)

    text = " | ".join(parts) or f"patient_id={state.get('patient_id') or '?'}"
    return text[:_PATIENT_CTX_MAX_CHARS]


def _find_matching_xml_report(
    docs: List[RawXmlDocument], series: RawDicomSeries
) -> str:
    """从 XML 检查报告里挑与本 series modality 匹配的一份，作为交叉验证上下文。

    匹配规则（宽松）：
    - modality=CR/DX/DR/XA/RF → 挑 doc.parsed.title 含 "X光" / "X线" / "DR" 的
    - modality=US            → 挑含 "超声"
    - modality=CT            → 挑含 "CT"
    - modality=MR            → 挑含 "MR" / "磁共振"
    - modality=ECG           → 挑含 "心电图"
    - 找不到匹配 → 空字符串（prompt 侧会写"(无对应 XML 报告)"）
    """

    keywords_map = {
        "CR": ("X光", "X线", "胸片", "DR"),
        "DX": ("X光", "X线", "胸片", "DR"),
        "DR": ("X光", "X线", "胸片", "DR"),
        "XA": ("X光", "X线", "血管造影"),
        "RF": ("X光", "X线", "透视"),
        "US": ("超声", "彩超", "Echo", "echocardiogram"),
        "CT": ("CT",),
        "MR": ("MR", "磁共振"),
        "MRI": ("MR", "磁共振"),
        "ECG": ("心电图",),
        "WAVEFORM": ("心电图", "波形"),
        "MG": ("乳腺", "钼靶"),
        "PT": ("PET",),
        "NM": ("核医学",),
    }
    keywords = keywords_map.get((series.modality or "").upper(), ())
    if not keywords:
        return ""

    matched: List[str] = []
    for doc in docs:
        p = doc.parsed if isinstance(doc.parsed, dict) else {}
        title = str(p.get("title") or doc.doc_type or "")
        source_path = str(doc.source_path or "")
        if not any(k in title or k in source_path for k in keywords):
            continue
        matched.append(_extract_report_text(doc))

    if not matched:
        return ""
    combined = "\n\n---\n\n".join(m for m in matched if m)
    return combined[:_XML_REPORT_MAX_CHARS]


def _extract_report_text(doc: RawXmlDocument) -> str:
    """从检查报告的 sections 里抽出关键文本（客观所见 + 主观提示 + 检查方法）。"""

    p = doc.parsed if isinstance(doc.parsed, dict) else {}
    sections = p.get("sections") or []
    key_display_names = {
        "检查报告结果-客观所见",
        "检查报告结果-主观提示",
        "检查方法名称",
        "检验方法名称",
    }
    lines: List[str] = []
    title = p.get("title") or doc.doc_type
    if title:
        lines.append(f"## {title}")

    for sec in sections:
        for e in (sec.get("entries") or []):
            display = e.get("code_display") or ""
            if display in key_display_names:
                v = e.get("value")
                if v and str(v).strip():
                    lines.append(f"- {display}: {v}")
    return "\n".join(lines)


def _select_images_for_vision(series: RawDicomSeries) -> List[str]:
    """挑本 series 送 VLM 的图片 —— 每个 kind 各挑几张，避免同类冗余。

    优先 kind=still，其次 grid，其次 keyframe；上限 _MAX_IMAGES_PER_SERIES 张。
    """

    stills = [a.path for a in series.image_assets if a.kind == "still"]
    grids = [a.path for a in series.image_assets if a.kind == "grid"]
    keyframes = [a.path for a in series.image_assets if a.kind == "keyframe"]

    selected: List[str] = []
    # 均衡采样：先放 6 张 stills，再放 4 张 grids，其余用 keyframes 填
    selected.extend(stills[:8])
    if len(selected) < _MAX_IMAGES_PER_SERIES:
        selected.extend(grids[: _MAX_IMAGES_PER_SERIES - len(selected)])
    if len(selected) < _MAX_IMAGES_PER_SERIES:
        selected.extend(keyframes[: _MAX_IMAGES_PER_SERIES - len(selected)])

    return selected[:_MAX_IMAGES_PER_SERIES]


def _select_videos_for_vision(series: RawDicomSeries) -> List[str]:
    """挑本 series 送 VLM 的视频（当前仅超声 cine MP4，最多 2 段）。"""

    # 只挑存在文件的路径
    paths: List[str] = []
    for v in series.video_assets or []:
        if not v.path:
            continue
        paths.append(v.path)
    return paths[:2]


def _parse_finding(
    *,
    data: Dict[str, Any],
    series: RawDicomSeries,
    image_paths: List[str],
    fallback_level: str,
) -> Optional[DicomAiFinding]:
    """LLM 返回 dict → :class:`DicomAiFinding`；支持 strict / regex / markdown。"""

    if not isinstance(data, dict):
        return None

    # markdown 兜底：narrative = 原文
    if fallback_level == "markdown" and "_raw_markdown" in data:
        narrative = str(data.get("_raw_markdown", ""))[:1500]
        if not narrative.strip():
            return None
        return _make_finding(
            series=series,
            narrative=narrative,
            image_paths=image_paths,
            quantitative=[],
            detected_findings=[],
            consistency=None,
            retrieval_blocked=True,
            blocked_reason="LLM markdown fallback (structured output failed)",
        )

    narrative = str(data.get("narrative") or "").strip()
    if not narrative:
        return None

    # regex 兜底：quantitative_raw / detected_findings_raw 需要二次 loads
    quantitative_list = data.get("quantitative")
    if quantitative_list is None:
        quantitative_list = _try_load_list(data.get("quantitative_raw"))
    detected_list = data.get("detected_findings")
    if detected_list is None:
        detected_list = _try_load_list(data.get("detected_findings_raw"))

    quantitative = _normalize_quantitative(quantitative_list)
    detected = _normalize_detected(detected_list)
    consistency = data.get("consistency_with_xml_report")
    if consistency not in {"consistent", "extends", "conflicts", "no_report", None}:
        consistency = None
    blocked = bool(data.get("retrieval_blocked") in (True, "true", "True"))
    blocked_reason = data.get("blocked_reason") if blocked else None

    return _make_finding(
        series=series,
        narrative=narrative,
        image_paths=image_paths,
        quantitative=quantitative,
        detected_findings=detected,
        consistency=consistency,
        retrieval_blocked=blocked,
        blocked_reason=str(blocked_reason) if blocked_reason else None,
    )


def _make_finding(
    *,
    series: RawDicomSeries,
    narrative: str,
    image_paths: List[str],
    quantitative: List[Dict[str, Any]],
    detected_findings: List[Dict[str, Any]],
    consistency: Optional[str],
    retrieval_blocked: bool,
    blocked_reason: Optional[str],
) -> DicomAiFinding:
    fid = _stable_finding_id(series.series_id, narrative)
    return DicomAiFinding(
        finding_id=fid,
        series_id=series.series_id,
        modality=series.modality,
        body_part=series.body_part,
        narrative=narrative,
        quantitative=quantitative,
        detected_findings=detected_findings,
        consistency_with_xml_report=consistency,
        source_image_paths=list(image_paths),
        retrieval_blocked=retrieval_blocked,
        blocked_reason=blocked_reason,
    )


def _stable_finding_id(series_id: str, narrative: str) -> str:
    """生成稳定 finding_id = 'img_' + sha1(series_id + narrative[:200])[:12]。"""

    h = hashlib.sha1((str(series_id) + narrative[:200]).encode("utf-8")).hexdigest()
    return f"img_{h[:12]}"


def _try_load_list(raw: Any) -> List[Any]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            v = json.loads(raw)
            if isinstance(v, list):
                return v
        except json.JSONDecodeError:
            pass
    return []


def _normalize_quantitative(items: Any) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        metric = str(it.get("metric") or "").strip()
        if not metric:
            continue
        result.append({
            "metric": metric,
            "value": it.get("value"),
            "unit": it.get("unit"),
            "reference_range": it.get("reference_range"),
            "abnormality": (it.get("abnormality") or "unknown"),
        })
    return result


def _normalize_detected(items: Any) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        cat = str(it.get("category") or "").strip()
        narr = str(it.get("narrative") or "").strip()
        if not cat and not narr:
            continue
        result.append({
            "category": cat or "other",
            "location": it.get("location"),
            "severity": it.get("severity"),
            "narrative": narr,
        })
    return result


def _find_series_index(series_list: List[RawDicomSeries], series_id: str) -> Optional[int]:
    for i, s in enumerate(series_list):
        if s.series_id == series_id:
            return i
    return None


def _finding_to_features(
    finding: DicomAiFinding, *, series: RawDicomSeries
) -> List[ClinicalFeature]:
    """把 DicomAiFinding 派生为 :class:`ClinicalFeature`（source=imaging）。

    生成规则：
    - 每个 quantitative 项 → 一条 feature（如"心胸比 = 0.49"）
    - 每个 detected_findings 项 → 一条 feature（如"节段性室壁运动异常"）
    - narrative 太笼统，不单独派生（避免与检查报告重复）
    """

    specialty = _modality_to_specialty(series.modality)
    features: List[ClinicalFeature] = []

    for q in finding.quantitative or []:
        metric = q.get("metric")
        if not metric:
            continue
        value = q.get("value")
        features.append(ClinicalFeature(
            specialty=specialty,
            source="imaging",
            name=str(metric),
            value=str(value) if value is not None else None,
            unit=q.get("unit"),
            reference_range=q.get("reference_range"),
            abnormality=(q.get("abnormality") or "unknown"),
            severity=None,
            evidence_anchor=f"dicom:{finding.finding_id}",
        ))

    for d in finding.detected_findings or []:
        name = d.get("narrative") or d.get("category")
        if not name:
            continue
        features.append(ClinicalFeature(
            specialty=specialty,
            source="imaging",
            name=str(name)[:80],
            value=None,
            unit=None,
            reference_range=None,
            abnormality="abnormal",
            severity=d.get("severity"),
            evidence_anchor=f"dicom:{finding.finding_id}",
        ))

    return features


def _modality_to_specialty(modality: str) -> str:
    m = (modality or "").upper()
    if m in {"CR", "DX", "DR", "RF"}:
        return "respiratory"
    if m == "US":
        return "cardiology"    # 主要用于心脏超声，具体病例可再细化
    if m == "CT":
        return "general"
    if m in {"MR", "MRI"}:
        return "neurology"
    if m in {"ECG", "WAVEFORM"}:
        return "cardiology"
    if m == "MG":
        return "oncology"
    if m in {"PT", "PET"}:
        return "oncology"
    if m == "NM":
        return "general"
    if m == "WSI":
        return "pathology"
    if m == "PDF":
        # PDF 是 render 后的文本图（扫描版体检报告/病历）
        return "general"
    if m == "OTHER":
        # 普通位图（PNG/JPG/BMP）：无 modality 信息，交给 general
        return "general"
    return "general"


# ---------------------------------------------------------------------------
# ECG image_assets：走同一多模态 LLM 调用（复用 DICOM prompt），
# 结果落到 :class:`EcgAiFinding` 并派生 ClinicalFeature(source=ecg)
# ---------------------------------------------------------------------------
async def _process_ecg_records(
    *,
    client,
    raw_data: RawDataBundle,
    patient_context: str,
    fallback_max: str,
) -> tuple[Optional[List[RawEcgRecord]], List[ClinicalFeature], List[Any], str]:
    """遍历 raw_data.ecg_records 中含 image_assets 的记录，用多模态 LLM 判读。

    Returns
    -------
    (new_ecg_records | None, features, errors, fallback_max)
        new_ecg_records=None 表示没有可处理的 ECG（未变更 raw_data）
    """

    target: List[tuple[int, RawEcgRecord]] = [
        (i, r) for i, r in enumerate(raw_data.ecg_records) if r.image_assets
    ]
    if not target:
        return None, [], [], fallback_max

    logger.info(
        "vision_specialist.ecg begin",
        extra={
            "n_records_with_images": len(target),
            "n_images_total": sum(len(r.image_assets) for _, r in target),
        },
    )

    new_records = list(raw_data.ecg_records)
    features: List[ClinicalFeature] = []
    errors: List[Any] = []

    # 找 ECG 相关 XML 报告（可以复用 DICOM 通路里的 keyword 匹配）
    ecg_xml_report = _find_ecg_xml_report(raw_data.xml_documents)

    async def _process_one_ecg(idx: int, rec: RawEcgRecord) -> Dict[str, Any]:
        """单个 ECG 记录的 VLM 判读；返回 {idx, finding, error, features, fallback_level}"""

        out: Dict[str, Any] = {
            "idx": idx,
            "finding": None,
            "error": None,
            "features": [],
            "fallback_level": "json",
        }
        iter_token = bind_context(ecg_record_id=rec.record_id[:24])
        try:
            image_paths = [a.path for a in rec.image_assets][:_MAX_IMAGES_PER_SERIES]
            first_asset = rec.image_assets[0]
            desc_bits = ["Standard 12-lead ECG"]
            if first_asset.duration_seconds:
                desc_bits.append(f"{first_asset.duration_seconds:.1f}s")
            if first_asset.sampling_frequency_hz:
                desc_bits.append(f"{first_asset.sampling_frequency_hz:.0f}Hz")
            series_description = " · ".join(desc_bits)

            logger.info(
                "vision_specialist.ecg record begin",
                extra={
                    "idx": idx,
                    "record_id": rec.record_id,
                    "n_images_selected": len(image_paths),
                    "xml_report_chars": len(ecg_xml_report),
                },
            )
            publish_event("vision.ecg.begin", {
                "idx": idx,
                "total": len(target),
                "record_id": rec.record_id,
            })

            system_prompt, text_parts, images = build_vision_messages(
                series_id=rec.record_id,
                modality="ECG",
                body_part="heart",
                series_description=series_description,
                manufacturer=None,
                image_paths=image_paths,
                patient_context=patient_context,
                xml_report_context=ecg_xml_report,
            )

            try:
                resp: LLMResponse = await client.chat_multimodal_json(
                    system_prompt=system_prompt,
                    text_parts=text_parts,
                    image_paths=images,
                    regex_fallbacks=REGEX_FALLBACKS_VISION,
                    json_schema=JSON_SCHEMA_VISION,
                    purpose=f"vision_specialist.ecg{idx}",
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "vision_specialist.ecg LLM call failed",
                    extra={"idx": idx, "exc_type": type(exc).__name__},
                )
                out["error"] = make_error(
                    where=NODE_NAME,
                    kind="EcgVisionLLMFailed",
                    message=f"{type(exc).__name__}: {str(exc)[:200]}",
                    severity="warn",
                    context={"record_id": rec.record_id},
                )
                return out

            out["fallback_level"] = resp.fallback_level

            finding = _parse_ecg_finding(
                data=resp.data or {},
                record=rec,
                image_paths=image_paths,
                fallback_level=resp.fallback_level,
            )
            if finding is None:
                out["error"] = make_error(
                    where=NODE_NAME,
                    kind="EcgVisionFindingUnparseable",
                    message=(
                        "cannot assemble EcgAiFinding at "
                        f"fallback={resp.fallback_level}"
                    ),
                    severity="warn",
                    context={"record_id": rec.record_id},
                )
                return out

            out["finding"] = finding
            out["features"] = _ecg_finding_to_features(finding)

            logger.info(
                "vision_specialist.ecg record done",
                extra={
                    "idx": idx,
                    "finding_id": finding.finding_id,
                    "n_quantitative": len(finding.quantitative),
                    "n_detected": len(finding.detected_findings),
                    "retrieval_blocked": finding.retrieval_blocked,
                    "fallback_level": resp.fallback_level,
                },
            )
            publish_event("vision.ecg.done", {
                "idx": idx,
                "total": len(target),
                "record_id": rec.record_id,
                "finding_id": finding.finding_id,
            })
            return out
        finally:
            reset_context(iter_token)

    # 并发处理所有 ECG 记录（LLMClient 全局 Semaphore 会限流）
    ecg_results = await asyncio.gather(
        *(_process_one_ecg(idx, rec) for idx, rec in target),
    )

    # 汇总：结果按 idx 合并回 new_records
    for result in ecg_results:
        fallback_max = escalate_fallback(fallback_max, result.get("fallback_level", "json"))
        if result.get("error") is not None:
            errors.append(result["error"])
        finding = result.get("finding")
        if finding is not None:
            i = result["idx"]
            rec = new_records[i]
            new_records[i] = rec.model_copy(update={
                "ai_findings": list(rec.ai_findings) + [finding],
            })
            features.extend(result.get("features", []))

    return new_records, features, errors, fallback_max


def _find_ecg_xml_report(docs: List[RawXmlDocument]) -> str:
    """挑出 ECG 相关 XML 报告作为多模态判读的交叉验证上下文。"""

    keywords = ("心电图", "心电", "ECG", "EKG", "波形")
    matched: List[str] = []
    for doc in docs:
        p = doc.parsed if isinstance(doc.parsed, dict) else {}
        title = str(p.get("title") or doc.doc_type or "")
        source_path = str(doc.source_path or "")
        if not any(k in title or k in source_path for k in keywords):
            continue
        matched.append(_extract_report_text(doc))
    if not matched:
        return ""
    combined = "\n\n---\n\n".join(m for m in matched if m)
    return combined[:_XML_REPORT_MAX_CHARS]


def _parse_ecg_finding(
    *,
    data: Dict[str, Any],
    record: RawEcgRecord,
    image_paths: List[str],
    fallback_level: str,
) -> Optional[EcgAiFinding]:
    """LLM 返回 dict → :class:`EcgAiFinding`；结构对齐 DicomAiFinding。"""

    if not isinstance(data, dict):
        return None

    if fallback_level == "markdown" and "_raw_markdown" in data:
        narrative = str(data.get("_raw_markdown", ""))[:1500]
        if not narrative.strip():
            return None
        return _make_ecg_finding(
            record=record,
            narrative=narrative,
            image_paths=image_paths,
            quantitative=[],
            detected_findings=[],
            consistency=None,
            retrieval_blocked=True,
            blocked_reason="LLM markdown fallback (structured output failed)",
        )

    narrative = str(data.get("narrative") or "").strip()
    if not narrative:
        return None

    quantitative_list = data.get("quantitative")
    if quantitative_list is None:
        quantitative_list = _try_load_list(data.get("quantitative_raw"))
    detected_list = data.get("detected_findings")
    if detected_list is None:
        detected_list = _try_load_list(data.get("detected_findings_raw"))

    quantitative = _normalize_quantitative(quantitative_list)
    detected = _normalize_detected(detected_list)
    consistency = data.get("consistency_with_xml_report")
    if consistency not in {"consistent", "extends", "conflicts", "no_report", None}:
        consistency = None
    blocked = bool(data.get("retrieval_blocked") in (True, "true", "True"))
    blocked_reason = data.get("blocked_reason") if blocked else None

    return _make_ecg_finding(
        record=record,
        narrative=narrative,
        image_paths=image_paths,
        quantitative=quantitative,
        detected_findings=detected,
        consistency=consistency,
        retrieval_blocked=blocked,
        blocked_reason=str(blocked_reason) if blocked_reason else None,
    )


def _make_ecg_finding(
    *,
    record: RawEcgRecord,
    narrative: str,
    image_paths: List[str],
    quantitative: List[Dict[str, Any]],
    detected_findings: List[Dict[str, Any]],
    consistency: Optional[str],
    retrieval_blocked: bool,
    blocked_reason: Optional[str],
) -> EcgAiFinding:
    fid = _stable_ecg_finding_id(record.record_id, narrative)
    return EcgAiFinding(
        finding_id=fid,
        record_id=record.record_id,
        narrative=narrative,
        quantitative=quantitative,
        detected_findings=detected_findings,
        consistency_with_xml_report=consistency,
        source_image_paths=list(image_paths),
        retrieval_blocked=retrieval_blocked,
        blocked_reason=blocked_reason,
    )


def _stable_ecg_finding_id(record_id: str, narrative: str) -> str:
    """生成稳定 finding_id = 'ecg_' + sha1(record_id + narrative[:200])[:12]。"""

    h = hashlib.sha1((str(record_id) + narrative[:200]).encode("utf-8")).hexdigest()
    return f"ecg_{h[:12]}"


def _ecg_finding_to_features(finding: EcgAiFinding) -> List[ClinicalFeature]:
    """把 EcgAiFinding 派生为 :class:`ClinicalFeature`。

    ⚠ 2026-07-17 起 source 从 ``"ecg"`` 改为 ``"imaging"``，与 4 板块
    (history/lab/exam/imaging) 契约一致；ECG 波形/图像属于"医学影像"大类，
    与文字心电图报告（走 exam_specialist）区分。
    """

    specialty = "cardiology"
    result: List[ClinicalFeature] = []

    for q in finding.quantitative or []:
        metric = q.get("metric")
        if not metric:
            continue
        value = q.get("value")
        result.append(ClinicalFeature(
            specialty=specialty,
            source="imaging",
            name=str(metric),
            value=str(value) if value is not None else None,
            unit=q.get("unit"),
            reference_range=q.get("reference_range"),
            abnormality=(q.get("abnormality") or "unknown"),
            severity=None,
            evidence_anchor=f"ecg:{finding.finding_id}",
        ))

    for d in finding.detected_findings or []:
        name = d.get("narrative") or d.get("category")
        if not name:
            continue
        result.append(ClinicalFeature(
            specialty=specialty,
            source="imaging",
            name=str(name)[:80],
            value=None,
            unit=None,
            reference_range=None,
            abnormality="abnormal",
            severity=d.get("severity"),
            evidence_anchor=f"ecg:{finding.finding_id}",
        ))

    return result


__all__ = ["vision_specialist_node", "NODE_NAME"]
