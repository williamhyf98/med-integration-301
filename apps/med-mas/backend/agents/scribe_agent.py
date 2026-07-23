"""
backend.agents.scribe_agent
---------------------------

Report Scribe Agent（撰稿智能体）。对标 ARCHITECTURE.md §三、§2.2。

2026-07 契约切换
~~~~~~~~~~~~~~~~
- 输出对齐启元实验室 ``DIAGNOSIS_SYSTEM_PROMPT``：**9 段固定小标题** +
  Markdown 三级标题 + ``[N]`` 数字引用（LLM 只允许回指传入的编号清单）。
- 后端把 ``[1] [2] [3]`` 反查回真 id（``mr_/ur_/img_/ecg_`` 前缀）后
  存入 :attr:`SOAPReport.citations`，供 Critique / 前端消费。**根治**
  之前 LLM 虚构 ``mr_nk_0000021`` 等假 chunk id 的问题。

核心特性
~~~~~~~~
1. **内环自我纠错**（§2.2 内环反思）：本节点内部允许对初稿做至多
   :func:`~backend.core.state.get_max_scribe_reflections` 次本地规则审查驱动的
   重写；违规点自动组织成 feedback 后走 :func:`build_scribe_messages` 再次生成。
2. **外环反馈感知**：读取 :attr:`PatientState.critique_feedback` 中
   最新一条 ``reroute_to="scribe"`` 的反馈作为额外指令注入。
3. **降级级别聚合**：把 LLM 三段降级梯的结果并入 State 的
   ``fallback_level_max``。

铁律
~~~~
- 所有 prompt 从 :mod:`backend.prompts.scribe_prompt` 获取。
- 本模块不写任何医学提示词字面量。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from pydantic import ValidationError

from backend.core.event_bus import publish_event
from backend.core.state import (
    DIAGNOSIS_SECTION_TITLES,
    CritiqueFeedback,
    EvidenceItem,
    PatientState,
    SOAPReport,
    escalate_fallback,
    get_max_scribe_reflections,
    make_error,
)
from backend.prompts.scribe_prompt import (
    BLOCKED_WARNING_TEXT,
    JSON_SCHEMA_SCRIBE,
    REGEX_FALLBACKS_SCRIBE,
    build_scribe_messages,
)
from backend.rules.clinical_contra import ContraViolation, check_report as l3_check_report
from backend.utils.llm_client import LLMResponse, get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "scribe"

# 序列化限流：单个 evidence.snippet 最多保留多少字符，避免 prompt 爆炸
_SNIPPET_HEAD = 600
_FEATURES_MAX = 60
_EVIDENCE_MAX = 20
# 单条 AI finding 的 narrative 截取上限
_AI_NARRATIVE_HEAD = 240
_AI_FINDINGS_MAX = 24
# 报告长度硬检查
_REPORT_MD_MIN_CHARS = 200


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 节点入口
# ---------------------------------------------------------------------------
async def scribe_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：融合特征与证据撰写 9 段诊疗报告。"""

    token = bind_context(
        node=NODE_NAME,
        agent="scribe_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        patient_id = state.get("patient_id") or "unknown"
        features = list(state.get("features") or [])
        evidence: List[EvidenceItem] = list(state.get("evidence") or [])
        blocked_flag = bool(state.get("retrieval_blocked", False))
        fallback_max = state.get("fallback_level_max", "json")

        logger.info(
            "scribe.begin",
            extra={
                "feature_count": len(features),
                "evidence_count": len(evidence),
                "blocked_flag": blocked_flag,
                "prev_scribe_iterations": state.get("scribe_iterations", 0),
                "prev_critique_iterations": state.get("critique_iterations", 0),
                "fallback_level_max_in": fallback_max,
            },
        )

        if not features:
            logger.error("scribe.no features to write on")
            return _fail(
                state,
                reason="scribe: no features",
                error=make_error(
                    where=NODE_NAME,
                    kind="NoFeatures",
                    message="Scribe invoked with empty features list",
                    severity="critical",
                ),
            )
        # RAG 关闭或检索为空时 evidence 可为 []；编号清单仍会纳入 DICOM/ECG
        # AI 所见（见 _build_numbered_citations）。禁止在此处硬失败，否则
        # RAG_ENABLED=false 时 workflow 永远产不出方案。
        if not evidence:
            logger.warning(
                "scribe.zero rag evidence; continue with features + imaging/ECG citations",
                extra={"feature_count": len(features)},
            )

        # ---- 组装编号候选清单（evidence + AI findings 顺序编号）---------
        raw_data = state.get("raw_data")
        numbered_list, id_by_index, legal_ids = _build_numbered_citations(
            evidence=evidence, raw_data=raw_data,
        )
        if not legal_ids:
            logger.warning(
                "scribe.citation list empty after merge; LLM will be instructed to mark insufficient evidence",
            )

        # ---- 外环 Critique 反馈（若上轮存在且指向 scribe）--------------
        last_scribe_feedback = _pick_last_scribe_feedback(state)
        critique_issues = None
        critique_guidance = None
        invalid_citations: Optional[List[Any]] = None
        if last_scribe_feedback is not None:
            critique_issues = list(last_scribe_feedback.issues) or None
            critique_guidance = last_scribe_feedback.guidance or None
            invalid_citations = list(last_scribe_feedback.invalid_citations) or None
            logger.info(
                "scribe.applying critique feedback",
                extra={
                    "critique_iteration": last_scribe_feedback.critique_iteration,
                    "n_issues": len(last_scribe_feedback.issues),
                    "n_invalid_citations": len(last_scribe_feedback.invalid_citations),
                    "guidance_head": (last_scribe_feedback.guidance or "")[:200],
                },
            )

        features_json = _dump_features(features)

        # ---- 内环重写循环 -----------------------------------------------
        max_iter = get_max_scribe_reflections() + 1  # 1 初稿 + N 重写
        draft: Optional[SOAPReport] = None
        last_response: Optional[LLMResponse] = None
        internal_errors: List[Any] = []

        for iteration in range(1, max_iter + 1):
            iter_token = bind_context(scribe_iter=iteration)
            publish_event("scribe.iter.begin", {
                "iteration": iteration, "max": max_iter,
            })
            try:
                messages = build_scribe_messages(
                    patient_id=patient_id,
                    features_json=features_json,
                    numbered_list=numbered_list,
                    iteration=iteration,
                    max_iteration=max_iter,
                    blocked_flag=blocked_flag,
                    critique_issues=critique_issues,
                    critique_guidance=critique_guidance,
                    invalid_citations=invalid_citations,
                )

                client = await get_llm_client()
                response = await client.chat_json(
                    messages=messages,
                    regex_fallbacks=REGEX_FALLBACKS_SCRIBE,
                    json_schema=JSON_SCHEMA_SCRIBE,
                    purpose=f"scribe_diagnosis.iter{iteration}",
                )
                last_response = response
                fallback_max = escalate_fallback(fallback_max, response.fallback_level)

                parsed, invalid_numeric = _parse_diagnosis_report(
                    response=response,
                    iteration=iteration,
                    id_by_index=id_by_index,
                )
                if parsed is None:
                    internal_errors.append(
                        make_error(
                            where=NODE_NAME,
                            kind="ReportParseFailed",
                            message="cannot assemble diagnosis report from LLM response",
                            severity="warn",
                            context={"iteration": iteration, "fallback_level": response.fallback_level},
                        )
                    )
                    critique_issues = ["返回内容无法解析为合法 JSON（含 report_md/citations/warnings）"]
                    critique_guidance = (
                        "请严格按 system prompt 中给出的 JSON schema 返回，"
                        "只包含三个字段：report_md（含 9 段三级标题的完整 Markdown）、"
                        "citations（整数数组）、warnings（字符串数组）。"
                    )
                    invalid_citations = None
                    continue

                # ---- 内环本地审查 ------------------------------------
                audit_issues, invalid_ids = _local_audit(
                    draft=parsed,
                    legal_ids=legal_ids,
                    blocked_flag=blocked_flag,
                    features=features,
                    invalid_numeric_from_parse=invalid_numeric,
                    max_index=len(id_by_index),
                )
                logger.info(
                    "scribe.iter audit",
                    extra={
                        "iteration": iteration,
                        "audit_issue_count": len(audit_issues),
                        "invalid_citation_count": len(invalid_ids),
                        "citation_count": len(parsed.citations),
                        "warning_count": len(parsed.warnings),
                        "n_sections": len(parsed.sections_md),
                        "report_md_chars": len(parsed.report_md),
                        "fallback_level": response.fallback_level,
                    },
                )

                if not audit_issues:
                    draft = parsed
                    break

                # 未通过本地审查：把审查结论转成下一轮 feedback
                critique_issues = audit_issues
                critique_guidance = (
                    "请按上面的 issues 逐项修正后重写，特别关注："
                    "(a) 9 段小标题必须齐全且顺序一致；"
                    "(b) citations 只允许出现候选清单中的整数序号，禁止字符串 id；"
                    "(c) blocked 情况下 warnings 必须原样包含规定文案。"
                )
                invalid_citations = invalid_ids
                internal_errors.append(
                    make_error(
                        where=NODE_NAME,
                        kind="LocalAuditFailed",
                        message="; ".join(audit_issues)[:400],
                        severity="warn",
                        context={
                            "iteration": iteration,
                            "invalid_citations": invalid_ids,
                            "fallback_level": response.fallback_level,
                        },
                    )
                )
                # 若已经是最后一轮：draft 保底采用当前解析
                if iteration == max_iter:
                    draft = parsed
            finally:
                reset_context(iter_token)

        # ---- 兜底：极端情况下所有迭代 draft==None -----------------------
        if draft is None:
            logger.error(
                "scribe.all iterations failed to parse",
                extra={"fallback_level_max": fallback_max},
            )
            markdown_dump = last_response.content if last_response else ""
            draft = SOAPReport(
                subjective="(撰稿失败降级：以下为模型原文摘要)",
                objective="",
                assessment="",
                plan="",
                report_md=markdown_dump[:4000],
                sections_md={},
                citations=[],
                warnings=[
                    f"[Scribe 内环失败] 原文摘要: {markdown_dump[:800]}",
                ],
                fallback_level=last_response.fallback_level if last_response else "markdown",
                scribe_iteration=max_iter,
            )

        logger.info(
            "scribe.done",
            extra={
                "final_iteration": draft.scribe_iteration,
                "fallback_level": draft.fallback_level,
                "fallback_level_max": fallback_max,
                "n_citations": len(draft.citations),
                "n_warnings": len(draft.warnings),
                "n_sections": len(draft.sections_md),
                "audit_error_count": len(internal_errors),
            },
        )
        publish_event("scribe.done", {
            "final_iteration": draft.scribe_iteration,
            "fallback_level": draft.fallback_level,
            "n_citations": len(draft.citations),
            "n_warnings": len(draft.warnings),
        })

        partial: Dict[str, Any] = {
            "status": "drafted",
            "updated_at": _utcnow_iso(),
            "report_draft": draft,
            "scribe_iterations": int(state.get("scribe_iterations", 0)) + 1,
            "fallback_level_max": fallback_max,
        }
        if internal_errors:
            partial["errors"] = internal_errors
        return partial
    finally:
        reset_context(token)


# ---------------------------------------------------------------------------
# 编号候选清单（evidence + AI findings → [1]..[N] 顺序编号 + 反查表）
# ---------------------------------------------------------------------------
def _build_numbered_citations(
    *,
    evidence: Sequence[EvidenceItem],
    raw_data: Any,
) -> Tuple[str, List[str], Set[str]]:
    """把 evidence + AI findings 展平成一个"编号清单"。

    Returns
    -------
    numbered_list_text:
        供 prompt 展示的多行文本，形如::

            [1] MedRAS · A1 · 《...指南》 · 心力衰竭患者应首选 ACEI/ARB...
            [2] DICOM  · CR/CHEST · 胸片示心胸比 0.51...
            [3] ECG    · 窦性心律不齐，心率 78 次/分

    id_by_index:
        整数序号（1-based）→ 真 id 的反查表。``id_by_index[N-1] == "mr_..."``。
    legal_ids:
        真 id 集合，供 critique_agent 交叉校验；等价于
        ``set(id_by_index)``（去重后）。
    """

    lines: List[str] = []
    ids: List[str] = []

    # 1) evidence（RAG 检索证据）—— MedRAS / UltraRAG
    for e in list(evidence)[:_EVIDENCE_MAX]:
        eid = e.evidence_id
        if not eid:
            continue
        source = "MedRAS" if eid.startswith("mr_") else (
            "UltraRAG" if eid.startswith("ur_") else "Evidence"
        )
        grade = e.grade or "-"
        title = (e.source_title or "").strip() or "unknown"
        snippet_head = (e.snippet or "").strip().replace("\n", " ")[:_SNIPPET_HEAD]
        idx = len(ids) + 1
        lines.append(f"[{idx}] {source} · {grade} · {title} · {snippet_head}")
        ids.append(eid)

    # 2) DICOM AI 影像所见 findings
    for ser in getattr(raw_data, "dicom_series", []) or []:
        for f in getattr(ser, "ai_findings", []) or []:
            if not f.finding_id:
                continue
            if len(ids) >= _EVIDENCE_MAX + _AI_FINDINGS_MAX:
                break
            modality = getattr(f, "modality", None) or "?"
            body = getattr(f, "body_part", None) or "-"
            narr = (f.narrative or "").strip().replace("\n", " ")[:_AI_NARRATIVE_HEAD]
            idx = len(ids) + 1
            lines.append(f"[{idx}] DICOM · {modality}/{body} · {narr}")
            ids.append(f.finding_id)

    # 3) ECG AI 判读 findings
    for rec in getattr(raw_data, "ecg_records", []) or []:
        for f in getattr(rec, "ai_findings", []) or []:
            if not f.finding_id:
                continue
            if len(ids) >= _EVIDENCE_MAX + _AI_FINDINGS_MAX:
                break
            narr = (f.narrative or "").strip().replace("\n", " ")[:_AI_NARRATIVE_HEAD]
            idx = len(ids) + 1
            lines.append(f"[{idx}] ECG · {narr}")
            ids.append(f.finding_id)

    if not lines:
        # 极端兜底：一个占位条目让 LLM 意识到"无可引用"
        lines.append("[1] (无可引用来源；请把每节都写作『暂不足以判断』)")
        # 但仍需返回空 id 列表以让 audit 判定 citations 必须为空
        return "\n".join(lines), [], set()

    return "\n".join(lines), ids, set(ids)


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _pick_last_scribe_feedback(state: PatientState) -> Optional[CritiqueFeedback]:
    """从 critique_feedback 中拿最新一条 reroute_to="scribe" 的反馈。"""

    feedback = state.get("critique_feedback") or []
    for fb in reversed(feedback):
        if isinstance(fb, CritiqueFeedback) and fb.reroute_to == "scribe":
            return fb
    return None


def _dump_features(features: Sequence) -> str:
    """把 features 序列化为紧凑 JSON，控制条数与体积。"""

    trimmed = list(features)[:_FEATURES_MAX]
    payload = [
        f.model_dump(mode="json") if hasattr(f, "model_dump") else dict(f)
        for f in trimmed
    ]
    return json.dumps(payload, ensure_ascii=False)


def _dump_evidence(evidence: Sequence[EvidenceItem]) -> str:
    """（保留兼容 API：Critique 仍用此函数展示 evidence 全貌）"""

    trimmed = list(evidence)[:_EVIDENCE_MAX]
    payload = []
    for e in trimmed:
        snippet = (e.snippet or "")[:_SNIPPET_HEAD]
        payload.append({
            "evidence_id": e.evidence_id,
            "source_title": e.source_title,
            "grade": e.grade,
            "retrieval_blocked": e.retrieval_blocked,
            "blocked_reason": e.blocked_reason,
            "snippet": snippet,
        })
    return json.dumps(payload, ensure_ascii=False)


def _dump_ai_findings(raw_data: Any) -> str:
    """（保留兼容 API：Critique 侧仍消费此结构）"""

    if raw_data is None:
        return "[]"

    items: List[Dict[str, Any]] = []
    for ser in getattr(raw_data, "dicom_series", []) or []:
        for f in getattr(ser, "ai_findings", []) or []:
            if not f.finding_id:
                continue
            items.append({
                "finding_id": f.finding_id,
                "source_kind": "dicom",
                "modality": getattr(f, "modality", None),
                "body_part": getattr(f, "body_part", None),
                "narrative": (f.narrative or "")[:_AI_NARRATIVE_HEAD],
                "key_quantitative": [
                    {"metric": q.get("metric"), "value": q.get("value"),
                     "unit": q.get("unit"), "abnormality": q.get("abnormality")}
                    for q in (f.quantitative or [])[:5] if q.get("metric")
                ],
                "retrieval_blocked": bool(getattr(f, "retrieval_blocked", False)),
            })

    for rec in getattr(raw_data, "ecg_records", []) or []:
        for f in getattr(rec, "ai_findings", []) or []:
            if not f.finding_id:
                continue
            items.append({
                "finding_id": f.finding_id,
                "source_kind": "ecg",
                "record_id": getattr(f, "record_id", None),
                "narrative": (f.narrative or "")[:_AI_NARRATIVE_HEAD],
                "key_quantitative": [
                    {"metric": q.get("metric"), "value": q.get("value"),
                     "unit": q.get("unit"), "abnormality": q.get("abnormality")}
                    for q in (f.quantitative or [])[:5] if q.get("metric")
                ],
                "retrieval_blocked": bool(getattr(f, "retrieval_blocked", False)),
            })

    if not items:
        return "[]"
    return json.dumps(items[:_AI_FINDINGS_MAX], ensure_ascii=False)


# ---------------------------------------------------------------------------
# 报告解析：JSON strict/cleaned → regex → markdown 四级降级
# ---------------------------------------------------------------------------
# 精确匹配组长约定的三级标题：`### 【<title>】`
_SECTION_HEADER_RE = re.compile(r"^###\s*【(.+?)】\s*$", re.M)

# 数字引用：兼容 [1] [1,2] [1][2] [1、2]；捕获所有整数
_NUMERIC_REF_RE = re.compile(r"\[(\d+(?:\s*[,，、\s]\s*\d+)*)\]")


def _parse_diagnosis_report(
    *,
    response: LLMResponse,
    iteration: int,
    id_by_index: Sequence[str],
) -> Tuple[Optional[SOAPReport], List[int]]:
    """把 LLM 结果解析为 :class:`SOAPReport`。

    Returns
    -------
    (draft_or_None, invalid_numeric_citations):
        - draft_or_None: 解析成功返回 SOAPReport；失败返回 None
        - invalid_numeric_citations: LLM 返回的越界整数序号列表（供 audit）
    """

    data = response.data or {}
    invalid_numeric: List[int] = []
    if not isinstance(data, dict):
        return None, invalid_numeric

    # ---- 场景 0：新格式 diagnoses 数组（组长 2026-07-15 会议规则） -------
    # LLM 直接输出结构化诊断列表，后端从 diagnoses 自动渲染 report_md 与
    # sections_md，向下游 Critique/前端保持接口兼容。
    diagnoses_raw = data.get("diagnoses")
    if diagnoses_raw is None:
        diagnoses_raw = _parse_json_array(data.get("diagnoses_raw"))
    if isinstance(diagnoses_raw, list) and diagnoses_raw:
        diagnoses = _normalize_diagnoses(diagnoses_raw)
        if diagnoses:
            # citations：LLM 显式给的 + 从每条 evidence/treatment 里扫 [N] 补漏
            citations_raw = data.get("citations")
            if citations_raw is None:
                citations_raw = _parse_json_array(data.get("citations_raw"))
            numeric_citations = _coerce_int_list(citations_raw)
            for n in _extract_diagnoses_numeric_refs(diagnoses):
                if n not in numeric_citations:
                    numeric_citations.append(n)

            resolved_ids: List[str] = []
            for n in numeric_citations:
                if 1 <= n <= len(id_by_index):
                    real_id = id_by_index[n - 1]
                    if real_id not in resolved_ids:
                        resolved_ids.append(real_id)
                else:
                    invalid_numeric.append(n)

            warnings_raw = data.get("warnings")
            if warnings_raw is None:
                warnings_raw = _parse_json_array(data.get("warnings_raw"))
            warnings_list = [str(w) for w in (warnings_raw or []) if w]

            uncertainties_raw = data.get("uncertainties")
            if uncertainties_raw is None:
                uncertainties_raw = _parse_json_array(data.get("uncertainties_raw"))
            uncertainties_list = [str(u) for u in (uncertainties_raw or []) if u]

            report_md = _render_diagnoses_to_markdown(diagnoses, uncertainties_list, warnings_list)
            sections = _diagnoses_to_sections(diagnoses, uncertainties_list)
            subj, obj, asmt, plan = _map_legacy_soap_fields(sections)

            # citation_notes：只对 index 能反查到 mr_/ur_ 前缀真 id 的条目生效
            # （DICOM/ECG 的 img_/ecg_ id 即使 LLM 误写了 note 也在此被过滤掉）
            citation_notes_raw = data.get("citation_notes")
            if citation_notes_raw is None:
                citation_notes_raw = _parse_json_array(data.get("citation_notes_raw"))
            citation_notes: Dict[str, str] = {}
            if isinstance(citation_notes_raw, list):
                for entry in citation_notes_raw:
                    if not isinstance(entry, dict):
                        continue
                    idx = entry.get("index")
                    note = entry.get("note")
                    if not isinstance(idx, int) or not isinstance(note, str) or not note.strip():
                        continue
                    if not (1 <= idx <= len(id_by_index)):
                        continue
                    real_id = id_by_index[idx - 1]
                    if not (real_id.startswith("mr_") or real_id.startswith("ur_")):
                        continue
                    if real_id in citation_notes:
                        citation_notes[real_id] = citation_notes[real_id] + "\n" + note.strip()
                    else:
                        citation_notes[real_id] = note.strip()

            try:
                return SOAPReport(
                    subjective=subj,
                    objective=obj,
                    assessment=asmt,
                    plan=plan,
                    report_md=report_md,
                    sections_md=sections,
                    citations=resolved_ids,
                    diagnoses=diagnoses,
                    uncertainties=uncertainties_list,
                    warnings=warnings_list,
                    fallback_level=response.fallback_level,
                    scribe_iteration=iteration,
                    citation_notes=citation_notes,
                ), invalid_numeric
            except Exception as exc:  # noqa: BLE001
                logger.warning("scribe.parse diagnoses schema validation error",
                              extra={"exc": str(exc)[:400]})
                # 继续走旧格式兜底

    # ---- 场景 A / B：JSON strict/cleaned 或 regex 兜底 -------------------
    # regex 兜底会填 "report_md" + "citations_raw" + "warnings_raw"
    report_md = data.get("report_md")
    if isinstance(report_md, str) and report_md.strip():
        citations_raw = data.get("citations")
        if citations_raw is None:
            citations_raw = _parse_json_array(data.get("citations_raw"))
        warnings_raw = data.get("warnings")
        if warnings_raw is None:
            warnings_raw = _parse_json_array(data.get("warnings_raw"))

        numeric_citations = _coerce_int_list(citations_raw)
        # 也尝试从 report_md 里扫 [N] 补漏（LLM 常常忘记把用过的编号列进
        # citations 数组）
        for n in _extract_numeric_refs_from_md(report_md):
            if n not in numeric_citations:
                numeric_citations.append(n)

        # 反查真 id + 记录越界序号
        resolved_ids: List[str] = []
        for n in numeric_citations:
            if 1 <= n <= len(id_by_index):
                real_id = id_by_index[n - 1]
                if real_id not in resolved_ids:
                    resolved_ids.append(real_id)
            else:
                invalid_numeric.append(n)

        sections = _split_sections(report_md)
        subj, obj, asmt, plan = _map_legacy_soap_fields(sections)

        warnings_list = [str(w) for w in (warnings_raw or []) if w]

        try:
            return SOAPReport(
                subjective=subj,
                objective=obj,
                assessment=asmt,
                plan=plan,
                report_md=report_md,
                sections_md=sections,
                citations=resolved_ids,
                warnings=warnings_list,
                fallback_level=response.fallback_level,
                scribe_iteration=iteration,
            ), invalid_numeric
        except ValidationError as exc:
            logger.warning("scribe.parse validation error", extra={"exc": str(exc)[:400]})
            return None, invalid_numeric

    # ---- 场景 C：markdown 兜底 -----------------------------------------
    if "_raw_markdown" in data:
        raw = str(data.get("_raw_markdown") or "")
        sections = _split_sections(raw)
        subj, obj, asmt, plan = _map_legacy_soap_fields(sections)
        return SOAPReport(
            subjective=subj or "(原始 Markdown 输出，见 report_md)",
            objective=obj,
            assessment=asmt,
            plan=plan,
            report_md=raw[:8000],
            sections_md=sections,
            citations=[],
            warnings=[f"[fallback=markdown] {raw[:1500]}"],
            fallback_level="markdown",
            scribe_iteration=iteration,
        ), invalid_numeric

    return None, invalid_numeric


def _parse_json_array(raw: Any) -> List[Any]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return list(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return list(parsed)
        except json.JSONDecodeError:
            pass
    return []


def _coerce_int_list(raw: Any) -> List[int]:
    """把 [1,'2',3.0,'x'] 之类容忍性转成 [1,2,3]。保序去重。"""

    if raw is None:
        return []
    seen: Set[int] = set()
    out: List[int] = []
    for x in raw:
        try:
            if isinstance(x, bool):
                continue
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n in seen:
            continue
        seen.add(n)
        out.append(n)
    return out


def _normalize_diagnoses(raw_list: Any) -> List[Dict[str, Any]]:
    """把 LLM 返回的 diagnoses 数组规范化：字段补齐 + 类型强转 + priority 排序。"""

    if not isinstance(raw_list, list):
        return []
    out: List[Dict[str, Any]] = []
    for i, d in enumerate(raw_list):
        if not isinstance(d, dict):
            continue
        tp_in = d.get("treatment_plan") or {}
        if not isinstance(tp_in, dict):
            tp_in = {}
        item = {
            "id": str(d.get("id") or f"d{i + 1}"),
            "name": str(d.get("name") or "").strip(),
            "priority": int(d.get("priority") or (i + 1)) if isinstance(d.get("priority"), (int, float, str)) and str(d.get("priority")).replace(".", "").isdigit() else (i + 1),
            "parent_id": (str(d.get("parent_id")) if d.get("parent_id") else None),
            "category": str(d.get("category") or "other"),
            "evidence": [str(x).strip() for x in (d.get("evidence") or []) if x],
            "treatment_plan": {
                "status_eval": str(tp_in.get("status_eval") or "").strip(),
                "recommended_checks": [str(x).strip() for x in (tp_in.get("recommended_checks") or []) if x],
                "complication_risks": [str(x).strip() for x in (tp_in.get("complication_risks") or []) if x],
                "treatment": [str(x).strip() for x in (tp_in.get("treatment") or []) if x],
            },
        }
        if not item["name"]:
            continue
        out.append(item)
    out.sort(key=lambda x: (x["priority"], x["id"]))
    return out


def _render_diagnoses_to_markdown(
    diagnoses: List[Dict[str, Any]],
    uncertainties: List[str],
    warnings: List[str],
) -> str:
    """把诊断列表渲染为 Markdown 报告（按优先级 + 因果层级缩进）。"""

    if not diagnoses:
        return "### 【诊断与诊疗方案】\n- 暂不足以判断"

    # 建 parent → children 索引，便于层级渲染
    by_id = {d["id"]: d for d in diagnoses}
    children: Dict[str, List[Dict[str, Any]]] = {}
    roots: List[Dict[str, Any]] = []
    for d in diagnoses:
        pid = d.get("parent_id")
        if pid and pid in by_id:
            children.setdefault(pid, []).append(d)
        else:
            roots.append(d)

    def _render_one(d: Dict[str, Any], depth: int) -> List[str]:
        indent = "    " * depth
        lines: List[str] = []
        prio = d.get("priority", 99)
        name = d.get("name", "")
        cat = d.get("category", "other")
        lines.append(f"{indent}#### 【P{prio}】{name}　·　{cat}")
        ev = d.get("evidence") or []
        if ev:
            lines.append(f"{indent}- **依据**：{'；'.join(ev)}")
        tp = d.get("treatment_plan") or {}
        se = (tp.get("status_eval") or "").strip()
        if se:
            lines.append(f"{indent}- **当前状态评估**：{se}")
        rc = tp.get("recommended_checks") or []
        if rc:
            lines.append(f"{indent}- **建议补充检查**：")
            for x in rc:
                lines.append(f"{indent}    - {x}")
        cr = tp.get("complication_risks") or []
        if cr:
            lines.append(f"{indent}- **需警惕的并发症**：{'；'.join(cr)}")
        tr = tp.get("treatment") or []
        if tr:
            lines.append(f"{indent}- **初步治疗建议**：")
            for x in tr:
                lines.append(f"{indent}    - {x}")
        # 递归 children
        for child in children.get(d["id"], []):
            lines.append("")
            lines.extend(_render_one(child, depth + 1))
        return lines

    parts: List[str] = ["### 【诊断与诊疗方案】"]
    for d in roots:
        parts.append("")
        parts.extend(_render_one(d, 0))

    if uncertainties:
        parts.append("")
        parts.append("### 【待确认项】")
        for u in uncertainties:
            parts.append(f"- {u}")
    if warnings:
        parts.append("")
        parts.append("### 【系统提示】")
        for w in warnings:
            parts.append(f"- ⚠ {w}")
    return "\n".join(parts)


def _diagnoses_to_sections(
    diagnoses: List[Dict[str, Any]],
    uncertainties: List[str],
) -> Dict[str, str]:
    """把诊断列表转成 sections_md 字典（用于兼容旧 DIAGNOSIS_SECTION_TITLES 消费方）。

    映射策略：
    - 【病例综合摘要】← 全部诊断名字 + 优先级简写
    - 【主要问题列表】← 顶级诊断按优先级列表
    - 【建议诊断方向】← 全部诊断（含因果层级）
    - 【风险分层与危急提示】← priority=1 的诊断的 complication_risks
    - 【建议检查与补充资料】← 所有诊断的 recommended_checks 汇总
    - 【初步治疗与处置建议】← 所有诊断的 treatment 汇总
    - 【转诊/分级救治建议】← priority=1 的诊断的 treatment 里含"转诊/PCI/CABG/会诊"关键词的行
    - 【待确认项】← uncertainties
    - 【不确定性声明】← 固定文案
    """

    def _join(items: List[str]) -> str:
        return "\n".join(f"- {x}" for x in items) if items else "暂不足以判断"

    all_names = [f"P{d['priority']} {d['name']}" for d in diagnoses]
    top1_diags = [d for d in diagnoses if d.get("priority") == 1]
    all_checks: List[str] = []
    all_treat: List[str] = []
    all_risks: List[str] = []
    refer_lines: List[str] = []
    for d in diagnoses:
        tp = d.get("treatment_plan") or {}
        prefix = f"【{d.get('name', '')}】"
        for x in (tp.get("recommended_checks") or []):
            all_checks.append(f"{prefix} {x}")
        for x in (tp.get("treatment") or []):
            all_treat.append(f"{prefix} {x}")
            if any(kw in x for kw in ("转诊", "PCI", "CABG", "会诊", "转至", "转入")):
                refer_lines.append(f"{prefix} {x}")
        for x in (tp.get("complication_risks") or []):
            all_risks.append(f"{prefix} {x}")
    return {
        DIAGNOSIS_SECTION_TITLES[0]: _join(all_names),  # 病例综合摘要
        DIAGNOSIS_SECTION_TITLES[1]: _join([f"{d['name']} (P{d['priority']})" for d in diagnoses if not d.get('parent_id')]),  # 主要问题列表
        DIAGNOSIS_SECTION_TITLES[2]: _join([f"{d['name']}: {'；'.join((d.get('treatment_plan') or {}).get('complication_risks') or [])}" for d in top1_diags]) if top1_diags else "暂无 P1 危急",  # 风险分层
        DIAGNOSIS_SECTION_TITLES[3]: _join([f"{d['name']} (P{d['priority']}{' → ' + (d.get('parent_id') or '') if d.get('parent_id') else ''}) : {'；'.join(d.get('evidence') or [])}" for d in diagnoses]),  # 建议诊断方向
        DIAGNOSIS_SECTION_TITLES[4]: _join(all_checks),  # 建议检查
        DIAGNOSIS_SECTION_TITLES[5]: _join(all_treat),  # 初步治疗
        DIAGNOSIS_SECTION_TITLES[6]: _join(refer_lines) if refer_lines else "视具体情况分级救治",  # 转诊建议
        DIAGNOSIS_SECTION_TITLES[7]: _join(uncertainties),  # 待确认项
        DIAGNOSIS_SECTION_TITLES[8]: "本方案为 AI 辅助生成，最终诊断与用药请以主治医生判断为准。",  # 不确定性声明
    }


def _extract_diagnoses_numeric_refs(diagnoses: List[Dict[str, Any]]) -> List[int]:
    """扫 diagnoses 里所有 evidence / treatment / recommended_checks 字段的 [N] 引用。"""

    out: List[int] = []
    for d in diagnoses:
        chunks: List[str] = list(d.get("evidence") or [])
        tp = d.get("treatment_plan") or {}
        chunks.extend(tp.get("recommended_checks") or [])
        chunks.extend(tp.get("treatment") or [])
        chunks.extend(tp.get("complication_risks") or [])
        for c in chunks:
            for n in _extract_numeric_refs_from_md(str(c)):
                if n not in out:
                    out.append(n)
    return out


def _extract_numeric_refs_from_md(md: str) -> List[int]:
    """从 markdown 里扫所有 [N] / [N,M] / [N、M] 引用，返回去重整数列表。"""

    result: List[int] = []
    seen: Set[int] = set()
    for m in _NUMERIC_REF_RE.finditer(md or ""):
        payload = m.group(1)
        for part in re.split(r"[,，、\s]+", payload):
            if not part:
                continue
            try:
                n = int(part)
            except ValueError:
                continue
            if n in seen:
                continue
            seen.add(n)
            result.append(n)
    return result


def _split_sections(md: str) -> Dict[str, str]:
    """把完整 Markdown 报告按 ``### 【title】`` 拆成 dict。

    - 未出现的段用 ``"暂不足以判断"`` 占位（组长 prompt 要求）；
    - 未识别的额外段会被丢弃（不进 sections_md），但不影响解析。
    """

    if not md:
        return {t: "暂不足以判断" for t in DIAGNOSIS_SECTION_TITLES}

    matches = list(_SECTION_HEADER_RE.finditer(md))
    result: Dict[str, str] = {}

    if not matches:
        # 未按格式返回；把整段扔进第一段以免完全丢失内容
        result[DIAGNOSIS_SECTION_TITLES[0]] = md.strip()
    else:
        for i, m in enumerate(matches):
            title = m.group(1).strip()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(md)
            body = md[start:end].strip()
            if title in DIAGNOSIS_SECTION_TITLES:
                result[title] = body

    for t in DIAGNOSIS_SECTION_TITLES:
        result.setdefault(t, "暂不足以判断")
    return result


def _map_legacy_soap_fields(
    sections: Dict[str, str],
) -> Tuple[str, str, str, str]:
    """把 9 段字典映射回旧 SOAP 4 字段供 API 向前兼容。

    映射规则：
        subjective ← 病例综合摘要
        objective  ← 主要问题列表
        assessment ← 风险分层与危急提示 + 建议诊断方向
        plan       ← 建议检查与补充资料 + 初步治疗与处置建议 + 转诊/分级救治建议
    """

    def _pick(title: str) -> str:
        v = (sections.get(title) or "").strip()
        return "" if v == "暂不足以判断" else v

    subj = _pick("病例综合摘要")
    obj = _pick("主要问题列表")
    asmt_parts = [_pick("风险分层与危急提示"), _pick("建议诊断方向")]
    plan_parts = [
        _pick("建议检查与补充资料"),
        _pick("初步治疗与处置建议"),
        _pick("转诊/分级救治建议"),
    ]
    asmt = "\n\n".join(p for p in asmt_parts if p)
    plan = "\n\n".join(p for p in plan_parts if p)
    return subj, obj, asmt, plan


# ---------------------------------------------------------------------------
# 本地审查（内环）
# ---------------------------------------------------------------------------
def _local_audit(
    *,
    draft: SOAPReport,
    legal_ids: Set[str],
    blocked_flag: bool,
    features: List,
    invalid_numeric_from_parse: Sequence[int],
    max_index: int,
) -> Tuple[List[str], List[Any]]:
    """内环本地审查。返回 (issues, invalid_ids_or_numbers)。

    审查项：
    1. report_md 非空 + 9 段小标题齐全（每段至少不是空字符串）
    2. 至少有一节不是"暂不足以判断"（不能整篇糊弄）
    3. citations 每条都在合法 id 白名单（Scribe 已反查回真 id）
    4. LLM 返回的越界整数序号（invalid_numeric_from_parse）单独提示
    5. blocked_flag=True 时 warnings 必须原样含规定文案
    6. markdown 降级视为不合格
    7. L3 临床禁忌规则引擎（clinical_contra）
    """

    issues: List[str] = []
    invalid_ids: List[Any] = []

    # 1. report_md 非空
    if not draft.report_md or len(draft.report_md.strip()) < _REPORT_MD_MIN_CHARS:
        issues.append(
            f"report_md 长度过短（<{_REPORT_MD_MIN_CHARS} 字符），可能未按 9 段结构填写"
        )

    # 1b. 9 段小标题齐全
    missing_sections = [
        t for t in DIAGNOSIS_SECTION_TITLES if t not in draft.sections_md
    ]
    if missing_sections:
        issues.append(
            f"缺失 {len(missing_sections)} 个规定小标题: {missing_sections}"
        )

    # 2. 至少一节有实质内容
    substantive = sum(
        1 for v in draft.sections_md.values()
        if v.strip() and v.strip() != "暂不足以判断"
    )
    if substantive == 0 and draft.sections_md:
        issues.append("所有段落都是『暂不足以判断』或空，无法作为诊疗草稿")

    # 3. citations 合法性（真 id 层）
    for cid in draft.citations:
        if cid not in legal_ids:
            invalid_ids.append(cid)
    if invalid_ids:
        issues.append(
            f"存在 {len(invalid_ids)} 条非法的 id 引用（不在合法白名单中）"
        )

    # 4. LLM 返回的越界整数
    if invalid_numeric_from_parse:
        # 用整数展示更直观
        for n in invalid_numeric_from_parse:
            if n not in invalid_ids:
                invalid_ids.append(n)
        issues.append(
            f"citations 中含 {len(invalid_numeric_from_parse)} 个越界整数序号"
            f"（合法范围 1..{max_index}）: {list(invalid_numeric_from_parse)[:10]}"
        )

    # 5. blocked 警告文案必须存在
    if blocked_flag:
        if not any(BLOCKED_WARNING_TEXT in w for w in draft.warnings):
            issues.append("命中阻断证据但 warnings 缺少规定的警告文案")

    # 6. markdown 降级
    if draft.fallback_level == "markdown":
        issues.append("撰稿降级到 markdown 层，缺少结构化 JSON 报告")

    # 7. L3 临床禁忌规则引擎
    try:
        violations: List[ContraViolation] = l3_check_report(
            report=draft,
            features=features,
        )
    except Exception:  # noqa: BLE001
        logger.exception("scribe.L3 check_report crashed")
        violations = []

    for v in violations:
        prefix = "[L3-block]" if v.severity == "block" else "[L3-warn]"
        issues.append(
            f"{prefix} {v.rule_id}（{v.section} 段命中 '{v.matched_term}'）: {v.suggestion}"
        )

    return issues, invalid_ids


def _fail(state: PatientState, *, reason: str, error) -> Dict[str, Any]:
    return {
        "status": "failed",
        "updated_at": _utcnow_iso(),
        "human_review_needed": True,
        "human_review_reason": reason,
        "scribe_iterations": int(state.get("scribe_iterations", 0)) + 1,
        "errors": [error],
    }


__all__ = ["scribe_node", "NODE_NAME"]
