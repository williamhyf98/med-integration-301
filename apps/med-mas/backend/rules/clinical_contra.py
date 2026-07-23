"""
backend.rules.clinical_contra
-----------------------------

L3 临床禁忌输出围栏。对标 ARCHITECTURE.md §2.1：

    "硬规则库拦截：在 122B 模型输出前，经过本地轻量级 Python 规则引擎审查。"

设计目标
~~~~~~~~
1. **可扩展**：规则库以 :class:`ContraRule` 数据类声明，业务/医学团队
   可以按科室维护 JSON/YAML 表并动态注入。
2. **可解释**：每条违规都携带 rule_id / trigger / matched_term /
   suggestion，便于把 Critique 反馈组织成"可执行修改指令"。
3. **零 LLM**：完全本地正则/关键词匹配，避免为规则再花模型调用。

审查粒度
~~~~~~~~
- 输入：撰稿产出的 :class:`SOAPReport` + 已抽取的 :class:`ClinicalFeature`
  列表。
- 输出：:class:`List[ContraViolation]`，Critique Agent 或 workflow 层
  会据此决定是否强制降级为人工审核。

⚠️ 免责
~~~~~~
本文件所列示范规则 **不构成完整临床禁忌数据库**，仅用于展示规则引擎
运行方式。生产环境务必由临床药学团队补齐、审阅并版本化管理。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Pattern, Sequence

from backend.core.state import ClinicalFeature, SOAPReport
from backend.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------
@dataclass
class ContraRule:
    """单条临床禁忌规则。

    - ``trigger``：一个可调用对象；输入特征列表，返回 True 表示触发条件满足
      （例如 "存在肝功能异常"）。为空则始终触发。
    - ``blacklist_patterns``：一组正则，在报告文本中命中即违规。
    - ``severity``：违规严重度。``block`` 会直接触发外环回调重写；
      ``warn`` 会记入 warnings 数组，不阻断流程。
    - ``suggestion``：给撰稿智能体的可执行修改建议（用于反馈）。
    """

    rule_id: str
    description: str
    trigger: Optional[Callable[[Sequence[ClinicalFeature]], bool]]
    blacklist_patterns: List[Pattern[str]]
    severity: str  # "block" | "warn"
    suggestion: str = ""
    applies_to_sections: Sequence[str] = ("assessment", "plan")  # SOAP 段
    specialty_hint: Optional[str] = None


@dataclass
class ContraViolation:
    rule_id: str
    description: str
    severity: str
    matched_term: str
    section: str
    suggestion: str = ""


# ---------------------------------------------------------------------------
# 特征触发器（可复用的 helper）
# ---------------------------------------------------------------------------
def _has_specialty_abnormal(specialties: Iterable[str]) -> Callable[[Sequence[ClinicalFeature]], bool]:
    specs = {s.lower() for s in specialties}

    def _fn(features: Sequence[ClinicalFeature]) -> bool:
        for f in features:
            if f.specialty.lower() in specs and f.abnormality != "normal":
                return True
        return False

    return _fn


def _has_name_containing(keywords: Iterable[str]) -> Callable[[Sequence[ClinicalFeature]], bool]:
    kws = [k.lower() for k in keywords]

    def _fn(features: Sequence[ClinicalFeature]) -> bool:
        for f in features:
            name = (f.name or "").lower()
            if any(k in name for k in kws):
                return True
        return False

    return _fn


# ---------------------------------------------------------------------------
# 默认示范规则库（临床团队可扩充）
# ---------------------------------------------------------------------------
def _compile_patterns(terms: Iterable[str]) -> List[Pattern[str]]:
    """把中英文关键词编译成大小写不敏感的正则。"""

    patterns: List[Pattern[str]] = []
    for term in terms:
        # 简化边界：中文两侧无字词边界，英文两侧 \b
        if re.search(r"[\u4e00-\u9fa5]", term):
            patterns.append(re.compile(re.escape(term), re.IGNORECASE))
        else:
            patterns.append(re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE))
    return patterns


DEFAULT_RULES: List[ContraRule] = [
    # ---- 肝功能异常时的高风险药物（示范） -----------------------------
    ContraRule(
        rule_id="hepatic.NSAID_high_dose",
        description="肝功能异常患者慎用/禁用大剂量 NSAID",
        trigger=_has_specialty_abnormal(["hepatology"]),
        blacklist_patterns=_compile_patterns([
            "对乙酰氨基酚 大剂量",
            "acetaminophen high dose",
            "布洛芬 长期",
        ]),
        severity="block",
        suggestion="患者存在肝功能异常，请将 NSAID 剂量调整并添加肝功能监测建议",
        specialty_hint="hepatology",
    ),
    ContraRule(
        rule_id="hepatic.statin_add",
        description="肝功能显著异常患者新增他汀应谨慎",
        trigger=_has_specialty_abnormal(["hepatology"]),
        blacklist_patterns=_compile_patterns([
            "他汀",
            "statin",
            "阿托伐他汀",
            "瑞舒伐他汀",
            "atorvastatin",
            "rosuvastatin",
        ]),
        severity="warn",
        suggestion="肝酶异常时新增他汀需评估基线肝酶，plan 中应补充监测频次",
        specialty_hint="hepatology",
    ),

    # ---- 肾功能异常时的高风险药物 ------------------------------------
    ContraRule(
        rule_id="renal.NSAID",
        description="肾功能不全患者禁用/慎用 NSAID",
        trigger=_has_specialty_abnormal(["nephrology"]),
        blacklist_patterns=_compile_patterns([
            "NSAID",
            "布洛芬",
            "双氯芬酸",
            "萘普生",
            "ibuprofen",
            "diclofenac",
            "naproxen",
        ]),
        severity="block",
        suggestion="肾功能异常患者应避免 NSAID，改用对乙酰氨基酚常规剂量或其他镇痛策略",
        specialty_hint="nephrology",
    ),
    ContraRule(
        rule_id="renal.aminoglycoside",
        description="肾功能不全患者慎用氨基糖苷类抗菌药",
        trigger=_has_specialty_abnormal(["nephrology"]),
        blacklist_patterns=_compile_patterns([
            "庆大霉素",
            "阿米卡星",
            "妥布霉素",
            "gentamicin",
            "amikacin",
            "tobramycin",
        ]),
        severity="block",
        suggestion="肾功能异常患者应更换非肾毒性抗菌方案或调整剂量并加监测",
        specialty_hint="nephrology",
    ),
    ContraRule(
        rule_id="renal.contrast_agent",
        description="肾功能异常患者使用碘造影剂需评估 CIN 风险",
        trigger=_has_specialty_abnormal(["nephrology"]),
        blacklist_patterns=_compile_patterns([
            "碘造影剂",
            "iodinated contrast",
            "增强 CT",
            "增强扫描",
        ]),
        severity="warn",
        suggestion="plan 中应补充造影前水化与肾功能复查建议",
        specialty_hint="nephrology",
    ),

    # ---- 心衰/心动过缓的负性肌力/传导用药 ---------------------------
    ContraRule(
        rule_id="cardiology.bb_bradycardia",
        description="心动过缓禁用非选择性 β 阻滞剂高剂量",
        trigger=_has_name_containing(["bradycardia", "心动过缓", "窦性心动过缓"]),
        blacklist_patterns=_compile_patterns([
            "普萘洛尔 大剂量",
            "propranolol high dose",
        ]),
        severity="block",
        suggestion="心动过缓时应避免非选择性 β 阻滞剂高剂量，考虑心率目标下的选择性 β1 阻滞剂",
        specialty_hint="cardiology",
    ),

    # ---- 血液系统：抗凝药联用出血风险 --------------------------------
    ContraRule(
        rule_id="hematology.dual_antiplt_anticoag",
        description="血小板低下患者慎用抗凝 + 抗血小板双联",
        trigger=_has_name_containing(["血小板", "platelet"]),
        blacklist_patterns=_compile_patterns([
            "华法林 + 阿司匹林",
            "warfarin aspirin",
            "华法林联合阿司匹林",
        ]),
        severity="block",
        suggestion="血小板计数偏低时应重新评估抗栓策略、监测 INR 与 PLT",
        specialty_hint="hematology",
    ),

    # ---- 通用：绝对禁忌关键词（无 trigger，命中即警告） ----------------
    ContraRule(
        rule_id="general.pregnancy_teratogen",
        description="通用：妊娠期禁用致畸药物提示",
        trigger=None,
        blacklist_patterns=_compile_patterns([
            "异维A酸",
            "isotretinoin",
            "沙利度胺",
            "thalidomide",
            "华法林",  # 妊娠期禁用
        ]),
        severity="warn",
        suggestion="若患者可能妊娠或育龄，plan 应显式核对妊娠状态与替代方案",
    ),
]


# ---------------------------------------------------------------------------
# 引擎
# ---------------------------------------------------------------------------
def check_report(
    *,
    report: SOAPReport,
    features: Sequence[ClinicalFeature],
    ruleset: Optional[Sequence[ContraRule]] = None,
) -> List[ContraViolation]:
    """执行 L3 规则审查，返回违规列表（空列表 = 通过）。

    Parameters
    ----------
    report:
        Scribe 出稿的 :class:`SOAPReport`。
    features:
        Specialist 抽出的 :class:`ClinicalFeature` 列表；用于评估
        每条规则的 ``trigger``。
    ruleset:
        自定义规则集；缺省使用 :data:`DEFAULT_RULES`。
    """

    rules = list(ruleset) if ruleset is not None else DEFAULT_RULES

    # 双通路读取：优先从新 sections_md（9 段诊疗报告）取治疗/检查相关段，
    # 缺失时回退到旧 SOAP 4 字段（保证测试与旧数据兼容）。
    sections: Dict[str, str] = {
        "subjective": report.subjective or "",
        "objective": report.objective or "",
        "assessment": report.assessment or "",
        "plan": report.plan or "",
    }

    # 若 report 携带新 9 段结构，把治疗/检查/风险类段落也纳入扫描。
    # 规则的 applies_to_sections 默认是 ("assessment", "plan")；我们把新
    # 段落 alias 到这两个 key 上以最大化命中，避免规则本身改动。
    sections_md = getattr(report, "sections_md", None) or {}
    if sections_md:
        # 治疗类段落合并进 plan
        plan_extra = "\n\n".join(
            (sections_md.get(t) or "").strip()
            for t in ("初步治疗与处置建议", "建议检查与补充资料", "转诊/分级救治建议")
            if (sections_md.get(t) or "").strip()
            and (sections_md.get(t) or "").strip() != "暂不足以判断"
        )
        # 诊断/风险类段落合并进 assessment
        asmt_extra = "\n\n".join(
            (sections_md.get(t) or "").strip()
            for t in ("风险分层与危急提示", "建议诊断方向", "主要问题列表")
            if (sections_md.get(t) or "").strip()
            and (sections_md.get(t) or "").strip() != "暂不足以判断"
        )
        # 摘要类合并进 subjective（供未来规则用）
        subj_extra = (sections_md.get("病例综合摘要") or "").strip()
        if subj_extra and subj_extra != "暂不足以判断":
            sections["subjective"] = (sections["subjective"] + "\n\n" + subj_extra).strip()
        if asmt_extra:
            sections["assessment"] = (sections["assessment"] + "\n\n" + asmt_extra).strip()
        if plan_extra:
            sections["plan"] = (sections["plan"] + "\n\n" + plan_extra).strip()

    violations: List[ContraViolation] = []
    triggered_rules = 0
    skipped_rules = 0

    for rule in rules:
        if rule.trigger is not None:
            try:
                if not rule.trigger(features):
                    skipped_rules += 1
                    continue
            except Exception:  # noqa: BLE001
                logger.exception(
                    "clinical_contra.trigger raised",
                    extra={"rule_id": rule.rule_id},
                )
                skipped_rules += 1
                continue

        triggered_rules += 1
        for section_name in rule.applies_to_sections:
            section_text = sections.get(section_name, "")
            if not section_text:
                continue
            for pattern in rule.blacklist_patterns:
                m = pattern.search(section_text)
                if m:
                    violations.append(
                        ContraViolation(
                            rule_id=rule.rule_id,
                            description=rule.description,
                            severity=rule.severity,
                            matched_term=m.group(0),
                            section=section_name,
                            suggestion=rule.suggestion,
                        )
                    )

    logger.info(
        "clinical_contra.check done",
        extra={
            "n_rules": len(rules),
            "n_triggered": triggered_rules,
            "n_skipped": skipped_rules,
            "n_violations": len(violations),
            "block_count": sum(1 for v in violations if v.severity == "block"),
            "warn_count": sum(1 for v in violations if v.severity == "warn"),
            "violation_rule_ids": sorted({v.rule_id for v in violations}),
        },
    )
    return violations


def summarize_violations(violations: Sequence[ContraViolation]) -> str:
    """把违规列表拍成一行可读文本，供反馈或警告使用。"""

    if not violations:
        return ""
    parts = [
        f"[{v.severity}] {v.rule_id}: {v.description} "
        f"（{v.section} 段命中 '{v.matched_term}'）"
        for v in violations
    ]
    return "; ".join(parts)


__all__ = [
    "ContraRule",
    "ContraViolation",
    "DEFAULT_RULES",
    "check_report",
    "summarize_violations",
]
