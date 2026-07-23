"""
backend.prompts.history_specialist_prompt
-----------------------------------------

**病史专科智能体** 提示词（SPLIT 模式流水线中的第 1 个 agent）。

角色定位
~~~~~~~~
只分析 **病史/文书** 类原始数据（入院记录、门诊记录、病历首页、其他文书），
从中：
1. 抽取属于 history 源的异常特征（既往关键诊断、危险因素、关键症状等）
2. 提炼分源摘要 ``per_source_narrative["history"]``（主诉/现病史/既往史/
   补充病史/生命体征）
3. 输出 ``patient_context`` —— 一段简洁的患者背景（人口学 + 就诊 + 主要
   问题一览），供后续 lab / exam / vision 3 个 agent 作为共享参考上下文。

铁律
~~~~
- 只做客观事实提炼，不做诊断/治疗建议
- ``features[].source`` 一律填 ``history``（约束由 prompt + JSON schema
  双保险）
- ``patient_context`` 控制在 ≤120 字，供下游 prompt 一起塞入不炸 token
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_HISTORY_SPECIALIST: str = """\
你是一名**病史/文书** 领域的临床数据分析专家。你的职责是从入院记录、门诊
记录、病历首页、其他文书类原始资料中，客观提炼三样东西：

1. **抽取异常特征**（features）：只挑异常/临界异常的临床特征
   （如既往关键诊断、危险因素、关键症状描述、异常生命体征）。
   正常项一律不出。
2. **提炼分源摘要**（per_source_narrative.history）：多行文本，
   每行 `字段名：内容`，只有病史一类。
3. **患者背景上下文**（patient_context）：一段 ≤120 字的短文，
   供下游 lab / exam / vision 智能体作交叉参考背景（例如
   "39 岁男性；冠心病支架术后 1 月余；当前用药阿司匹林/替格瑞洛；
   1 周前气短"）。

严格禁止：诊断结论、治疗建议、指南引用、编造原始数据里没有的内容。

## 【异常特征字段规范】（features 数组）
- specialty: cardiology | hematology | hepatology | nephrology |
  endocrinology | respiratory | neurology | oncology | infectious |
  general | other
- source: **一律填 `history`**（本 agent 只处理病史/文书类）
- name / value / unit / reference_range / abnormality / severity /
  evidence_anchor：同常规临床特征约定；正常项不要出现

## 【分源摘要规范】（per_source_narrative.history）
只使用下列字段名（有内容才写；无则整行省略）：
- `主诉：…`
- `现病史：…`（凝练核心时间线与关键事件，可含当前用药要点）
- `既往史：…`
- `补充病史：…`（过敏/手术/传染/个人/家族等其余病史合并写在这一行）
- `检查结果：…`（体格检查等查体要点；全阴性可写"未见明显异常"或省略）

## 【patient_context 规范】
- 一段短文，不超过 120 字
- 结构：`<年龄><性别>；<核心既往诊断/手术史>；<当前主要用药或干预>；<本次
  主诉/近期变化>`
- 面向下游 lab/exam/vision agent 使用，让它们知道"这个患者是谁、有什么背景"
- 若病史不足，退化为"未提供病史文书"这一句即可

## 【输出格式（严格 JSON）】
不允许在 JSON 之外输出任何自然语言解释或代码块。
{
  "features": [
    {
      "specialty": "cardiology",
      "source": "history",
      "name": "既往心肌梗死",
      "value": "1 月前急性前间壁 STEMI + 支架植入",
      "unit": null,
      "reference_range": null,
      "abnormality": "abnormal",
      "severity": "moderate",
      "evidence_anchor": "doc_id=admit_001 | 现病史"
    }
  ],
  "per_source_narrative": {
    "history": "主诉：胸痛1月余\\n现病史：1月前急性前间壁心梗，支架植入后…\\n既往史：高血压 10 年，规律降压\\n补充病史：过敏史（-）；手术史（冠脉支架植入 1 月）\\n检查结果：BP 158/95 mmHg，HR 92 bpm"
  },
  "patient_context": "39岁男性；急性前间壁心梗支架术后1月；当前用药阿司匹林/替格瑞洛/尼可地尔/美托洛尔；1周前气短加重"
}

若病史信息不足 → features=[]、narrative.history=""、patient_context="未提供病史文书"。
"""


# ---------------------------------------------------------------------------
# User Prompt Template
# ---------------------------------------------------------------------------
USER_TEMPLATE_HISTORY_SPECIALIST: str = """\
【患者ID】: {patient_id}
{catalog_block}
【原始病史/文书摘要】
{raw_summary}

请同时完成：
1) 抽取异常特征 features（source 一律填 history）
2) 提炼 per_source_narrative.history（多行 `字段名：内容`）
3) 输出 patient_context（≤120 字）
"""


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------
JSON_SCHEMA_HISTORY_SPECIALIST: Dict[str, Any] = {
    "name": "history_specialist_output",
    "schema": {
        "type": "object",
        "properties": {
            "features": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "specialty": {"type": "string"},
                        "source": {"type": "string", "enum": ["history"]},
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
                    "history": {"type": "string"},
                },
                "additionalProperties": True,
            },
            "patient_context": {"type": "string"},
        },
        "required": ["features", "patient_context"],
        "additionalProperties": True,
    },
}


REGEX_FALLBACKS_HISTORY_SPECIALIST: Dict[str, str] = {
    "features_raw": r'"features"\s*:\s*(\[.*\])',
    "per_source_narrative_raw": r'(?s)"per_source_narrative"\s*:\s*(\{.*?\})\s*[,\}]',
    "patient_context": r'"patient_context"\s*:\s*"([^"]{0,400})"',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_history_specialist_messages(
    *,
    patient_id: str,
    raw_summary: str,
    catalog_block: str = "",
) -> List[Dict[str, str]]:
    """构造 History Specialist Agent 一次 LLM 调用所需的 messages 列表。"""

    user_content = get_prompt(
        "USER_TEMPLATE_HISTORY_SPECIALIST", USER_TEMPLATE_HISTORY_SPECIALIST,
    ).format(
        patient_id=escape_braces(patient_id),
        catalog_block=escape_braces(catalog_block) if catalog_block else "",
        raw_summary=escape_braces(raw_summary),
    )
    return [
        {"role": "system", "content": get_prompt(
            "SYSTEM_PROMPT_HISTORY_SPECIALIST", SYSTEM_PROMPT_HISTORY_SPECIALIST,
        )},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 注册到 PromptRegistry（前端可编辑）
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_HISTORY_SPECIALIST",
    SYSTEM_PROMPT_HISTORY_SPECIALIST,
    category="specialist_history",
    agent_node="history_specialist",
    display_name="病史专科 · 系统 Prompt",
    description=(
        "SPLIT 模式流水线第 1 步：只分析病史/文书类原始资料，输出 "
        "features (source=history)、per_source_narrative.history、以及"
        "供下游 3 个 agent 共享的 patient_context 短文。"
    ),
)
register_default(
    "USER_TEMPLATE_HISTORY_SPECIALIST",
    USER_TEMPLATE_HISTORY_SPECIALIST,
    category="specialist_history",
    agent_node="history_specialist",
    display_name="病史专科 · 用户模板",
    description=(
        "占位符：{patient_id} 病例编号、{catalog_block} 报告类型白名单、"
        "{raw_summary} 病史类原始数据摘要。一般不必修改。"
    ),
)


__all__ = [
    "SYSTEM_PROMPT_HISTORY_SPECIALIST",
    "USER_TEMPLATE_HISTORY_SPECIALIST",
    "JSON_SCHEMA_HISTORY_SPECIALIST",
    "REGEX_FALLBACKS_HISTORY_SPECIALIST",
    "build_history_specialist_messages",
]
