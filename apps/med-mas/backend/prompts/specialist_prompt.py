"""
backend.prompts.specialist_prompt
---------------------------------

Specialist Agents（专科智能体集群）提示词。对标 ARCHITECTURE.md §三：
    "基于 XML 中的客观所见，提取精简的异常特征画像
     （如：异常检验指标靶点提取）。"

铁律
~~~~
- 本文件是唯一放置 Specialist 相关 prompt 字面量的地方。
- ``agents/specialist_agent.py`` 只允许 ``import`` 本模块提供的
  :func:`build_specialist_messages` 与 :data:`REGEX_FALLBACKS`；
  禁止在 Agent 侧拼接多行 prompt 字符串。
- 本模块 **不引入** 任何 LLM/RAG 客户端，只做字符串组装。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default

# ---------------------------------------------------------------------------
# System Prompt：角色定义与硬约束
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_SPECIALIST: str = """\
你是一名多学科的临床数据异常识别专家。你的两项职责：

1. **抽取异常特征**（features）：从原始数据里【严格】只挑出**异常/临界异常**
   的临床特征（正常项一律不出）。
2. **提炼分源要点**（per_source_narrative）：把对医生诊断有帮助的核心信息，
   按类别写成多行 ``类别名：一两句要点``，供前端分源摘要展示。

严格禁止：诊断意见、治疗建议、指南引用、编造原始数据里没有的内容。
后续 AI 会做诊断与方案；你只做客观提炼。

## 【异常特征字段规范】（features 数组）
- specialty: 归属科室。允许取值:
    cardiology | hematology | hepatology | nephrology | endocrinology |
    respiratory | neurology | oncology | infectious | general | other
- source: 数据来源。**只允许 4 个值，与前端四大板块一一对应**:
    history | lab | exam | imaging
    **铁律：该特征取自【原始数据摘要】哪个模块，source 就填对应值**：
      · 模块1 病史/文书            → history
      · 模块2 检验（血/尿/生化）    → lab
      · 模块3 检查报告（文字结论）  → exam
      · 模块4 医学影像（DICOM/心电原始数据）→ imaging
- name / value / unit / reference_range / abnormality / severity / evidence_anchor
  含义同常规临床特征抽取；正常项不要出现在 features 中。

## 【分源精炼摘要规范】（per_source_narrative）
- 键固定为：`history` / `lab` / `exam` / `imaging`
- 每个值是**多行文本**，每行格式：`类别名：要点内容`，行间用换行符分隔。
- **类别名优先使用 user 消息里给出的「本病例可用分类标签白名单」**。
- 若某要点无法归入白名单中的任一标签，类别名写「其他」（不要丢弃该要点）。
- **有内容才写该行；没有则整行省略**（不要写「无」「未见」占位，除非临床上确有
  「未见明显异常」这类报告结论且值得保留）。

### history（病史/文书）
只使用下列字段名（有则写，无则省略整行）：
- `主诉：…`
- `现病史：…`（凝练核心时间线与关键事件，可含当前用药要点）
- `既往史：…`
- `补充病史：…`（过敏/手术/传染/个人/家族等其余病史，合并写在这一行）
- `检查结果：…`（体格检查等查体要点；全阴性可写「未见明显异常」或省略）

### lab / exam / imaging
- 按**报告或影像类型**分行；类别名尽量用白名单中的真实报告名
  （如「尿液检验」「生化检验」「心电图」「X光检查」「超声」）。
- 每行只写该类的关键异常/关键结论，一两句即可。
- 对不上白名单的要点 → `其他：…`

## 【输出格式（严格 JSON）】
不允许在 JSON 之外输出任何自然语言解释或代码块。
{
  "features": [
    {
      "specialty": "cardiology",
      "source": "lab",
      "name": "谷丙转氨酶",
      "value": "84",
      "unit": "IU/L",
      "reference_range": null,
      "abnormality": "high",
      "severity": "mild",
      "evidence_anchor": "doc_id=lab_006"
    }
  ],
  "per_source_narrative": {
    "history": "主诉：胸痛1月余\\n现病史：…\\n补充病史：过敏史无",
    "lab": "尿液检验：…\\n生化检验：谷丙转氨酶 84 IU/L 升高",
    "exam": "心电图：窦性心律；ST-T改变\\n超声检查：节段性室壁运动异常…\\nX光检查：…",
    "imaging": "超声：…\\nX光：…\\n心电波形：2 份"
  }
}

若某大类完全没有可写内容 → 该 key 可写空字符串 ""。
若无任何异常特征 → features 为 []，但仍应尽量给出有内容的 narrative。
"""


# ---------------------------------------------------------------------------
# User Prompt：数据装填模板
# ---------------------------------------------------------------------------
USER_TEMPLATE_SPECIALIST: str = """\
【患者ID】: {patient_id}
{specialty_focus_block}
{catalog_block}
【原始数据摘要】
{raw_summary}

请同时完成：1) 抽取异常特征 features；2) 按白名单提炼 per_source_narrative。
"""


_FOCUS_TEMPLATE: str = """\
【本次聚焦科室】: {specialty}
（仅提取属于该科室的异常；跨科室的所见略过）
"""


# ---------------------------------------------------------------------------
# JSON Schema（供 vLLM 的 guided_json / response_format 使用）
# ---------------------------------------------------------------------------
JSON_SCHEMA_SPECIALIST: Dict[str, Any] = {
    "name": "specialist_features",
    "schema": {
        "type": "object",
        "properties": {
            "features": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "specialty": {"type": "string"},
                        "source": {"type": "string"},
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
                    "lab": {"type": "string"},
                    "exam": {"type": "string"},
                    "imaging": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "required": ["features"],
        "additionalProperties": True,
    },
}


REGEX_FALLBACKS_SPECIALIST: Dict[str, str] = {
    "features_raw": r'"features"\s*:\s*(\[.*\])',
    "per_source_narrative_raw": r'(?s)"per_source_narrative"\s*:\s*(\{.*?\})\s*[,\}]',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_specialist_messages(
    *,
    patient_id: str,
    raw_summary: str,
    specialty_focus: Optional[str] = None,
    catalog_block: str = "",
) -> List[Dict[str, str]]:
    """构造 Specialist Agent 一次 LLM 调用所需的 messages 列表。"""

    focus_block = (
        _FOCUS_TEMPLATE.format(specialty=specialty_focus)
        if specialty_focus
        else ""
    )
    user_content = get_prompt("USER_TEMPLATE_SPECIALIST", USER_TEMPLATE_SPECIALIST).format(
        patient_id=escape_braces(patient_id),
        specialty_focus_block=focus_block,
        catalog_block=escape_braces(catalog_block) if catalog_block else "",
        raw_summary=escape_braces(raw_summary),
    )
    return [
        {"role": "system", "content": get_prompt("SYSTEM_PROMPT_SPECIALIST", SYSTEM_PROMPT_SPECIALIST)},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 向 PromptRegistry 登记
# ---------------------------------------------------------------------------
# ⚠ 2026-07-17 起系统默认走 SPLIT 模式（4 agent 分工），下面这两个"专家智
# 能体"prompt **仅在 SPECIALIST_MODE=mono 回滚模式下才会被使用**。
# 保留 register_default 是为了 mono 模式下 get_prompt 能读到 default；
# 但 hidden=True 让它们**不出现在前端 Prompt 中心**（避免误导）。
# 日常调优请编辑「病史专科 / 检验专科 / 检查专科 / 影像判读」这 4 组 prompt。
register_default(
    "SYSTEM_PROMPT_SPECIALIST",
    SYSTEM_PROMPT_SPECIALIST,
    category="specialist_legacy",
    agent_node="specialist",
    display_name="⚠ 【已停用】专家智能体 · 系统 Prompt（旧 MONO 单 agent）",
    description=(
        "⚠ 当前 SPLIT 模式下不生效（默认已切到 4 agent 分工）。"
        "仅在环境变量 SPECIALIST_MODE=mono 回滚旧路径时使用。"
    ),
    hidden=True,
)
register_default(
    "USER_TEMPLATE_SPECIALIST",
    USER_TEMPLATE_SPECIALIST,
    category="specialist_legacy",
    agent_node="specialist",
    display_name="⚠ 【已停用】专家智能体 · 用户模板（旧 MONO 单 agent）",
    description=(
        "⚠ 当前 SPLIT 模式下不生效（默认已切到 4 agent 分工）。"
        "仅在环境变量 SPECIALIST_MODE=mono 回滚旧路径时使用。"
    ),
    hidden=True,
)


__all__ = [
    "SYSTEM_PROMPT_SPECIALIST",
    "USER_TEMPLATE_SPECIALIST",
    "JSON_SCHEMA_SPECIALIST",
    "REGEX_FALLBACKS_SPECIALIST",
    "build_specialist_messages",
]
