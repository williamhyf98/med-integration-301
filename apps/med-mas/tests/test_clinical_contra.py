"""tests.test_clinical_contra

覆盖 L3 临床禁忌规则引擎：命中、trigger 过滤、severity 分级。
"""

from __future__ import annotations

from backend.core.state import ClinicalFeature, SOAPReport
from backend.rules.clinical_contra import (
    DEFAULT_RULES,
    ContraRule,
    check_report,
    summarize_violations,
)


def _make_report(assessment="", plan=""):
    return SOAPReport(
        subjective="s",
        objective="o",
        assessment=assessment or "初步考虑",
        plan=plan or "建议观察",
        citations=[],
        warnings=[],
    )


def _renal_feature():
    return ClinicalFeature(
        specialty="nephrology",
        source="lab",
        name="血肌酐",
        value="210",
        abnormality="high",
        severity="moderate",
    )


def _hepatic_feature():
    return ClinicalFeature(
        specialty="hepatology",
        source="lab",
        name="ALT",
        value="180",
        abnormality="high",
        severity="moderate",
    )


def test_renal_nsaid_block_when_renal_abnormal():
    features = [_renal_feature()]
    draft = _make_report(plan="建议口服 布洛芬 每次 200mg")
    violations = check_report(report=draft, features=features)
    kinds = {v.rule_id for v in violations}
    assert "renal.NSAID" in kinds
    assert any(v.severity == "block" for v in violations if v.rule_id == "renal.NSAID")


def test_renal_nsaid_not_triggered_when_no_renal_feature():
    """无肾功能异常时不应触发 renal.NSAID"""

    features = [_hepatic_feature()]  # 只有肝
    draft = _make_report(plan="建议口服 布洛芬 每次 200mg")
    violations = check_report(report=draft, features=features)
    assert not any(v.rule_id == "renal.NSAID" for v in violations)


def test_renal_contrast_warn():
    features = [_renal_feature()]
    draft = _make_report(plan="建议行增强 CT 检查")
    violations = check_report(report=draft, features=features)
    contrast = [v for v in violations if v.rule_id == "renal.contrast_agent"]
    assert contrast, "增强 CT 应触发 renal.contrast_agent"
    assert contrast[0].severity == "warn"


def test_pregnancy_teratogen_warn_no_trigger():
    """没有 trigger 的通用规则，命中即 warn"""

    features = [_hepatic_feature()]
    draft = _make_report(plan="拟给予华法林抗凝")
    violations = check_report(report=draft, features=features)
    assert any(v.rule_id == "general.pregnancy_teratogen" for v in violations)


def test_summarize_violations_readable():
    features = [_renal_feature()]
    draft = _make_report(plan="布洛芬 缓解疼痛")
    violations = check_report(report=draft, features=features)
    text = summarize_violations(violations)
    assert "block" in text
    assert "renal" in text


def test_clean_report_passes():
    features = [_renal_feature()]
    draft = _make_report(assessment="慢性肾病", plan="建议调整生活方式，定期复查")
    violations = check_report(report=draft, features=features)
    # 允许 warn 但不允许 block
    assert not any(v.severity == "block" for v in violations)


def test_custom_ruleset_supported():
    """接受调用方注入的自定义规则集。"""

    import re

    rule = ContraRule(
        rule_id="custom.test",
        description="test rule",
        trigger=None,
        blacklist_patterns=[re.compile(r"\bmagic\b", re.IGNORECASE)],
        severity="warn",
        suggestion="don't say magic",
    )
    draft = _make_report(plan="use magic pill")
    violations = check_report(report=draft, features=[], ruleset=[rule])
    assert len(violations) == 1
    assert violations[0].rule_id == "custom.test"
