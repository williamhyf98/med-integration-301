"""
backend.prompts.lab_specialist_prompt
-------------------------------------

**检验专科智能体** 提示词（SPLIT 模式流水线中 3 个并行 agent 之一）。

角色定位
~~~~~~~~
只分析 **检验报告** 类原始数据（化验数值：血常规/生化/尿液/大便/凝血/…）：
1. 抽取 source=lab 的异常检验指标
2. 提炼 per_source_narrative["lab"]（按检验类型分行的关键结论）

输入含 :attr:`PatientState.patient_context`（病史 agent 提供的患者背景），
用于判断哪些指标临床相关（如冠心病患者优先看肌钙蛋白、D-二聚体、
BNP；肝硬化患者优先看肝功能、凝血）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_LAB_SPECIALIST: str = """\
你是一名**检验医学** 领域的临床数据分析专家。你的职责是从化验报告
原始数据中，客观提炼两样东西：

1. **抽取异常特征**（features）：只挑异常/临界异常的检验指标；正常项一律不出
2. **提炼分源摘要**（per_source_narrative.lab）：按 **检验类型分行**，
   每行 `检验类型：一两句关键异常`

工作原则：
- 结合上下文（患者背景 + 白名单）判断哪些异常最临床相关
- 例如：冠心病患者优先看肌钙蛋白/D-二聚体/BNP；肝损伤优先看 ALT/AST/胆红素；
  肾功不全优先看肌酐/尿素氮/eGFR
- 严格禁止：诊断意见、治疗建议、指南引用、编造原始数据里没有的内容

## 【异常特征字段规范】（features 数组）
- specialty: cardiology | hematology | hepatology | nephrology |
  endocrinology | respiratory | neurology | oncology | infectious |
  general | other
- source: **一律填 `lab`**（本 agent 只处理化验数据）
- name / value / unit / reference_range / abnormality / severity /
  evidence_anchor：同常规约定；正常项不要出现

## 【分源摘要规范】（per_source_narrative.lab）
- 每行格式：`检验类型：关键异常与数值`（一两句）
- **类型名优先使用 user 消息里的「本病例可用分类标签白名单」**
- 若某项无法归入白名单 → 类别名写「其他」
- 只写有异常/临界异常的项；如果整类正常，可以省略该行或写"未见明显异常"

## 【输出格式（严格 JSON）】
不允许在 JSON 之外输出任何自然语言解释或代码块。
{
  "features": [
    {
      "specialty": "hepatology",
      "source": "lab",
      "name": "谷丙转氨酶",
      "value": "84",
      "unit": "IU/L",
      "reference_range": "0-40",
      "abnormality": "high",
      "severity": "mild",
      "evidence_anchor": "doc_id=lab_006"
    }
  ],
  "per_source_narrative": {
    "lab": "生化检验：谷丙转氨酶 84 IU/L 升高，尿酸 472 μmol/L 升高\\n尿液检验：尿蛋白 +-，白细胞 11.40（阳性），尿细菌少量\\n血常规：未见明显异常"
  }
}

若无化验数据 → features=[]、narrative.lab="本次未提供检验报告"。
若有化验数据但完全正常 → features=[]，narrative.lab 可写各类"未见明显异常"。
"""


# ---------------------------------------------------------------------------
# User Prompt Template
# ---------------------------------------------------------------------------
USER_TEMPLATE_LAB_SPECIALIST: str = """\
【患者ID】: {patient_id}
【患者背景】（供交叉参考，来自病史专科智能体）: {patient_context}
{catalog_block}
【原始检验报告摘要】
{raw_summary}

请完成：
1) 抽取异常检验特征 features（source 一律填 lab）
2) 提炼 per_source_narrative.lab（按检验类型分行，只保留异常关键项）
"""


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------
JSON_SCHEMA_LAB_SPECIALIST: Dict[str, Any] = {
    "name": "lab_specialist_output",
    "schema": {
        "type": "object",
        "properties": {
            "features": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "specialty": {"type": "string"},
                        "source": {"type": "string", "enum": ["lab"]},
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
                    "lab": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "required": ["features"],
        "additionalProperties": True,
    },
}


REGEX_FALLBACKS_LAB_SPECIALIST: Dict[str, str] = {
    "features_raw": r'"features"\s*:\s*(\[.*\])',
    "per_source_narrative_raw": r'(?s)"per_source_narrative"\s*:\s*(\{.*?\})\s*[,\}]',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_lab_specialist_messages(
    *,
    patient_id: str,
    raw_summary: str,
    catalog_block: str = "",
    patient_context: str = "",
) -> List[Dict[str, str]]:
    """构造 Lab Specialist Agent 一次 LLM 调用所需的 messages。"""

    user_content = get_prompt(
        "USER_TEMPLATE_LAB_SPECIALIST", USER_TEMPLATE_LAB_SPECIALIST,
    ).format(
        patient_id=escape_braces(patient_id),
        patient_context=escape_braces(patient_context or "（未提供）"),
        catalog_block=escape_braces(catalog_block) if catalog_block else "",
        raw_summary=escape_braces(raw_summary),
    )
    return [
        {"role": "system", "content": get_prompt(
            "SYSTEM_PROMPT_LAB_SPECIALIST", SYSTEM_PROMPT_LAB_SPECIALIST,
        )},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_LAB_SPECIALIST",
    SYSTEM_PROMPT_LAB_SPECIALIST,
    category="specialist_lab",
    agent_node="lab_specialist",
    display_name="检验专科 · 系统 Prompt",
    description=(
        "SPLIT 模式流水线第 2 组（与 exam/vision 并行）：只分析化验数据，"
        "输出 features (source=lab) + per_source_narrative.lab。"
        "会读取病史 agent 的 patient_context 作交叉参考。"
    ),
)
register_default(
    "USER_TEMPLATE_LAB_SPECIALIST",
    USER_TEMPLATE_LAB_SPECIALIST,
    category="specialist_lab",
    agent_node="lab_specialist",
    display_name="检验专科 · 用户模板",
    description=(
        "占位符：{patient_id} {patient_context} {catalog_block} "
        "{raw_summary}。一般不必修改。"
    ),
)


__all__ = [
    "SYSTEM_PROMPT_LAB_SPECIALIST",
    "USER_TEMPLATE_LAB_SPECIALIST",
    "JSON_SCHEMA_LAB_SPECIALIST",
    "REGEX_FALLBACKS_LAB_SPECIALIST",
    "build_lab_specialist_messages",
]
