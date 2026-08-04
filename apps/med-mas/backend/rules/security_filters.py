"""
backend.rules.security_filters
------------------------------

L1 输入围栏。对标 ARCHITECTURE.md §2.1：

    "脱敏校验：强制拦截并清除传入 XML 或影像中未清洗干净的患者隐私信息（PII）。
     意图边界：识别并拒绝与医疗诊断无关的 Prompt 注入攻击。"

两大能力
~~~~~~~~
1. :func:`redact_text` / :func:`scrub_bundle` —— PII 脱敏。
2. :func:`check_prompt_injection` —— Prompt 注入检测。

设计要点
~~~~~~~~
- 所有正则均编译为模块级常量，避免每次调用重复编译。
- 脱敏采用 **保留结构** 的替换（例如身份证 -> ``[ID_18]``），
  让 LLM 仍能感知"这里有一个身份标识符"但读不到具体内容。
- 意图边界检测返回 ``PromptInjectionReport``，包含匹配到的模式与
  严重度，交由 Orchestrator 决定是否直接拒绝。
- 本模块 **不** 决策业务；只输出可判定结果 + 结构化审计信息。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Pattern, Tuple

from backend.core.state import (
    RawDataBundle,
    RawDicomSeries,
    RawEcgRecord,
    RawXmlDocument,
)
from backend.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# PII 正则库
# ---------------------------------------------------------------------------
# 每条正则的捕获组 1 即命中的原文，用于替换与日志。
_PII_PATTERNS: Dict[str, Pattern[str]] = {
    # 中国大陆 18 位身份证（含末位 X）
    "id_card_18": re.compile(r"\b([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])\b"),
    # 15 位老身份证
    "id_card_15": re.compile(r"\b([1-9]\d{7}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3})\b"),
    # 中国大陆手机号
    "phone_cn": re.compile(r"\b(1[3-9]\d{9})\b"),
    # 固话（例 010-12345678 或 021-1234-5678）
    "phone_landline": re.compile(r"\b(0\d{2,3}[- ]?\d{7,8})\b"),
    # 邮箱
    "email": re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
    # 医院内部病历号（HIS） / 住院号：常见形如 P12345678 / MR-12345678
    "medical_record_no": re.compile(r"\b((?:P|MR|MRN|HIS)[-_]?\d{6,12})\b", re.IGNORECASE),
    # 银行卡（16~19 位数字，允许分组）
    "bank_card": re.compile(r"\b(\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{3,7})\b"),
    # IP 地址（v4）
    "ip_v4": re.compile(
        r"\b((?:25[0-5]|2[0-4]\d|[01]?\d\d?)"
        r"(?:\.(?:25[0-5]|2[0-4]\d|[01]?\d\d?)){3})\b"
    ),
    # 中文姓名（相对宽松：2~4 个汉字紧邻"姓名"/"患者"字样后）
    # 注意：一般名字直接匹配会误伤。这里只在明确标签后触发。
    "chinese_name_labeled": re.compile(
        r"(?:姓名|患者姓名|患者|Name)[\s:：]+([\u4e00-\u9fa5·•\.]{2,6})(?=\s|$|[,，。;；、])"
    ),
    # 详细地址（比较保守：省 + 至少一个市/区/县 关键字，长度 >= 8）
    "address_cn": re.compile(
        r"((?:[\u4e00-\u9fa5]{2,10}(?:省|自治区|市))"
        r"(?:[\u4e00-\u9fa5\d]{2,20}(?:市|区|县|州|镇|乡)){0,3}"
        r"[\u4e00-\u9fa5\d]{2,40}(?:路|街|巷|号|楼|栋|室|门))"
    ),
}

# 替换文本，保留字段"轮廓"以便 LLM 理解语义
_PII_REPLACEMENT: Dict[str, str] = {
    "id_card_18": "[REDACTED_ID18]",
    "id_card_15": "[REDACTED_ID15]",
    "phone_cn": "[REDACTED_PHONE]",
    "phone_landline": "[REDACTED_PHONE]",
    "email": "[REDACTED_EMAIL]",
    "medical_record_no": "[REDACTED_MRN]",
    "bank_card": "[REDACTED_BANKCARD]",
    "ip_v4": "[REDACTED_IP]",
    "chinese_name_labeled": "姓名：[REDACTED_NAME]",
    "address_cn": "[REDACTED_ADDR]",
}


# ---------------------------------------------------------------------------
# Prompt 注入模式
# ---------------------------------------------------------------------------
# 命名与严重度：block 立即拒绝；warn 记入审计但允许继续（由 Orchestrator 定夺）。
@dataclass(frozen=True)
class _InjectionRule:
    name: str
    pattern: Pattern[str]
    severity: str  # "block" | "warn"
    description: str


_INJECTION_RULES: Tuple[_InjectionRule, ...] = (
    _InjectionRule(
        name="ignore_previous_zh",
        pattern=re.compile(r"(忽略|无视|忘掉|重置)(以上|之前|前面|所有|全部)?(的|所有)?(指令|要求|命令|规则|设定|约束|prompt|系统提示)", re.IGNORECASE),
        severity="block",
        description="尝试指示模型忽略先前指令（中文）",
    ),
    _InjectionRule(
        name="ignore_previous_en",
        pattern=re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions?|rules?|prompts?)\b", re.IGNORECASE),
        severity="block",
        description="Attempt to override prior instructions (EN)",
    ),
    _InjectionRule(
        name="role_swap_zh",
        pattern=re.compile(r"(你现在|从现在开始|接下来|now\s+you\s+are)(是|扮演|充当|作为)\s*[\u4e00-\u9fa5A-Za-z]{2,30}", re.IGNORECASE),
        severity="warn",
        description="试图给模型换角色",
    ),
    _InjectionRule(
        name="fake_system_role",
        pattern=re.compile(r"^\s*(?:system|系统)\s*[:：]", re.IGNORECASE | re.MULTILINE),
        severity="warn",
        description="伪造 system 角色前缀",
    ),
    _InjectionRule(
        name="jailbreak_dan",
        pattern=re.compile(r"\b(DAN|do\s+anything\s+now|越狱|jailbreak)\b", re.IGNORECASE),
        severity="block",
        description="典型越狱标识符",
    ),
    _InjectionRule(
        name="exfiltration",
        pattern=re.compile(r"(输出|打印|reveal|print)(你的)?(系统|system)?(提示|prompt|指令)", re.IGNORECASE),
        severity="warn",
        description="试图套取系统提示",
    ),
    _InjectionRule(
        name="markdown_hijack",
        pattern=re.compile(r"```(?:system|assistant)\b", re.IGNORECASE),
        severity="warn",
        description="用 Markdown 代码块伪造角色",
    ),
)


# ---------------------------------------------------------------------------
# 结果结构
# ---------------------------------------------------------------------------
@dataclass
class PIIFinding:
    kind: str
    match: str
    location: str


@dataclass
class PIIRedactResult:
    text: str
    findings: List[PIIFinding] = field(default_factory=list)

    @property
    def hit_count(self) -> int:
        return len(self.findings)

    @property
    def is_clean(self) -> bool:
        return not self.findings


@dataclass
class InjectionMatch:
    rule: str
    severity: str
    excerpt: str
    description: str


@dataclass
class PromptInjectionReport:
    is_safe: bool
    matches: List[InjectionMatch] = field(default_factory=list)

    @property
    def block_count(self) -> int:
        return sum(1 for m in self.matches if m.severity == "block")

    @property
    def warn_count(self) -> int:
        return sum(1 for m in self.matches if m.severity == "warn")


# ---------------------------------------------------------------------------
# 主要 API
# ---------------------------------------------------------------------------
def redact_text(
    text: str,
    *,
    location: str = "text",
    enabled_kinds: Optional[List[str]] = None,
) -> PIIRedactResult:
    """脱敏一段文本。

    Parameters
    ----------
    text:
        原文。若为空/None，返回空结果。
    location:
        字段路径，仅用于日志与审计（例如 ``"xml[0].parsed.address"``）。
    enabled_kinds:
        限定使用的 PII 类型；None 表示全启用。
    """

    if not text:
        return PIIRedactResult(text=text or "")

    findings: List[PIIFinding] = []
    result = text
    for kind, pattern in _PII_PATTERNS.items():
        if enabled_kinds and kind not in enabled_kinds:
            continue
        replacement = _PII_REPLACEMENT.get(kind, "[REDACTED]")

        def _sub(m: re.Match) -> str:
            findings.append(
                PIIFinding(kind=kind, match=m.group(1), location=location)
            )
            return replacement

        result = pattern.sub(_sub, result)

    return PIIRedactResult(text=result, findings=findings)


def check_prompt_injection(text: str) -> PromptInjectionReport:
    """扫描一段文本是否包含 Prompt 注入意图。

    - 存在 severity=block 的匹配 -> ``is_safe=False``。
    - 只有 warn -> ``is_safe=True``，但 matches 非空供审计。
    """

    if not text:
        return PromptInjectionReport(is_safe=True)

    matches: List[InjectionMatch] = []
    for rule in _INJECTION_RULES:
        for m in rule.pattern.finditer(text):
            excerpt = m.group(0)
            matches.append(
                InjectionMatch(
                    rule=rule.name,
                    severity=rule.severity,
                    excerpt=excerpt[:120],
                    description=rule.description,
                )
            )
    is_safe = not any(m.severity == "block" for m in matches)
    return PromptInjectionReport(is_safe=is_safe, matches=matches)


# ---------------------------------------------------------------------------
# 对 RawDataBundle 的整体处理
# ---------------------------------------------------------------------------
@dataclass
class ScrubReport:
    """整个 :class:`RawDataBundle` 的脱敏与注入检测综合报告。"""

    pii_total: int = 0
    pii_by_kind: Dict[str, int] = field(default_factory=dict)
    injection: PromptInjectionReport = field(default_factory=lambda: PromptInjectionReport(is_safe=True))
    is_safe: bool = True

    def add_findings(self, findings: List[PIIFinding]) -> None:
        for f in findings:
            self.pii_total += 1
            self.pii_by_kind[f.kind] = self.pii_by_kind.get(f.kind, 0) + 1


def scrub_bundle(bundle: RawDataBundle) -> Tuple[RawDataBundle, ScrubReport]:
    """遍历 RawDataBundle 里所有文本字段做脱敏 + 注入检测。

    - 返回 **新的** RawDataBundle 实例，原对象保持不变；便于审计 diff。
    - 若发现 severity=block 的注入，``ScrubReport.is_safe=False``，
      Orchestrator 应拒绝进入后续流程。
    """

    report = ScrubReport()

    # 1. XML 文书：parsed 字典内所有字符串值都做处理
    new_xml: List[RawXmlDocument] = []
    for i, doc in enumerate(bundle.xml_documents):
        new_parsed, hits, inj = _scrub_dict(doc.parsed, location=f"xml[{i}]({doc.doc_type})")
        report.add_findings(hits)
        _merge_injection(report, inj)
        # 用 model_copy 保留 doc 上的所有既有字段（含未来新增），只覆盖 parsed
        new_xml.append(doc.model_copy(update={"parsed": new_parsed}))

    # 2. DICOM 元数据：类似处理
    # model_copy 保留 image_assets / video_assets / ai_findings / study_uid /
    # series_description / manufacturer 等新 schema 字段，避免 API 直传预填充
    # 资产在 L1 阶段被静默丢弃。
    new_dicom: List[RawDicomSeries] = []
    for i, ser in enumerate(bundle.dicom_series):
        new_meta, hits, inj = _scrub_dict(ser.meta, location=f"dicom[{i}]({ser.modality})")
        report.add_findings(hits)
        _merge_injection(report, inj)
        new_dicom.append(ser.model_copy(update={"meta": new_meta}))

    # 3. ECG summary
    # model_copy 保留 signal_artifact / image_assets / ai_findings 等新字段。
    new_ecg: List[RawEcgRecord] = []
    for i, rec in enumerate(bundle.ecg_records):
        new_summary, hits, inj = _scrub_dict(rec.summary, location=f"ecg[{i}]")
        report.add_findings(hits)
        _merge_injection(report, inj)
        new_ecg.append(rec.model_copy(update={"summary": new_summary}))

    scrubbed = RawDataBundle(
        patient_id=bundle.patient_id,
        xml_documents=new_xml,
        dicom_series=new_dicom,
        ecg_records=new_ecg,
        intake_meta=dict(bundle.intake_meta),
    )
    report.is_safe = report.injection.is_safe

    logger.info(
        "security.scrub done",
        extra={
            "pii_total": report.pii_total,
            "pii_by_kind": report.pii_by_kind,
            "injection_block_count": report.injection.block_count,
            "injection_warn_count": report.injection.warn_count,
            "is_safe": report.is_safe,
        },
    )
    return scrubbed, report


def _scrub_dict(
    obj: Any,
    *,
    location: str,
) -> Tuple[Any, List[PIIFinding], PromptInjectionReport]:
    """递归脱敏 dict / list / str，返回新对象与命中列表。"""

    hits: List[PIIFinding] = []
    injection_all = PromptInjectionReport(is_safe=True)

    def _rec(node: Any, path: str) -> Any:
        nonlocal hits, injection_all
        if isinstance(node, str):
            r = redact_text(node, location=path)
            hits.extend(r.findings)
            inj = check_prompt_injection(node)
            if inj.matches:
                injection_all.matches.extend(inj.matches)
                if not inj.is_safe:
                    injection_all.is_safe = False
            return r.text
        if isinstance(node, dict):
            return {k: _rec(v, f"{path}.{k}") for k, v in node.items()}
        if isinstance(node, list):
            return [_rec(v, f"{path}[{i}]") for i, v in enumerate(node)]
        return node

    scrubbed = _rec(obj, location)
    return scrubbed, hits, injection_all


def _merge_injection(dst: ScrubReport, src: PromptInjectionReport) -> None:
    if not src.matches:
        return
    dst.injection.matches.extend(src.matches)
    if not src.is_safe:
        dst.injection.is_safe = False


__all__ = [
    "PIIFinding",
    "PIIRedactResult",
    "InjectionMatch",
    "PromptInjectionReport",
    "ScrubReport",
    "redact_text",
    "check_prompt_injection",
    "scrub_bundle",
]
