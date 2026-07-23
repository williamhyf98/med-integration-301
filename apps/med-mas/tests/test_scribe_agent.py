"""tests.test_scribe_agent

覆盖 Scribe Agent 的关键行为：
- _dump_ai_findings 从 raw_data.dicom_series[*].ai_findings +
  raw_data.ecg_records[*].ai_findings 抽取候选清单（限量 / 摘 narrative）
- build_scribe_messages 收到 ai_findings_json 时会插入
  "AI 影像/心电所见候选" 段，system prompt 提到 img_/ecg_ 前缀合法
- Scribe legal_ids 白名单包含 DicomAiFinding.finding_id 与
  EcgAiFinding.finding_id：模型返回含 img_* 的 citation 能通过本地审计
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest

from backend.agents.scribe_agent import _dump_ai_findings, scribe_node
from backend.core.state import (
    ClinicalFeature,
    DicomAiFinding,
    EcgAiFinding,
    EvidenceItem,
    PatientState,
    RawDataBundle,
    RawDicomSeries,
    RawEcgRecord,
    SOAPReport,
    initial_state,
)
from backend.prompts.scribe_prompt import build_scribe_messages
from backend.utils.llm_client import LLMResponse


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------
def _make_series_with_finding(
    series_id: str = "1.2.3", finding_id: str = "img_abc123def456"
) -> RawDicomSeries:
    return RawDicomSeries(
        series_id=series_id,
        modality="CR",
        body_part="CHEST",
        meta={"Modality": "CR"},
        ai_findings=[
            DicomAiFinding(
                finding_id=finding_id,
                series_id=series_id,
                modality="CR",
                body_part="CHEST",
                narrative="双肺纹理增粗，未见明显实变影",
                quantitative=[
                    {"metric": "心胸比", "value": "0.51", "unit": "",
                     "reference_range": "<0.5", "abnormality": "high"},
                ],
                detected_findings=[],
                source_image_paths=["/tmp/a.png"],
                retrieval_blocked=False,
            )
        ],
    )


def _make_ecg_with_finding(
    record_id: str = "ecg:bimodal:demo:abcd",
    finding_id: str = "ecg_1234567890ab",
) -> RawEcgRecord:
    return RawEcgRecord(
        record_id=record_id,
        lead_count=12,
        duration_seconds=10.0,
        sampling_rate_hz=500.0,
        summary={"source_kind": "aecg_xml_bimodal"},
        ai_findings=[
            EcgAiFinding(
                finding_id=finding_id,
                record_id=record_id,
                narrative="窦性心律不齐，心率 78 次/分，未见 ST-T 明显改变",
                quantitative=[
                    {"metric": "heart_rate_bpm", "value": 78, "unit": "bpm",
                     "reference_range": "60-100", "abnormality": "normal"},
                ],
                detected_findings=[],
                source_image_paths=["/tmp/ecg.png"],
                retrieval_blocked=False,
            )
        ],
    )


# ---------------------------------------------------------------------------
# _dump_ai_findings
# ---------------------------------------------------------------------------
def test_dump_ai_findings_empty_raw_data_returns_empty_list():
    assert _dump_ai_findings(None) == "[]"

    empty_bundle = RawDataBundle(patient_id="P0")
    assert _dump_ai_findings(empty_bundle) == "[]"


def test_dump_ai_findings_extracts_dicom_and_ecg():
    bundle = RawDataBundle(
        patient_id="P1",
        dicom_series=[_make_series_with_finding()],
        ecg_records=[_make_ecg_with_finding()],
    )
    payload = json.loads(_dump_ai_findings(bundle))
    assert isinstance(payload, list)
    assert len(payload) == 2

    dicom_item = next(x for x in payload if x["source_kind"] == "dicom")
    assert dicom_item["finding_id"] == "img_abc123def456"
    assert dicom_item["modality"] == "CR"
    assert dicom_item["body_part"] == "CHEST"
    assert "双肺纹理" in dicom_item["narrative"]
    assert dicom_item["key_quantitative"][0]["metric"] == "心胸比"
    assert dicom_item["retrieval_blocked"] is False

    ecg_item = next(x for x in payload if x["source_kind"] == "ecg")
    assert ecg_item["finding_id"] == "ecg_1234567890ab"
    assert ecg_item["record_id"].startswith("ecg:bimodal:")
    assert "窦性" in ecg_item["narrative"]
    assert ecg_item["key_quantitative"][0]["metric"] == "heart_rate_bpm"


def test_dump_ai_findings_truncates_narrative():
    long_narr = "A" * 500
    bundle = RawDataBundle(
        patient_id="P2",
        dicom_series=[
            RawDicomSeries(
                series_id="s1", modality="CR",
                ai_findings=[
                    DicomAiFinding(
                        finding_id="img_long0000000a",
                        series_id="s1", modality="CR",
                        narrative=long_narr,
                    )
                ],
            )
        ],
    )
    payload = json.loads(_dump_ai_findings(bundle))
    assert len(payload[0]["narrative"]) <= 240


def test_dump_ai_findings_caps_at_max():
    # 造 30 条 findings；应被截到 24
    bundle = RawDataBundle(
        patient_id="P3",
        dicom_series=[
            RawDicomSeries(
                series_id=f"s{i}", modality="CR",
                ai_findings=[
                    DicomAiFinding(
                        finding_id=f"img_{i:012d}",
                        series_id=f"s{i}", modality="CR",
                        narrative=f"finding {i}",
                    )
                ],
            )
            for i in range(30)
        ],
    )
    payload = json.loads(_dump_ai_findings(bundle))
    assert len(payload) == 24


# ---------------------------------------------------------------------------
# build_scribe_messages · numbered_list 段落插入 & 系统 prompt 契约
# ---------------------------------------------------------------------------
def test_build_messages_inserts_numbered_list_section():
    """numbered_list 里出现的 [N] 前缀行应原样出现在 user 段。"""

    numbered = (
        "[1] MedRAS · A1 · 《心力衰竭指南》 · 心衰患者应首选 ACEI/ARB\n"
        "[2] DICOM · CR/CHEST · 心胸比 0.51 稍高\n"
    )
    messages = build_scribe_messages(
        patient_id="P",
        features_json="[]",
        numbered_list=numbered,
        iteration=1,
        max_iteration=3,
        blocked_flag=False,
    )
    user = messages[1]["content"]
    assert "可引用候选清单" in user
    assert "[1] MedRAS" in user
    assert "[2] DICOM" in user


def test_build_messages_feedback_section_when_critique():
    """critique_issues 非空时应插入反馈段。"""

    messages = build_scribe_messages(
        patient_id="P",
        features_json="[]",
        numbered_list="[1] MedRAS · A1 · foo · bar",
        iteration=2,
        max_iteration=3,
        blocked_flag=False,
        critique_issues=["citations 有越界数字"],
        critique_guidance="只允许使用 1..N 范围内的整数",
        invalid_citations=[99],
    )
    user = messages[1]["content"]
    assert "Critique 反馈" in user
    assert "越界数字" in user
    assert "99" in user


def test_system_prompt_uses_new_diagnosis_list_contract():
    """新格式 system prompt 必须包含诊断列表 + 四步方案 + [N] 引用契约。"""

    messages = build_scribe_messages(
        patient_id="P",
        features_json="[]",
        numbered_list="[1] MedRAS · A1 · foo · bar",
        iteration=1,
        max_iteration=3,
        blocked_flag=False,
    )
    system = messages[0]["content"]
    # 诊断列表核心规则
    assert "覆盖完整" in system
    assert "优先级排序" in system
    assert "因果层级" in system
    # 四步方案字段
    for field in ("status_eval", "recommended_checks", "complication_risks", "treatment"):
        assert field in system, f"system prompt missing four-step field: {field}"
    # 输出契约
    assert "diagnoses" in system
    assert "citations" in system
    assert "parent_id" in system


# ---------------------------------------------------------------------------
# scribe_node · [N] 数字反查为真 id + 9 段 markdown 解析
# ---------------------------------------------------------------------------
class _FakeLLMClient:
    """最小 mock：让 chat_json 返回预设 report JSON，绕过 122B。"""

    def __init__(self, payload: Dict[str, Any]):
        self._payload = payload

    async def chat_json(self, *, messages, regex_fallbacks, json_schema, purpose):
        return LLMResponse(
            content=json.dumps(self._payload, ensure_ascii=False),
            data=dict(self._payload),
            fallback_level="json",
            model="fake",
            usage={"total_tokens": 100},
            latency_ms=1,
            attempts=1,
            request_id="fake_1",
        )


def _make_report_md(cite_marks: str = "[1]") -> str:
    """构造合法的 9 段 Markdown 报告；至少一段有实质内容。"""

    return (
        "### 【病例综合摘要】\n"
        f"- 中老年患者以胸闷、活动后气促入院。{cite_marks}\n"
        "- 既往高血压 3 年。\n\n"
        "### 【主要问题列表】\n"
        "- 胸闷伴气促。\n"
        "- 高血压未达标。\n\n"
        "### 【风险分层与危急提示】\n"
        "- 心血管高危，需 24h 内心脏彩超。\n\n"
        "### 【建议诊断方向】\n"
        f"- 冠心病、心功能不全待排。{cite_marks}\n"
        "- 高血压 2 级（很高危）。\n\n"
        "### 【建议检查与补充资料】\n"
        "- 心脏超声、BNP、动态心电图。\n\n"
        "### 【初步治疗与处置建议】\n"
        f"- 优化降压方案，目标 <130/80 mmHg。{cite_marks}\n"
        "- 严密观察出入量。\n\n"
        "### 【转诊/分级救治建议】\n"
        "- 心内科门诊 1 周内随访。\n\n"
        "### 【待确认项】\n"
        "- 用药具体品种与剂量待补充。\n\n"
        "### 【不确定性声明】\n"
        "- 本方案基于当前资料，最终决策请结合临床。\n"
    )


@pytest.mark.asyncio
async def test_scribe_reverse_maps_numeric_to_dicom_finding_id(monkeypatch):
    """LLM 输出 citations=[2] 时，Scribe 应反查为 img_ 真 id 存入 report。

    编号规则（scribe_agent._build_numbered_citations）：
      [1] MedRAS evidence → mr_guideline_001
      [2] DICOM finding    → img_abc123def456
    """

    finding_id = "img_abc123def456"
    series = _make_series_with_finding(finding_id=finding_id)
    bundle = RawDataBundle(patient_id="PX", dicom_series=[series])

    state: PatientState = initial_state(patient_id="PX", raw_data=bundle)
    state["features"] = [
        ClinicalFeature(
            specialty="respiratory", source="imaging", name="心胸比偏高",
            value="0.51", unit=None, reference_range="<0.5",
            abnormality="high", evidence_anchor=f"dicom:{finding_id}",
        )
    ]
    state["evidence"] = [
        EvidenceItem(
            evidence_id="mr_guideline_001",
            source_title="心胸比参考指南",
            snippet="心胸比 > 0.5 提示心脏扩大", grade="A1",
            retrieval_blocked=False,
        )
    ]

    fake_payload = {
        "report_md": _make_report_md(cite_marks="[1][2]"),
        "citations": [1, 2],  # 反查后应变成 mr_guideline_001 + img_abc123def456
        "warnings": [],
    }

    async def _fake_get_client():
        return _FakeLLMClient(fake_payload)

    monkeypatch.setattr(
        "backend.agents.scribe_agent.get_llm_client", _fake_get_client,
    )

    partial = await scribe_node(state)
    assert "report_draft" in partial
    draft: SOAPReport = partial["report_draft"]
    # 反查后应包含两个真 id
    assert set(draft.citations) == {"mr_guideline_001", finding_id}
    # 9 段齐全
    assert len(draft.sections_md) == 9
    for title in ("病例综合摘要", "建议诊断方向", "初步治疗与处置建议"):
        assert title in draft.sections_md
    # 无内环审计失败
    errors = partial.get("errors", []) or []
    audit_errs = [e for e in errors if e.kind == "LocalAuditFailed"]
    assert not audit_errs, f"unexpected audit failures: {audit_errs}"


@pytest.mark.asyncio
async def test_scribe_reverse_maps_numeric_to_ecg_finding_id(monkeypatch):
    """LLM 输出 citations=[2] 时（编号 2 = ECG finding），应反查为 ecg_ 真 id。"""

    finding_id = "ecg_1234567890ab"
    rec = _make_ecg_with_finding(finding_id=finding_id)
    bundle = RawDataBundle(patient_id="PY", ecg_records=[rec])

    state: PatientState = initial_state(patient_id="PY", raw_data=bundle)
    state["features"] = [
        ClinicalFeature(
            specialty="cardiology", source="ecg", name="窦性心律不齐",
            abnormality="abnormal",
            evidence_anchor=f"ecg:{finding_id}",
        )
    ]
    state["evidence"] = [
        EvidenceItem(
            evidence_id="mr_ecg_guide",
            source_title="心电学基本判读", snippet="窦性心律不齐常与呼吸有关",
            grade="A2", retrieval_blocked=False,
        )
    ]

    fake_payload = {
        "report_md": _make_report_md(cite_marks="[1][2]"),
        "citations": [1, 2],
        "warnings": [],
    }

    async def _fake_get_client():
        return _FakeLLMClient(fake_payload)

    monkeypatch.setattr(
        "backend.agents.scribe_agent.get_llm_client", _fake_get_client,
    )

    partial = await scribe_node(state)
    draft = partial["report_draft"]
    assert set(draft.citations) == {"mr_ecg_guide", finding_id}


@pytest.mark.asyncio
async def test_scribe_ignores_out_of_range_numeric_citation(monkeypatch):
    """LLM 输出 citations=[99] 时应被判 invalid 并触发内环 audit 失败。"""

    bundle = RawDataBundle(
        patient_id="PZ",
        dicom_series=[_make_series_with_finding()],
    )
    state: PatientState = initial_state(patient_id="PZ", raw_data=bundle)
    state["features"] = [
        ClinicalFeature(
            specialty="respiratory", source="imaging", name="心胸比",
            abnormality="high",
        )
    ]
    state["evidence"] = [
        EvidenceItem(
            evidence_id="mr_guide_only_one",
            source_title="t", snippet="s", grade="A1",
        )
    ]
    # 合法范围: [1] evidence + [2] finding；99 越界
    fake_payload = {
        "report_md": _make_report_md(cite_marks="[99]"),
        "citations": [99],
        "warnings": [],
    }

    async def _fake_get_client():
        return _FakeLLMClient(fake_payload)

    monkeypatch.setattr(
        "backend.agents.scribe_agent.get_llm_client", _fake_get_client,
    )

    partial = await scribe_node(state)
    draft = partial["report_draft"]
    # 越界数字不会进 draft.citations（因为反查不到真 id）
    assert draft.citations == []
    # 内环 audit 应记录一条 LocalAuditFailed（citations 越界）
    errors = partial.get("errors", []) or []
    audit_errs = [e for e in errors if e.kind == "LocalAuditFailed"]
    assert audit_errs, "expected LocalAuditFailed for out-of-range citation"
