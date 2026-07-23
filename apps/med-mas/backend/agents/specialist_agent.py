"""
backend.agents.specialist_agent
-------------------------------

Specialist Agents（专科智能体集群）。对标 ARCHITECTURE.md §三：

    "并行触发。基于 XML 中的客观所见，提取精简的异常特征画像
     （如：异常检验指标靶点提取）。"

实现策略
~~~~~~~~
- v1 默认走 **单次全科抽取**：一次 LLM 调用产出所有科室的异常，
  成本可控、时延低，避免为每个科室独立发一次调用。
- 保留 :func:`_build_raw_summary` 与 :func:`_run_llm` 拆分，未来可
  轻易切换到"按科室并发多次调用"实现（LangGraph 支持 fan-out）。

铁律
~~~~
- 所有 LLM 调用走 :func:`get_llm_client`，禁止直接使用 openai SDK。
- 所有 prompt 从 :mod:`backend.prompts.specialist_prompt` 加载。
- 任何解析失败都记入 :class:`ErrorLog`，不静默；若最终无有效
  features，Orchestrator 层会据此决定后续路由。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from backend.core.event_bus import publish_event
from backend.core.state import (
    ClinicalFeature,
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
from backend.prompts.specialist_prompt import (
    JSON_SCHEMA_SPECIALIST,
    REGEX_FALLBACKS_SPECIALIST,
    build_specialist_messages,
)
from backend.utils.llm_client import LLMResponse, get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "specialist"

# 单条 raw_summary 的字符上限。上限之内会按 section 边界截断，不会截断
# 到句子中间；上限外的信息会被丢弃。团队常量清单里 122B 上下文
# 131072 tokens，24000 字符（≈ 12000 tokens）远远安全。
_RAW_SUMMARY_MAX_CHARS = 24000
# 单条 evidence.snippet / CDATA 长文本硬上限（防止一份现病史吃掉全部预算）。
_LONG_TEXT_MAX_CHARS = 2000


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 节点入口
# ---------------------------------------------------------------------------
async def specialist_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：从 raw_data 抽取异常特征。"""

    token = bind_context(
        node=NODE_NAME,
        agent="specialist_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        raw_data = state.get("raw_data")
        patient_id = state.get("patient_id") or "unknown"

        logger.info(
            "specialist.begin",
            extra={
                "has_raw_data": raw_data is not None,
                "n_xml": len(raw_data.xml_documents) if isinstance(raw_data, RawDataBundle) else 0,
                "n_dicom": len(raw_data.dicom_series) if isinstance(raw_data, RawDataBundle) else 0,
                "n_ecg": len(raw_data.ecg_records) if isinstance(raw_data, RawDataBundle) else 0,
            },
        )
        publish_event("specialist.begin", {})

        if not isinstance(raw_data, RawDataBundle):
            logger.error("specialist.raw_data invalid")
            return _fail(
                reason="specialist: raw_data invalid",
                error=make_error(
                    where=NODE_NAME,
                    kind="RawDataInvalid",
                    message="raw_data is not RawDataBundle",
                    severity="critical",
                ),
            )

        raw_summary = _build_raw_summary(raw_data)
        if not raw_summary.strip():
            logger.error("specialist.raw_summary empty")
            return _fail(
                reason="specialist: empty raw summary",
                error=make_error(
                    where=NODE_NAME,
                    kind="RawSummaryEmpty",
                    message="failed to build any textual summary from raw_data",
                    severity="warn",
                ),
            )
        logger.info(
            "specialist.raw_summary built",
            extra={"summary_chars": len(raw_summary)},
        )

        # 报告类型白名单（仅文件名/模态元数据）→ 注入 prompt；展示归类只消费 LLM 输出
        catalog = build_report_catalog(raw_data)
        catalog_block = format_catalog_for_prompt(catalog)
        logger.info(
            "specialist.report_catalog",
            extra={
                "lab": catalog.get("lab"),
                "exam": catalog.get("exam"),
                "imaging": catalog.get("imaging"),
            },
        )

        response, features, parse_errors = await _run_llm(
            patient_id=patient_id,
            raw_summary=raw_summary,
            catalog_block=catalog_block,
        )

        # 分源摘要：只根据 LLM 结果组装；白名单外 →「其他」
        per_source = assemble_per_source_narrative(
            _extract_per_source_narrative_raw(response),
            catalog,
        )
        logger.info(
            "specialist.per_source_narrative assembled",
            extra={
                "keys": list(per_source.keys()),
                "history_chars": len(per_source.get("history") or ""),
                "lab_chars": len(per_source.get("lab") or ""),
            },
        )

        # ---- 结果汇总 ----------------------------------------------------
        current_max_fallback = state.get("fallback_level_max", "json")
        new_max_fallback = escalate_fallback(current_max_fallback, response.fallback_level)

        logger.info(
            "specialist.done",
            extra={
                "feature_count": len(features),
                "llm_attempts": response.attempts,
                "llm_latency_ms": response.latency_ms,
                "fallback_level": response.fallback_level,
                "fallback_level_max": new_max_fallback,
                "parse_errors": len(parse_errors),
                "specialties": sorted({f.specialty for f in features}) if features else [],
                "per_source_keys": list(per_source.keys()),
            },
        )
        publish_event("specialist.done", {
            "feature_count": len(features),
            "specialties": sorted({f.specialty for f in features}) if features else [],
        })

        partial: Dict[str, Any] = {
            "status": "features_extracted" if features else "features_extracted",
            "updated_at": _utcnow_iso(),
            "features": features,
            "per_source_narrative": per_source,
            "fallback_level_max": new_max_fallback,
        }
        if parse_errors:
            partial["errors"] = parse_errors
        if not features:
            # 未抽出任何特征：交给 workflow 决定是否人工介入
            partial["errors"] = partial.get("errors", []) + [
                make_error(
                    where=NODE_NAME,
                    kind="NoFeatureExtracted",
                    message="LLM returned zero features; downstream may lack targets",
                    severity="warn",
                    context={"fallback_level": response.fallback_level},
                )
            ]
        return partial
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 帮助函数
# ---------------------------------------------------------------------------
def _build_raw_summary(raw: RawDataBundle) -> str:
    """把 RawDataBundle 拍平成 prompt 可读的中文文本。

    该函数是 Specialist 的 **数据契约层**：把 parser 输出的结构化数据
    渲染为按语义分块、可读性强的中文段落，交给 122B 抽异常特征。

    ‼️ 分块与 ``per_source_narrative`` 的 4 个 key **逐一对应、互斥**，
    每个模块用 ``【N. XXX（对应 narrative.key）】`` 固定标记包裹，
    LLM 只需按标记归类，不需要自己判断一条信息该分到哪一类：

        【1. 病史（对应 history）】   入院记录/病历文书 + 患者上下文
        【2. 检验（对应 lab）】       检验报告化验数值
        【3. 检查报告（对应 exam）】  放射/超声/心电的**文字报告结论**
        【4. 医学影像（对应 imaging）】DICOM 原始影像 + 心电原始波形/图像
                                      （含 AI 视觉/ECG 判读，若有）

    超出上限时按 section 边界截断而非中间。
    """

    parts: List[str] = []

    # ---- XML 文书分组 --------------------------------------------------
    admit_docs = []       # 入院记录 / 病历
    exam_docs = []        # 检查报告：X 光 / 超声 / 心电文字报告
    lab_docs = []         # 检验报告：化验数据
    other_docs = []

    for doc in raw.xml_documents:
        doc_type = (doc.doc_type or "").upper()
        title = (doc.parsed.get("title") or "").strip()
        if "C0034" in doc_type or "入院" in title or "病历" in title:
            admit_docs.append(doc)
        elif "C0006" in doc_type or "C0007" in doc_type or "检查" in title:
            # C0006 = 检查报告 (X光/超声/心电), C0007 = 检验报告
            # 但 C0007 可能出现在检查报告目录，靠 source_path 判分
            src = (doc.source_path or "")
            if "检验" in src:
                lab_docs.append(doc)
            else:
                exam_docs.append(doc)
        elif "检验" in title or "STUDIES" in doc_type.upper():
            lab_docs.append(doc)
        else:
            other_docs.append(doc)

    # ═══ 模块 1/4：病史（history）══════════════════════════════════════
    # 患者上下文 + 入院记录/病历文书 + 未归类的"其他文书"一并归入病史模块，
    # 避免 other_docs 单独成一个游离分节，混淆 LLM 的四分类。
    parts.append("【1. 病史（对应 narrative.history）】")
    patient_ctx = _merge_patient_context(raw.xml_documents)
    if patient_ctx:
        parts.append(patient_ctx)
    if admit_docs:
        for doc in admit_docs:
            parts.append(_render_document(doc))
    if other_docs:
        parts.append("── 其他文书 ──")
        for doc in other_docs:
            parts.append(_render_document(doc))
    if not patient_ctx and not admit_docs and not other_docs:
        parts.append("（本次未提供病史文书）")

    # ═══ 模块 2/4：检验（lab）═══════════════════════════════════════════
    parts.append("\n【2. 检验（对应 narrative.lab）】")
    if lab_docs:
        for doc in lab_docs:
            parts.append(_render_document(doc))
    else:
        parts.append("（本次未提供检验报告）")

    # ═══ 模块 3/4：检查报告（exam）—— 放射/超声/心电的文字报告结论 ════════
    # 与模块 4 的边界：本模块只放"人写的文字报告"，不放 DICOM 原始影像/
    # 心电原始波形数据 —— 那些属于模块 4，即便描述的是同一次检查。
    parts.append("\n【3. 检查报告（对应 narrative.exam；放射/超声/心电的文字报告结论，"
                 "不含原始影像数据本身）】")
    if exam_docs:
        for doc in exam_docs:
            parts.append(_render_document(doc))
    else:
        parts.append("（本次未提供检查报告文字结论）")

    # ═══ 模块 4/4：医学影像（imaging）—— DICOM 原始数据 + 心电原始波形 ═══
    # 与模块 3 的边界：本模块只放"机器产出的原始影像/波形数据及其 AI 判读"，
    # 不放医生撰写的文字报告结论 —— 那些属于模块 3。
    parts.append("\n【4. 医学影像（对应 narrative.imaging；DICOM 原始影像数据 + "
                 "心电原始波形/图像，含 AI 视觉/ECG 判读，不含文字报告结论）】")
    has_imaging = bool(raw.dicom_series or raw.ecg_records)
    if raw.dicom_series:
        for i, ser in enumerate(raw.dicom_series, start=1):
            parts.append(_render_dicom_series(i, ser))
    if raw.ecg_records:
        for i, rec in enumerate(raw.ecg_records, start=1):
            parts.append(_render_ecg_record(i, rec))
    if not has_imaging:
        parts.append("（本次未提供医学影像/心电原始数据）")

    # section 边界式截断
    return _clip_by_boundary(parts, _RAW_SUMMARY_MAX_CHARS)


def _clip_by_boundary(parts: List[str], limit: int) -> str:
    """按 parts 边界拼接，超上限时截断到最近的 part，不切断句子。"""

    text = "\n".join(parts).strip()
    if len(text) <= limit:
        return text

    logger.warning(
        "specialist.raw_summary truncated",
        extra={"original_chars": len(text), "kept_chars": limit},
    )

    accumulated: List[str] = []
    total = 0
    for p in parts:
        if total + len(p) + 1 > limit:
            break
        accumulated.append(p)
        total += len(p) + 1

    return "\n".join(accumulated).strip() + "\n... [truncated] ..."


def _merge_patient_context(docs) -> str:
    """从所有 XML 合并出统一的患者/就诊上下文摘要（去重）。"""

    inpatient_no = None
    outpatient_no = None
    gender = None
    age = None
    marital = None
    ethnic = None
    occupation = None
    department = None
    district = None
    bed_no = None
    ward_no = None
    admission_time = None

    for doc in docs:
        p = doc.parsed.get("patient") or {}
        e = doc.parsed.get("encounter") or {}
        inpatient_no = inpatient_no or p.get("inpatient_no")
        outpatient_no = outpatient_no or p.get("outpatient_no")
        gender = gender or p.get("gender")
        age_dict = p.get("age") if isinstance(p.get("age"), dict) else None
        if age is None and age_dict:
            age = age_dict.get("value")
        marital = marital or p.get("marital")
        ethnic = ethnic or p.get("ethnic")
        occupation = occupation or p.get("occupation")
        department = department or e.get("department")
        district = district or e.get("district")
        bed_no = bed_no or e.get("bed_no")
        ward_no = ward_no or e.get("ward_no")
        admission_time = admission_time or e.get("admission_time")

    if not any([inpatient_no, gender, age, department]):
        return ""

    demo_parts = []
    if gender:
        demo_parts.append(str(gender))
    if age:
        demo_parts.append(f"{age}岁")
    if marital:
        demo_parts.append(str(marital))
    if ethnic:
        demo_parts.append(str(ethnic))
    if occupation:
        demo_parts.append(str(occupation))
    demo = "，".join(demo_parts)

    lines = []
    if inpatient_no:
        lines.append(f"住院号: {inpatient_no}")
    if outpatient_no and outpatient_no != inpatient_no:
        lines.append(f"门诊号: {outpatient_no}")
    if demo:
        lines.append(f"人口学: {demo}")
    if department or district:
        lines.append(f"科室/病区: {department or ''}{('/' + district) if district and district != department else ''}")
    if admission_time:
        lines.append(f"入院时间: {admission_time}")
    if bed_no or ward_no:
        lines.append(f"病房/病床: {ward_no or '?'}/{bed_no or '?'}")

    return "\n".join(lines)


def _render_document(doc) -> str:
    """把一份 XML 文档渲染成结构化中文块。"""

    lines: List[str] = []
    p = doc.parsed
    title = p.get("title") or p.get("doc_type") or "unknown"
    lines.append(f"─── 【{title}】 doc_id={doc.doc_id} ───")

    for sec in p.get("sections") or []:
        section_block = _render_section(sec)
        if section_block:
            lines.append(section_block)

    return "\n".join(lines)


def _render_section(sec: Dict[str, Any]) -> str:
    """渲染单个 section：优先判定是否为化验型（含 CLUSTER organizer）。"""

    entries = sec.get("entries") or []
    if not entries and not sec.get("text"):
        return ""

    title = sec.get("title") or sec.get("code_display") or sec.get("code") or "(章节)"

    # 是否为化验章节：只有 STUDIES SUMMARY 章节里含 CLUSTER 才算
    is_lab_section = (
        (sec.get("code_display") or "") == "STUDIES SUMMARY"
        and any(
            e.get("kind") == "organizer" and e.get("class_code") == "CLUSTER"
            for e in entries
        )
    )

    if is_lab_section:
        content_lines = _render_lab_section(entries)
    else:
        content_lines = _render_generic_section(entries, sec)

    # 全空段跳过
    real_lines = [ln for ln in content_lines if ln and ln.strip()]
    if not real_lines:
        return ""

    return f"## {title}\n" + "\n".join(f"  {ln}" for ln in real_lines)


def _render_lab_section(entries: List[Dict[str, Any]]) -> List[str]:
    """化验型 section：单值 observation 汇总 + 每个 CLUSTER 展平。"""

    lines: List[str] = []
    method = None
    category = None
    labs: List[Dict[str, Any]] = []
    other_obs_lines: List[str] = []

    for e in entries:
        kind = e.get("kind")
        if kind == "observation":
            cd = e.get("code_display") or ""
            if cd == "检验方法名称":
                method = e.get("value")
            elif cd == "检验类别":
                category = e.get("value")
            else:
                rendered = _render_entry(e)
                if rendered:
                    other_obs_lines.append(rendered)
        elif kind == "organizer" and e.get("class_code") == "CLUSTER":
            labs.append(e.get("flattened") or {})

    if method:
        header = f"检验方法: {method}"
        if category and category not in ("无", None, ""):
            header += f" ({category})"
        lines.append(header)

    if labs:
        lines.append("化验结果:")
        for f in labs:
            item = f.get("item_code") or f.get("item_code_id") or "?"
            val = f.get("value") if f.get("value") is not None else "?"
            unit = f.get("unit") or ""
            specimen = f.get("specimen") or ""
            extras = [specimen] if specimen else []
            extra_str = f" ({', '.join(extras)})" if extras else ""
            lines.append(f"  · {item} = {val}{' ' + unit if unit else ''}{extra_str}")

    lines.extend(other_obs_lines)
    return lines


def _render_generic_section(entries: List[Dict[str, Any]], sec: Dict[str, Any]) -> List[str]:
    """通用 section 渲染：递归每个 entry。"""

    lines: List[str] = []
    for e in entries:
        rendered = _render_entry(e)
        if rendered:
            lines.append(rendered)
    if sec.get("text"):
        lines.append(sec["text"])
    return lines


def _render_entry(entry: Dict[str, Any], indent: int = 0) -> str:
    """把一条 entry 渲染成 1~N 行中文。"""

    kind = entry.get("kind")
    prefix = "  " * indent

    if kind == "observation":
        display = entry.get("code_display") or entry.get("code") or "?"
        val = entry.get("value")
        unit = entry.get("unit") or ""
        vtype = entry.get("value_type")

        # BL：True/False → 是/否
        if vtype == "BL":
            val_str = "是" if val is True else ("否" if val is False else "?")
        elif vtype == "CD":
            cd_disp = entry.get("cd_display") or ""
            val_str = str(val or "")
            if cd_disp and cd_disp not in ("z", ""):
                val_str = f"{val_str} ({cd_disp})".strip()
        elif val is None:
            val_str = ""
        else:
            val_str = str(val)

        # 长 CDATA 截断
        if len(val_str) > _LONG_TEXT_MAX_CHARS:
            val_str = val_str[:_LONG_TEXT_MAX_CHARS] + " ... [略]"

        base = f"{prefix}{display}: {val_str}{' ' + unit if unit else ''}".rstrip(": ")
        if val_str.strip() in ("", "无", "-", "未记录"):
            # 完全空值：舍弃
            return ""

        # 递归子 observation
        related = entry.get("related") or []
        sub_lines = [_render_entry(r, indent + 1) for r in related]
        sub_lines = [s for s in sub_lines if s]
        if sub_lines:
            return base + "\n" + "\n".join(sub_lines)
        return base

    if kind == "organizer":
        cc = entry.get("class_code") or ""
        if cc == "BATTERY":
            cardinal = entry.get("cardinal_value")
            display = entry.get("code_display") or "复合值"
            if cardinal:
                return f"{prefix}{display}: {cardinal}"
            named = entry.get("named_values") or {}
            if named:
                return f"{prefix}{display}: " + ", ".join(f"{k}={v}" for k, v in named.items())
            return ""
        if cc == "CLUSTER":
            f = entry.get("flattened") or {}
            item = f.get("item_code") or f.get("item_code_id") or "?"
            val = f.get("value") or "?"
            unit = f.get("unit") or ""
            specimen = f.get("specimen") or ""
            return f"{prefix}{item} = {val}{' ' + unit if unit else ''}" + (f" ({specimen})" if specimen else "")
        # 其他 organizer：展开 components
        comps = entry.get("components") or []
        sub = [_render_entry(c, indent + 1) for c in comps]
        sub = [s for s in sub if s]
        return "\n".join(sub)

    if kind == "procedure":
        display = entry.get("code_display") or entry.get("code") or "手术"
        eff = entry.get("effective_time") or ""
        target = entry.get("target_site_display") or ""
        header = f"{prefix}手术: {display}"
        if target and target != "-":
            header += f" (部位: {target})"
        if eff:
            header += f" @ {eff}"
        related = entry.get("related") or []
        sub = [_render_entry(r, indent + 1) for r in related]
        sub = [s for s in sub if s]
        if sub:
            return header + "\n" + "\n".join(sub)
        return header

    return ""


def _render_dicom_meta(meta: Dict[str, Any]) -> str:
    """DICOM 元数据 —— 保留关键字段，用逗号分隔。"""

    keys = (
        "Modality", "StudyDescription", "SeriesDescription",
        "BodyPartExamined", "StudyDate", "Manufacturer",
        "ManufacturerModelName", "Rows", "Columns", "SliceThickness",
    )
    parts = []
    for k in keys:
        v = meta.get(k)
        if v not in (None, "", "None"):
            parts.append(f"{k}={v}")
    if not parts:
        return "（无关键元数据）"
    return ", ".join(parts)


def _render_ecg_record(idx: int, rec) -> str:
    """把一条 RawEcgRecord 渲染成结构化中文段。

    双模式产物同时展示（便于 A/B 对比）：

    - :attr:`signal_artifact` → 每导联 min/max/mean/rms + 前 N 个样点预览
      （raw digits 直接进 prompt 供 122B 感知形态）
    - :attr:`image_assets`    → 图片路径 + caption（提醒下游 vision_specialist
      可对这些 PNG 做多模态判读；本 raw_summary 只出文本描述）
    """

    lines: List[str] = []
    header = f"[{idx}] record_id={rec.record_id}"
    if rec.lead_count:
        header += f" 导联={rec.lead_count}"
    if rec.duration_seconds:
        header += f" 时长={rec.duration_seconds:.2f}s"
    if rec.sampling_rate_hz:
        header += f" 采样率={rec.sampling_rate_hz:.0f}Hz"
    render_mode = None
    if isinstance(rec.summary, dict):
        render_mode = rec.summary.get("render_mode")
    if render_mode:
        header += f" [mode={render_mode}]"
    lines.append(header)

    lead_names = None
    if isinstance(rec.summary, dict):
        lead_names = rec.summary.get("lead_names")
    if lead_names:
        lines.append(f"    · 导联名: {', '.join(str(x) for x in lead_names[:15])}")

    # signal 模式产物
    if rec.signal_artifact is not None:
        sig = rec.signal_artifact
        lines.append("    · signal 模式（原始数字摘要）:")
        lines.append(
            f"        · 波形规格: {sig.num_leads} 导联 × {sig.samples_per_lead} 点/导联, "
            f"采样间隔 {sig.sample_interval_seconds*1000:.2f}ms, 单位 {sig.units}"
        )
        # 每导联统计
        if sig.lead_stats:
            for st in sig.lead_stats[:12]:
                lines.append(
                    f"        · 导联 {st.get('name', '?')}: "
                    f"min={st.get('min_mv', '?')} max={st.get('max_mv', '?')} "
                    f"mean={st.get('mean_mv', '?')} rms={st.get('rms_mv', '?')} "
                    f"(n={st.get('num_samples', 0)})"
                )
        # 前 N 样点预览：只出 lead II（最长最全的节律条）以控预算
        if sig.samples_preview_mv and sig.samples_preview_count > 0:
            key_lead = "II" if "II" in sig.samples_preview_mv else next(
                iter(sig.samples_preview_mv), None,
            )
            if key_lead:
                preview = sig.samples_preview_mv.get(key_lead) or []
                if preview:
                    # 压缩成一行以节省 token
                    compact = ",".join(f"{v:.3f}" for v in preview[:60])
                    lines.append(
                        f"        · 导联 {key_lead} 前 {min(60, len(preview))} 样点 "
                        f"(mV, 共 {len(preview)} 点): [{compact}]"
                    )

    # image 模式产物
    if rec.image_assets:
        lines.append(f"    · image 模式（12-lead PNG）: {len(rec.image_assets)} 张")
        for a in rec.image_assets[:2]:
            cap = (a.caption or "").strip()
            lines.append(f"        · {a.path}")
            if cap:
                lines.append(f"            · caption: {cap[:200]}")

    if rec.signal_artifact is None and not rec.image_assets:
        lines.append("    · （未渲染 signal/image 产物；仅元数据可用）")

    # vision_specialist_agent 对 image_assets 的判读结果
    ai_findings = getattr(rec, "ai_findings", None) or []
    for f in ai_findings:
        lines.append(f"    · AI ECG 判读 (finding_id={f.finding_id}):")
        lines.append(f"        · {f.narrative}")
        for q in (f.quantitative or [])[:8]:
            metric = q.get("metric", "?")
            val = q.get("value", "?")
            unit = q.get("unit") or ""
            ref = q.get("reference_range")
            abn = q.get("abnormality")
            tail = ""
            if ref or abn:
                tail = f" (参考 {ref or '-'}, {abn or '-'})"
            lines.append(f"        · 定量 {metric} = {val}{' ' + unit if unit else ''}{tail}")
        for d in (f.detected_findings or [])[:5]:
            loc = d.get("location") or ""
            sev = d.get("severity") or ""
            narr = d.get("narrative") or d.get("category") or ""
            lines.append(f"        · 发现: {narr}{' @ ' + loc if loc else ''}"
                         f"{' (' + sev + ')' if sev else ''}")
        if f.consistency_with_xml_report:
            lines.append(f"        · 与 XML 心电图报告一致性: {f.consistency_with_xml_report}")
        if f.retrieval_blocked:
            lines.append(f"        · ⚠️ retrieval_blocked=True: {f.blocked_reason or '未说明'}")

    return "\n".join(lines)


def _render_dicom_series(idx: int, ser) -> str:
    """把一个 RawDicomSeries 渲染成结构化中文段。

    结构（阶段 1 输出示例）::

        ## X光胸片 (SIEMENS Fluorospot Compact FD, 2025-01-20) - W CHEST PA
        - 元数据: Rows=3053 Cols=3054 KVP=124.9
        - 图片资产: 1 张 [data/derived/dicom/.../cr_0000.png]
        - 元信息 caption:
            · CR image of the chest (W CHEST PA) [dicom_voi_0 window].

    若已有 vision_specialist_agent 生成的 ai_findings（阶段 2），额外追加:
        - AI 影像所见: <narrative>
        - 定量: <metric=value unit (ref_range, abnormality)>
        - 一致性: consistent / extends / conflicts
    """

    modality = ser.modality
    body = ser.body_part or "-"
    manufacturer = ser.manufacturer or ser.meta.get("Manufacturer") or "-"
    model = ser.meta.get("ManufacturerModelName") or ""
    date = ser.meta.get("StudyDate") or ser.meta.get("SeriesDate") or ""
    desc = ser.series_description or ser.meta.get("SeriesDescription") or ""

    header_bits = [f"{modality}"]
    if body and body != "-":
        header_bits.append(body)
    if desc:
        header_bits.append(f'"{desc}"')
    header = "/".join(header_bits)

    ctx_bits = []
    if manufacturer and manufacturer != "-":
        ctx_bits.append(manufacturer + (f" {model}" if model else ""))
    if date:
        ctx_bits.append(str(date))
    context_str = f" ({', '.join(ctx_bits)})" if ctx_bits else ""

    lines = [f"[{idx}] ## {header}{context_str}"]

    meta_summary = _render_dicom_meta(ser.meta)
    if meta_summary and meta_summary != "（无关键元数据）":
        lines.append(f"    · 元数据: {meta_summary}")

    # 图片资产
    if ser.image_assets:
        n = len(ser.image_assets)
        kinds = sorted({a.kind for a in ser.image_assets})
        lines.append(f"    · 图片资产: {n} 张 ({', '.join(kinds)})")
        # 元信息 caption（按 kind 去重展示，避免 33 张全打）
        seen_captions: set = set()
        preview_captions = []
        for a in ser.image_assets:
            cap = (a.caption or "").strip()
            if not cap or cap in seen_captions:
                continue
            seen_captions.add(cap)
            preview_captions.append(f"        · {cap[:200]}")
            if len(preview_captions) >= 5:
                break
        if preview_captions:
            lines.append("    · 元信息 caption（去重前 5 条）:")
            lines.extend(preview_captions)
    else:
        lines.append("    · 图片资产: (无，仅元数据可用)")

    if ser.video_assets:
        lines.append(
            f"    · 视频资产: {len(ser.video_assets)} 段 "
            "(受 DICOM_US_EXPORT_VIDEO 控制；打开时超声 cine 会出现 MP4)"
        )

    # AI 影像所见（阶段 2 vision_specialist_agent 填的字段）
    if ser.ai_findings:
        for f in ser.ai_findings:
            lines.append(f"    · AI 影像所见 (finding_id={f.finding_id}):")
            lines.append(f"        · {f.narrative}")
            for q in (f.quantitative or [])[:8]:
                metric = q.get("metric", "?")
                val = q.get("value", "?")
                unit = q.get("unit") or ""
                ref = q.get("reference_range")
                abn = q.get("abnormality")
                tail = ""
                if ref or abn:
                    tail = f" (参考 {ref or '-'}, {abn or '-'})"
                lines.append(f"        · 定量 {metric} = {val}{' ' + unit if unit else ''}{tail}")
            for d in (f.detected_findings or [])[:5]:
                loc = d.get("location") or ""
                sev = d.get("severity") or ""
                narr = d.get("narrative") or d.get("category") or ""
                lines.append(f"        · 发现: {narr}{' @ ' + loc if loc else ''}"
                             f"{' (' + sev + ')' if sev else ''}")
            if f.consistency_with_xml_report:
                lines.append(f"        · 与放射/超声报告一致性: {f.consistency_with_xml_report}")
            if f.retrieval_blocked:
                lines.append(f"        · ⚠️ retrieval_blocked=True: {f.blocked_reason or '未说明'}")

    return "\n".join(lines)


async def _run_llm(
    *,
    patient_id: str,
    raw_summary: str,
    specialty_focus: Optional[str] = None,
    catalog_block: str = "",
) -> tuple[LLMResponse, List[ClinicalFeature], List[Any]]:
    """执行一次 LLM 抽取，返回 (响应, 已校验特征, 解析错误)。"""

    messages = build_specialist_messages(
        patient_id=patient_id,
        raw_summary=raw_summary,
        specialty_focus=specialty_focus,
        catalog_block=catalog_block,
    )

    client = await get_llm_client()
    response = await client.chat_json(
        messages=messages,
        regex_fallbacks=REGEX_FALLBACKS_SPECIALIST,
        json_schema=JSON_SCHEMA_SPECIALIST,
        purpose="specialist_extract",
    )

    features, parse_errors = _parse_features(response)
    return response, features, parse_errors


def _extract_per_source_narrative_raw(response: LLMResponse) -> Any:
    """从 LLM response 取出 per_source_narrative 原始结构（交给 assemble 归类）。"""

    data = response.data or {}
    if not isinstance(data, dict):
        return {}
    raw = data.get("per_source_narrative")
    if raw is None:
        raw_str = data.get("per_source_narrative_raw")
        if isinstance(raw_str, str) and raw_str.strip():
            try:
                raw = json.loads(raw_str)
            except (json.JSONDecodeError, ValueError):
                return {}
    return raw if raw is not None else {}


def _parse_features(response: LLMResponse) -> tuple[List[ClinicalFeature], List[Any]]:
    """把 LLM 结构化返回解析为 :class:`ClinicalFeature` 列表。

    支持三种输入形态：
    - Level 1/2：``data`` 形如 ``{"features": [...]}``（推荐路径）
    - Level 3 (regex)：``data`` 形如 ``{"features_raw": "[...]"}``
    - Level 4 (markdown)：``data`` 形如 ``{"_raw_markdown": "..."}``，无 features
    """

    data = response.data or {}
    errors: List[Any] = []
    features_raw: List[Dict[str, Any]] = []

    if "features" in data and isinstance(data["features"], list):
        features_raw = data["features"]
    elif "features_raw" in data:
        try:
            features_raw = json.loads(data["features_raw"])
            if not isinstance(features_raw, list):
                raise ValueError("features_raw is not a list")
        except (json.JSONDecodeError, ValueError) as exc:
            logger.error(
                "specialist.features_raw parse failed",
                extra={"exc": str(exc)[:200]},
            )
            errors.append(
                make_error(
                    where=NODE_NAME,
                    kind="FeaturesRawParseError",
                    message=str(exc),
                    severity="warn",
                    context={"fallback_level": response.fallback_level},
                )
            )
            features_raw = []
    else:
        # markdown fallback 或未知形态
        logger.error(
            "specialist.no features field in LLM response",
            extra={
                "fallback_level": response.fallback_level,
                "top_keys": list(data.keys()),
            },
        )
        errors.append(
            make_error(
                where=NODE_NAME,
                kind="NoFeaturesField",
                message=f"LLM data missing 'features' at level={response.fallback_level}",
                severity="warn",
                context={"top_keys": list(data.keys())},
            )
        )
        features_raw = []

    features: List[ClinicalFeature] = []
    for idx, raw in enumerate(features_raw):
        if not isinstance(raw, dict):
            errors.append(
                make_error(
                    where=NODE_NAME,
                    kind="FeatureShapeError",
                    message=f"feature[{idx}] is not a dict",
                    severity="warn",
                )
            )
            continue
        try:
            features.append(ClinicalFeature.model_validate(raw))
        except ValidationError as exc:
            logger.warning(
                "specialist.feature validation failed",
                extra={"idx": idx, "raw_keys": list(raw.keys()), "exc": str(exc)[:400]},
            )
            errors.append(
                make_error(
                    where=NODE_NAME,
                    kind="FeatureValidationError",
                    message=str(exc)[:400],
                    severity="warn",
                    context={"idx": idx, "raw": raw},
                )
            )
    return features, errors


def _fail(*, reason: str, error) -> Dict[str, Any]:
    return {
        "status": "failed",
        "updated_at": _utcnow_iso(),
        "human_review_needed": True,
        "human_review_reason": reason,
        "errors": [error],
    }


__all__ = ["specialist_node", "NODE_NAME"]
