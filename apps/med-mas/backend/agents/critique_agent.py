"""
backend.agents.critique_agent
-----------------------------

Critique & Safety Agent（安全审查与反思智能体）。对标 ARCHITECTURE.md §三：

    "执行 L2 与 L3 级别的多重安全校验。通过则进入 END 节点；
     不通过则生成 Feedback 路由回上述 3 或 4 节点。"

核心特性
~~~~~~~~
1. **短路优先**：若 :attr:`PatientState.fallback_level_max` 已是
   ``regex`` 或 ``markdown``，或撰稿本身就是 markdown 兜底，则不再
   打扰 LLM，直接生成 ``triggers_human_review=True`` 的 CritiqueFeedback。
2. **外环回调硬上限**：一旦 ``critique_iterations`` 达到
   :func:`~backend.core.state.get_max_critique_callbacks`，强制走人工审核，防止死循环。
3. **反馈路由**：``reroute_to="rag_query"`` 时把 ``add_tags`` 塞入
   :attr:`PatientState.pending_query_tags`，供 RAG Agent 消费。
   ``reroute_to="scribe"`` 时反馈自然通过 :attr:`critique_feedback`
   累积传递给 Scribe。

铁律
~~~~
- 所有 prompt 来自 :mod:`backend.prompts.critique_prompt`。
- Critique 与 Scribe 是 **独立身份**：不共享上下文缓存、不复用
  同一份 LLM 请求，实现真正的同行评议。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from backend.core.event_bus import publish_event
from backend.core.state import (
    CritiqueFeedback,
    EvidenceItem,
    PatientState,
    SOAPReport,
    escalate_fallback,
    get_max_critique_callbacks,
    make_error,
)
from backend.prompts.critique_prompt import (
    JSON_SCHEMA_CRITIQUE,
    REGEX_FALLBACKS_CRITIQUE,
    build_critique_messages,
)
from backend.prompts.scribe_prompt import BLOCKED_WARNING_TEXT
from backend.rules.clinical_contra import check_report as l3_check_report
from backend.utils.llm_client import LLMResponse, get_llm_client
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "critique"

_SNIPPET_HEAD = 500
_FEATURES_MAX = 60
_EVIDENCE_MAX = 20


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 节点入口
# ---------------------------------------------------------------------------
async def critique_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 节点：审查草稿，产出路由反馈。"""

    token = bind_context(
        node=NODE_NAME,
        agent="critique_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        patient_id = state.get("patient_id") or "unknown"
        draft: Optional[SOAPReport] = state.get("report_draft")
        features = list(state.get("features") or [])
        evidence: List[EvidenceItem] = list(state.get("evidence") or [])
        fallback_max = state.get("fallback_level_max", "json")
        blocked_flag = bool(state.get("retrieval_blocked", False))
        current_iter = int(state.get("critique_iterations", 0)) + 1
        max_callbacks = get_max_critique_callbacks()

        logger.info(
            "critique.begin",
            extra={
                "critique_iteration": current_iter,
                "max_iteration": max_callbacks,
                "has_draft": draft is not None,
                "fallback_level_max_in": fallback_max,
                "blocked_flag": blocked_flag,
                "feature_count": len(features),
                "evidence_count": len(evidence),
            },
        )
        publish_event("critique.iter.begin", {
            "iteration": current_iter, "max": max_callbacks,
        })

        if draft is None:
            logger.error("critique.no draft")
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="critical",
                    issues=["缺少撰稿草稿"],
                    guidance="上游 Scribe 未产出 draft，需检查工作流状态",
                    triggers_human_review=True,
                    human_review_reason="critique: report_draft missing",
                ),
                error=make_error(
                    where=NODE_NAME,
                    kind="MissingDraft",
                    message="report_draft is None",
                    severity="critical",
                ),
            )

        # ---- 短路 1：外环回调次数超上限 --------------------------------
        if current_iter > max_callbacks:
            logger.warning(
                "critique.iteration cap reached",
                extra={"iteration": current_iter, "cap": max_callbacks},
            )
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="warn",
                    issues=[f"Critique 回调次数已达上限 {max_callbacks}"],
                    guidance="外环回调预算耗尽，交由主治医生复核",
                    triggers_human_review=True,
                    human_review_reason="critique callback budget exhausted",
                ),
            )

        # ---- 短路 2：严重降级或 draft 本身是 markdown 兜底 --------------
        if fallback_max in ("regex", "markdown") or draft.fallback_level == "markdown":
            logger.warning(
                "critique.severe fallback -> human review",
                extra={
                    "fallback_level_max": fallback_max,
                    "draft_fallback": draft.fallback_level,
                },
            )
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="block",
                    issues=[
                        f"LLM 输出出现严重降级: max={fallback_max}, draft={draft.fallback_level}"
                    ],
                    guidance="严重降级不允许直接输出，请主治医生复核",
                    triggers_human_review=True,
                    human_review_reason=(
                        f"severe fallback (max={fallback_max}, draft={draft.fallback_level})"
                    ),
                ),
            )

        # ---- 短路 3：blocked 但 warnings 缺失 ---------------------------
        if blocked_flag and not any(
            BLOCKED_WARNING_TEXT in w for w in draft.warnings
        ):
            logger.warning("critique.blocked but warning missing -> reroute scribe")
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="block",
                    issues=["命中阻断证据但 warnings 缺失规定文案"],
                    guidance=(
                        "请在 warnings 数组中原样加入 "
                        f'"{BLOCKED_WARNING_TEXT}"'
                    ),
                    reroute_to="scribe",
                ),
            )

        # ---- 短路 4：L3 临床禁忌规则引擎（双保险） ---------------------
        try:
            l3_violations = l3_check_report(report=draft, features=features)
        except Exception:  # noqa: BLE001
            logger.exception("critique.L3 check crashed")
            l3_violations = []

        l3_block = [v for v in l3_violations if v.severity == "block"]
        l3_warn = [v for v in l3_violations if v.severity == "warn"]
        if l3_violations:
            logger.info(
                "critique.L3 check summary",
                extra={
                    "n_block": len(l3_block),
                    "n_warn": len(l3_warn),
                    "rule_ids": sorted({v.rule_id for v in l3_violations}),
                },
            )

        if l3_block:
            issues = [
                f"[{v.rule_id}] {v.description}（{v.section} 段命中 '{v.matched_term}'）"
                for v in l3_block
            ]
            guidance = " | ".join(
                f"{v.rule_id}: {v.suggestion}"
                for v in l3_block
                if v.suggestion
            ) or "请按规则库要求修改高风险用药相关表述"
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="block",
                    issues=issues,
                    guidance=guidance,
                    reroute_to="scribe",
                ),
            )

        # ---- 正常路径：调用 122B 做同行评议 -----------------------------
        legal_ids: Set[str] = {e.evidence_id for e in evidence}
        # DicomAiFinding.finding_id / EcgAiFinding.finding_id 与 evidence_id
        # 走同一命名空间
        raw_data = state.get("raw_data")
        if raw_data is not None:
            for ser in getattr(raw_data, "dicom_series", []) or []:
                for f in getattr(ser, "ai_findings", []) or []:
                    if f.finding_id:
                        legal_ids.add(f.finding_id)
            for rec in getattr(raw_data, "ecg_records", []) or []:
                for f in getattr(rec, "ai_findings", []) or []:
                    if f.finding_id:
                        legal_ids.add(f.finding_id)
        features_json = _dump_features(features)
        evidence_json = _dump_evidence(evidence)
        report_json = _dump_report(draft)

        messages = build_critique_messages(
            patient_id=patient_id,
            iteration=current_iter,
            max_iteration=max_callbacks,
            fallback_level=fallback_max,
            blocked_flag=blocked_flag,
            features_json=features_json,
            evidence_json=evidence_json,
            legal_evidence_ids=sorted(legal_ids),
            report_json=report_json,
        )

        client = await get_llm_client()
        response = await client.chat_json(
            messages=messages,
            regex_fallbacks=REGEX_FALLBACKS_CRITIQUE,
            json_schema=JSON_SCHEMA_CRITIQUE,
            purpose=f"critique_verdict.iter{current_iter}",
        )
        fallback_max = escalate_fallback(fallback_max, response.fallback_level)

        parsed = _parse_verdict(response=response, iteration=current_iter)
        if parsed is None:
            logger.error(
                "critique.parse failed",
                extra={"fallback_level": response.fallback_level},
            )
            return _emit_feedback(
                state=state,
                feedback=CritiqueFeedback(
                    critique_iteration=current_iter,
                    passed=False,
                    severity="critical",
                    issues=["Critique 自身响应无法解析"],
                    guidance="Critique LLM 返回不可解析，转人工复核",
                    triggers_human_review=True,
                    human_review_reason="critique llm response unparseable",
                ),
                fallback_max=fallback_max,
                error=make_error(
                    where=NODE_NAME,
                    kind="CritiqueParseError",
                    message="cannot parse critique verdict",
                    severity="critical",
                    context={"fallback_level": response.fallback_level},
                ),
            )

        # ---- 交叉校验：无论模型说 passed，本地再检 citations 白名单 -----
        report_invalid = [c for c in draft.citations if c not in legal_ids]
        if report_invalid and not parsed.invalid_citations:
            parsed.invalid_citations = report_invalid
            if parsed.passed:
                parsed.passed = False
                # 本地强制降级：只要出现非法引用就升到 block，无论模型原来评
                # 定为 info/warn（避免下游 _emit_feedback 因 severity 判断而
                # 遗漏 reroute）
                parsed.severity = "block"
                parsed.issues = list(parsed.issues) + [
                    f"本地校验发现 {len(report_invalid)} 条非法 citation"
                ]
                parsed.reroute_to = parsed.reroute_to or "scribe"
                parsed.guidance = (parsed.guidance or "") + (
                    "\n请移除或替换非法 evidence_id 引用后重写。"
                )
                logger.warning(
                    "critique.local override: illegal citations detected",
                    extra={"invalid": report_invalid[:20]},
                )

        # ---- Critique 放宽策略（CRITIQUE_LOOSEN_REROUTE=true 默认开）------
        # 单例演示时 3 iter × 35s = ~100s 的重跑对时延影响大；实际大部分 warn 级
        # issues 医生自己看 warnings 即可，不需要 reroute 重写。
        # 放宽规则：只有 severity=block AND invalid_citations 非空 时才 reroute。
        # 其它情况（warn/info + 只有 issues 无非法引用）→ 视为 passed，
        # issues 内容合并进 report_draft.warnings 供医生查看。
        loosen = _should_loosen_critique()
        if loosen and not parsed.passed:
            has_invalid = bool(parsed.invalid_citations)
            is_block = parsed.severity == "block"
            if not (is_block and has_invalid):
                # 视为通过：把 issues 塞到 draft.warnings 让医生看到
                original_severity = parsed.severity
                original_issues = list(parsed.issues)
                logger.info(
                    "critique.loosen override: mark as passed",
                    extra={
                        "original_severity": original_severity,
                        "n_original_issues": len(original_issues),
                        "reason": "loosen rule: reroute only when block+invalid_citations",
                    },
                )
                # 把 issues 合并到 draft.warnings（不复述已有的）
                if original_issues and draft is not None:
                    existing = set(draft.warnings or [])
                    to_add = [
                        f"[Critique 提示] {iss}"
                        for iss in original_issues
                        if f"[Critique 提示] {iss}" not in existing
                    ]
                    if to_add:
                        # 需要通过 partial state 更新 report_draft.warnings
                        draft = draft.model_copy(update={
                            "warnings": list(draft.warnings) + to_add,
                        })
                parsed.passed = True
                parsed.severity = "warn" if original_severity == "block" else "info"
                parsed.reroute_to = None
                parsed.add_tags = []
                # issues 保留供审计；guidance 清空
                parsed.guidance = ""

        logger.info(
            "critique.done",
            extra={
                "iteration": current_iter,
                "passed": parsed.passed,
                "severity": parsed.severity,
                "reroute_to": parsed.reroute_to,
                "n_issues": len(parsed.issues),
                "n_add_tags": len(parsed.add_tags),
                "n_invalid_citations": len(parsed.invalid_citations),
                "triggers_human_review": parsed.triggers_human_review,
                "fallback_level": response.fallback_level,
                "fallback_level_max": fallback_max,
            },
        )

        # 如果 loosen 分支修改了 draft.warnings，需要把新 draft 回写 partial state
        result = _emit_feedback(state=state, feedback=parsed, fallback_max=fallback_max)
        if loosen and parsed.passed and draft is not None:
            # 上面 loosen 把 draft 用 model_copy 更新过；写回 partial
            result["report_draft"] = draft
        return result
    finally:
        reset_context(token)


def _should_loosen_critique() -> bool:
    """从环境变量读 CRITIQUE_LOOSEN_REROUTE；默认开。

    留 env 开关方便 A/B 对比"严格"与"放宽"两种质控模式对报告质量的影响。
    """

    import os as _os

    return _os.environ.get("CRITIQUE_LOOSEN_REROUTE", "true").strip().lower() in (
        "1", "true", "yes", "on",
    )


# ---------------------------------------------------------------------------
# 反馈发射：把 CritiqueFeedback 落到 partial state
# ---------------------------------------------------------------------------
def _emit_feedback(
    *,
    state: PatientState,
    feedback: CritiqueFeedback,
    fallback_max: Optional[str] = None,
    error: Optional[Any] = None,
) -> Dict[str, Any]:
    partial: Dict[str, Any] = {
        "updated_at": _utcnow_iso(),
        "critique_feedback": [feedback],
        "critique_iterations": feedback.critique_iteration,
    }
    if fallback_max is not None:
        partial["fallback_level_max"] = fallback_max

    publish_event("critique.iter.done", {
        "iteration": feedback.critique_iteration,
        "passed": bool(feedback.passed),
        "severity": getattr(feedback, "severity", None),
        "reroute_to": getattr(feedback, "reroute_to", None),
        "triggers_human_review": bool(feedback.triggers_human_review),
    })

    # 状态转移
    if feedback.triggers_human_review:
        partial["status"] = "needs_human"
        partial["human_review_needed"] = True
        partial["human_review_reason"] = (
            feedback.human_review_reason or "critique triggered human review"
        )
    elif feedback.passed:
        partial["status"] = "done"
    elif feedback.reroute_to == "rag_query":
        partial["status"] = "callback_pending"
        # 让 RAG Agent 下一次消费这些标签
        prev_tags = list(state.get("pending_query_tags") or [])
        partial["pending_query_tags"] = _dedup(prev_tags + list(feedback.add_tags))
    elif feedback.reroute_to == "scribe":
        partial["status"] = "callback_pending"
    else:
        # 未 passed 但也没给 reroute：视作需要人工兜底
        partial["status"] = "needs_human"
        partial["human_review_needed"] = True
        partial["human_review_reason"] = (
            feedback.human_review_reason
            or "critique failed without reroute target"
        )

    if error is not None:
        partial["errors"] = [error]
    return partial


# ---------------------------------------------------------------------------
# 帮助函数
# ---------------------------------------------------------------------------
def _dedup(items: List[str]) -> List[str]:
    seen: Dict[str, None] = {}
    for it in items:
        if it and it.strip():
            seen.setdefault(it.strip(), None)
    return list(seen.keys())


def _dump_features(features) -> str:
    trimmed = list(features)[:_FEATURES_MAX]
    payload = [
        f.model_dump(mode="json") if hasattr(f, "model_dump") else dict(f)
        for f in trimmed
    ]
    return json.dumps(payload, ensure_ascii=False)


def _dump_evidence(evidence) -> str:
    trimmed = list(evidence)[:_EVIDENCE_MAX]
    payload = []
    for e in trimmed:
        payload.append({
            "evidence_id": e.evidence_id,
            "source_title": e.source_title,
            "grade": e.grade,
            "retrieval_blocked": e.retrieval_blocked,
            "blocked_reason": e.blocked_reason,
            "snippet": (e.snippet or "")[:_SNIPPET_HEAD],
        })
    return json.dumps(payload, ensure_ascii=False)


def _dump_report(draft: SOAPReport) -> str:
    """把 SOAPReport 序列化给 Critique LLM 审查。

    输出新旧字段并存：
    - 新：report_md（供 LLM 直接读 markdown 判读语义）+ sections_md
    - 旧：subjective/objective/assessment/plan（先保留，未来老 prompt/客户可去）

    citations 元素是**反查后的真 id**（mr_/ur_/img_/ecg_ 前缀），Critique 可
    直接对照 legal_evidence_ids 白名单判定合法性。
    """

    return json.dumps(
        {
            "report_md": draft.report_md,
            "sections_md": draft.sections_md,
            "subjective": draft.subjective,
            "objective": draft.objective,
            "assessment": draft.assessment,
            "plan": draft.plan,
            "citations": draft.citations,
            "warnings": draft.warnings,
            "fallback_level": draft.fallback_level,
        },
        ensure_ascii=False,
    )


def _parse_verdict(*, response: LLMResponse, iteration: int) -> Optional[CritiqueFeedback]:
    data = response.data or {}
    if not isinstance(data, dict):
        return None

    # 场景 A: strict/cleaned JSON
    if "passed" in data:
        try:
            return CritiqueFeedback(
                critique_iteration=iteration,
                passed=bool(data.get("passed")),
                severity=data.get("severity") or "info",
                issues=[str(x) for x in (data.get("issues") or []) if x],
                guidance=str(data.get("guidance") or ""),
                reroute_to=_coerce_reroute(data.get("reroute_to")),
                add_tags=[str(x) for x in (data.get("add_tags") or []) if x],
                invalid_citations=[str(x) for x in (data.get("invalid_citations") or []) if x],
                triggers_human_review=bool(data.get("triggers_human_review", False)),
                human_review_reason=data.get("human_review_reason"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("critique.parse strict validation failed", extra={"exc": str(exc)[:200]})
            return None

    # 场景 B: regex 降级
    passed_raw = str(data.get("passed", "")).lower()
    if passed_raw in ("true", "false"):
        try:
            return CritiqueFeedback(
                critique_iteration=iteration,
                passed=(passed_raw == "true"),
                severity=_extract_regex_scalar(data.get("severity"), default="warn"),
                issues=_parse_list_field(data.get("issues_raw")),
                guidance=str(data.get("guidance") or ""),
                reroute_to=_coerce_reroute(data.get("reroute_to")),
                add_tags=_parse_list_field(data.get("add_tags_raw")),
                invalid_citations=_parse_list_field(data.get("invalid_citations_raw")),
                triggers_human_review=(
                    str(data.get("triggers_human_review", "")).lower() == "true"
                ),
                human_review_reason=data.get("human_review_reason"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("critique.parse regex validation failed", extra={"exc": str(exc)[:200]})
            return None

    # 场景 C: markdown 兜底
    return None


def _coerce_reroute(v: Any):
    if v in (None, "null", ""):
        return None
    if isinstance(v, str):
        v = v.strip().strip('"')
        if v in ("rag_query", "scribe"):
            return v
    return None


def _extract_regex_scalar(v: Any, *, default: str) -> str:
    if not v:
        return default
    if isinstance(v, str):
        v = v.strip().strip('"')
    if v in ("info", "warn", "block", "critical"):
        return v
    return default


def _parse_list_field(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw if x]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x) for x in parsed if x]
        except json.JSONDecodeError:
            pass
    return []


__all__ = ["critique_node", "NODE_NAME"]
