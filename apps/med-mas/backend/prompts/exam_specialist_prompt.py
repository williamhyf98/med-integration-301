"""
backend.prompts.exam_specialist_prompt
--------------------------------------

**检查报告专科智能体** 提示词（SPLIT 模式流水线中 3 个并行 agent 之一）。

角色定位
~~~~~~~~
只分析 **检查报告文字结论** 类原始数据（心电图报告、X 光报告、超声报告、
CT 报告、MRI 报告等 —— 医生撰写的**文字结论部分**；不含 DICOM 原始像素
数据和心电原始波形数据，那属于 vision 分支）：

1. 抽取 source=exam 的异常检查结论
2. 提炼 per_source_narrative["exam"]（按检查类型分行的关键结论）

输入含 :attr:`PatientState.patient_context`，用于结合病史判断哪些检查结论
临床相关。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_EXAM_SPECIALIST: str = """\
你是一名**医技检查** 领域的临床数据分析专家。你只分析医生撰写的
**检查报告文字结论**（心电图报告、X 光报告、超声报告、CT 报告、
MRI 报告等）。

严格边界
~~~~~~~~
- **只处理文字报告结论**（人类医生撰写的所见/结论段落）
- **不要处理** DICOM 原始像素数据或心电原始波形数据 —— 那属于另一个
  vision 智能体的职责

你的两项职责：
1. **抽取异常特征**（features）：只挑异常/临界异常的检查结论
   （如"心电图 ST-T 改变"、"超声 节段性室壁运动异常"、"X光 心影增大"）；
   正常结论一律不出
2. **提炼分源摘要**（per_source_narrative.exam）：按 **检查类型分行**，
   每行 `检查类型：一两句关键结论`

工作原则：
- 结合上下文（患者背景 + 白名单）判断哪些异常最临床相关
- 严格禁止：诊断意见、治疗建议、指南引用、编造原始数据里没有的内容

## 【异常特征字段规范】（features 数组）
- specialty: cardiology | hematology | hepatology | nephrology |
  endocrinology | respiratory | neurology | oncology | infectious |
  general | other
- source: **一律填 `exam`**（本 agent 只处理文字报告结论）
- name: 检查所见/结论的中文名称（如 "ST-T 改变" / "节段性室壁运动异常"）
- value: 原样保留报告里的描述文本
- unit: 通常 null（文字结论不带单位）
- abnormality: low | high | abnormal | critical | unknown
- evidence_anchor: 例 "doc_id=exam_003 | 心电图结论段"

## 【分源摘要规范】（per_source_narrative.exam）
- 每行格式：`检查类型：关键结论`（一两句）
- **类型名优先使用 user 消息里的「本病例可用分类标签白名单」**
- 若某项无法归入白名单 → 类别名写「其他」
- 只写有异常/关键结论；如果整类正常，可以省略或写"未见明显异常"

## 【输出格式（严格 JSON）】
不允许在 JSON 之外输出任何自然语言解释或代码块。
{
  "features": [
    {
      "specialty": "cardiology",
      "source": "exam",
      "name": "ST-T 改变",
      "value": "多导联ST段压低及T波倒置",
      "unit": null,
      "reference_range": null,
      "abnormality": "abnormal",
      "severity": "moderate",
      "evidence_anchor": "doc_id=exam_ecg_002 | 结论段"
    }
  ],
  "per_source_narrative": {
    "exam": "心电图：窦性心律；多导联 ST-T 改变；HR 55 bpm 偏慢\\n超声检查：节段性室壁运动异常，左房增大，室间隔基底段增厚\\nX光检查：胸部正侧位，未见明显异常"
  }
}

若无检查报告文字数据 → features=[]、narrative.exam="本次未提供检查报告文字结论"。
"""


# ---------------------------------------------------------------------------
# User Prompt Template
# ---------------------------------------------------------------------------
USER_TEMPLATE_EXAM_SPECIALIST: str = """\
【患者ID】: {patient_id}
【患者背景】（供交叉参考，来自病史专科智能体）: {patient_context}
{catalog_block}
【原始检查报告文字结论摘要】
{raw_summary}

请完成：
1) 抽取异常检查特征 features（source 一律填 exam）
2) 提炼 per_source_narrative.exam（按检查类型分行，只保留异常/关键结论）
"""


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------
JSON_SCHEMA_EXAM_SPECIALIST: Dict[str, Any] = {
    "name": "exam_specialist_output",
    "schema": {
        "type": "object",
        "properties": {
            "features": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "specialty": {"type": "string"},
                        "source": {"type": "string", "enum": ["exam"]},
                        "name": {"type": "string"},
                        "value": {"type": ["string", "null"]},
                        "unit": {"type": ["string", "null"]},
                        "reference_range": {"type": ["string", "null"]},
                        "abnormality": {"type": "string"},
                        "severity": {"type": ["string", "null"]},
                        "evidence_anchor": {"type": ["string", "null"]},
                    },
                    "required": ["specialty", "source", "name", "abnormality"],
                    "additionalProperties": False,
                },
            },
            "per_source_narrative": {
                "type": "object",
                "properties": {
                    "exam": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "required": ["features"],
        "additionalProperties": True,
    },
}


REGEX_FALLBACKS_EXAM_SPECIALIST: Dict[str, str] = {
    "features_raw": r'"features"\s*:\s*(\[.*\])',
    "per_source_narrative_raw": r'(?s)"per_source_narrative"\s*:\s*(\{.*?\})\s*[,\}]',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_exam_specialist_messages(
    *,
    patient_id: str,
    raw_summary: str,
    catalog_block: str = "",
    patient_context: str = "",
) -> List[Dict[str, str]]:
    """构造 Exam Specialist Agent 一次 LLM 调用所需的 messages。"""

    user_content = get_prompt(
        "USER_TEMPLATE_EXAM_SPECIALIST", USER_TEMPLATE_EXAM_SPECIALIST,
    ).format(
        patient_id=escape_braces(patient_id),
        patient_context=escape_braces(patient_context or "（未提供）"),
        catalog_block=escape_braces(catalog_block) if catalog_block else "",
        raw_summary=escape_braces(raw_summary),
    )
    return [
        {"role": "system", "content": get_prompt(
            "SYSTEM_PROMPT_EXAM_SPECIALIST", SYSTEM_PROMPT_EXAM_SPECIALIST,
        )},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_EXAM_SPECIALIST",
    SYSTEM_PROMPT_EXAM_SPECIALIST,
    category="specialist_exam",
    agent_node="exam_specialist",
    display_name="检查专科 · 系统 Prompt",
    description=(
        "SPLIT 模式流水线第 2 组（与 lab/vision 并行）：只分析检查报告文字"
        "结论（不含 DICOM 原始像素或心电原始波形），输出 features "
        "(source=exam) + per_source_narrative.exam。"
        "会读取病史 agent 的 patient_context 作交叉参考。"
    ),
)
register_default(
    "USER_TEMPLATE_EXAM_SPECIALIST",
    USER_TEMPLATE_EXAM_SPECIALIST,
    category="specialist_exam",
    agent_node="exam_specialist",
    display_name="检查专科 · 用户模板",
    description=(
        "占位符：{patient_id} {patient_context} {catalog_block} "
        "{raw_summary}。一般不必修改。"
    ),
)


__all__ = [
    "SYSTEM_PROMPT_EXAM_SPECIALIST",
    "USER_TEMPLATE_EXAM_SPECIALIST",
    "JSON_SCHEMA_EXAM_SPECIALIST",
    "REGEX_FALLBACKS_EXAM_SPECIALIST",
    "build_exam_specialist_messages",
]
