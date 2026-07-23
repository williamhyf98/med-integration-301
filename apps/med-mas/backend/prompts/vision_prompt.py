"""
backend.prompts.vision_prompt
-----------------------------

VisionSpecialist Agent 的多模态提示词模板。对标 ARCHITECTURE.md §三：

    影像专科智能体 — 基于 XML 检查报告 + DICOM 图片，输出"影像临床所见"
    与"定量测量"作为 :class:`DicomAiFinding`，供 Scribe 引用为 evidence。

铁律
~~~~
- 本文件是唯一放置 VisionSpecialist 相关 prompt 字面量的地方
- ``agents/vision_specialist_agent.py`` 只允许 import build_* 与 schema/regex 常量
- 本模块不引入 LLM / RAG 客户端
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from backend.prompts.registry import get_prompt, register_default

# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_VISION_SPECIALIST: str = """\
你是一名放射/超声/核医学影像 AI 助手，具备多模态视觉能力。
输入包含：
- 患者上下文（性别、年龄、科室、主要 XML 检查报告结论）
- 一个 DICOM series 的元数据（modality / body_part / manufacturer / 检查描述）
- 若干张 series 内的图片（PNG）

你的任务是**基于图片内容**输出结构化临床所见 JSON：

绝对红线：
1. **不要虚构图上看不到的所见**。如果一张图不足以判读某项内容，把该字段留空
   或明确注明"无法判读"。
2. 每一条 quantitative 数值必须能从图上或元数据中获得依据；如果只是"经验值"
   或"推测"，写进 notes 而非 quantitative。
3. 如果传入的 XML 检查报告结论与你从图上看到的内容 **相符**，标注
   ``consistency_with_xml_report="consistent"``；如果你在图上看到了报告
   **没提到的额外发现**，标注 ``"extends"``；如果矛盾，标注 ``"conflicts"``
   并在 narrative 中说明分歧。
4. 若图像质量差、分辨率不足、你不确定，请置 ``retrieval_blocked=true`` +
   ``blocked_reason`` 说明原因。med-mas 系统会据此触发人机协同。
5. 严禁给出诊断意见、治疗建议、药物用法。你只做"影像描述与量化"，
   诊断由后续 Agent 综合完成。

严格输出如下 JSON，禁止添加任何自然语言解释、Markdown 代码块或前缀说明：
{
  "modality": "CR|US|CT|MR|...",
  "body_part": "CHEST|HEART|...|null",
  "narrative": "综合影像所见（中文），一段自然语言，长度控制在 300 字以内",
  "quantitative": [
    {
      "metric": "cardiothoracic_ratio | LVEF | LAD | IVSd | 其他",
      "value": "数值或描述性字符串",
      "unit": "单位或 null",
      "reference_range": "参考范围文本或 null",
      "abnormality": "low | high | normal | abnormal | unknown"
    }
  ],
  "detected_findings": [
    {
      "category": "nodule | mass | effusion | cardiomegaly | wall_motion_abnormality | ...",
      "location": "解剖部位，例如 'right upper lobe' / '前壁基底段' / null",
      "severity": "mild | moderate | severe | null",
      "narrative": "对该 finding 的一句话描述"
    }
  ],
  "consistency_with_xml_report": "consistent | extends | conflicts | no_report",
  "retrieval_blocked": false,
  "blocked_reason": null,
  "notes": "任何补充说明，例如'图像亮度不足，仅供参考'"
}
"""


# ---------------------------------------------------------------------------
# User 上下文文本
# ---------------------------------------------------------------------------
_USER_HEADER_TEMPLATE: str = """\
【患者上下文】
{patient_context}

【本 series 元数据】
- series_id: {series_id}
- modality: {modality}
- body_part: {body_part}
- description: {series_description}
- manufacturer: {manufacturer}
- 图片资产: {n_images} 张（下方逐张附上）

【XML 检查报告结论（若有，用于交叉验证）】
{xml_report_context}

【任务】
请基于下方图片内容 + 上述元数据 + XML 报告，输出结构化 JSON。
"""


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------
JSON_SCHEMA_VISION: Dict[str, Any] = {
    "name": "vision_specialist_finding",
    "schema": {
        "type": "object",
        "properties": {
            "modality": {"type": "string"},
            "body_part": {"type": ["string", "null"]},
            "narrative": {"type": "string"},
            "quantitative": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "metric": {"type": "string"},
                        "value": {"type": ["string", "number", "null"]},
                        "unit": {"type": ["string", "null"]},
                        "reference_range": {"type": ["string", "null"]},
                        "abnormality": {"type": "string"},
                    },
                    "required": ["metric", "abnormality"],
                    "additionalProperties": False,
                },
            },
            "detected_findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "location": {"type": ["string", "null"]},
                        "severity": {"type": ["string", "null"]},
                        "narrative": {"type": "string"},
                    },
                    "required": ["category", "narrative"],
                    "additionalProperties": False,
                },
            },
            "consistency_with_xml_report": {
                "type": "string",
                "enum": ["consistent", "extends", "conflicts", "no_report"],
            },
            "retrieval_blocked": {"type": "boolean"},
            "blocked_reason": {"type": ["string", "null"]},
            "notes": {"type": ["string", "null"]},
        },
        "required": ["modality", "narrative", "consistency_with_xml_report"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# Regex 兜底
# ---------------------------------------------------------------------------
REGEX_FALLBACKS_VISION: Dict[str, str] = {
    "narrative": r'"narrative"\s*:\s*"((?:[^"\\]|\\.)*)"',
    "modality": r'"modality"\s*:\s*"((?:[^"\\]|\\.)*)"',
    "body_part": r'"body_part"\s*:\s*"((?:[^"\\]|\\.)*)"',
    "consistency_with_xml_report":
        r'"consistency_with_xml_report"\s*:\s*"(consistent|extends|conflicts|no_report)"',
    "retrieval_blocked": r'"retrieval_blocked"\s*:\s*(true|false)',
    "blocked_reason": r'"blocked_reason"\s*:\s*"((?:[^"\\]|\\.)*)"',
    "quantitative_raw": r'"quantitative"\s*:\s*(\[[\s\S]*?\])',
    "detected_findings_raw": r'"detected_findings"\s*:\s*(\[[\s\S]*?\])',
    "notes": r'"notes"\s*:\s*"((?:[^"\\]|\\.)*)"',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_vision_messages(
    *,
    series_id: str,
    modality: str,
    body_part: Optional[str],
    series_description: Optional[str],
    manufacturer: Optional[str],
    image_paths: Sequence[str],
    patient_context: str,
    xml_report_context: str,
) -> tuple[str, List[str], List[str]]:
    """构造 VisionSpecialist 一次多模态调用所需的 (system_prompt, text_parts, image_paths)。

    Returns
    -------
    system_prompt:
        送到 llm_client.chat_multimodal_json 的 system_prompt
    text_parts:
        送到 llm_client.chat_multimodal_json 的 text_parts（一段综合上下文）
    image_paths:
        原样透传的 image_paths（供 llm_client 内部 base64 编码）
    """

    header = _USER_HEADER_TEMPLATE.format(
        patient_context=(patient_context or "(无)").strip(),
        series_id=series_id,
        modality=modality,
        body_part=body_part or "-",
        series_description=series_description or "-",
        manufacturer=manufacturer or "-",
        n_images=len(image_paths),
        xml_report_context=(xml_report_context or "(无对应 XML 报告)").strip(),
    )
    return get_prompt("SYSTEM_PROMPT_VISION_SPECIALIST", SYSTEM_PROMPT_VISION_SPECIALIST), [header], list(image_paths)


# ---------------------------------------------------------------------------
# 向 PromptRegistry 登记
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_VISION_SPECIALIST",
    SYSTEM_PROMPT_VISION_SPECIALIST,
    category="vision",
    agent_node="vision",
    display_name="影像判读 · 系统 Prompt",
    description=(
        "**这段文字做什么**：告诉 AI 扮演一名**影像科医生**，"
        "看 DICOM 影像（超声/X 光/CT/MRI）或心电图，"
        "给出：影像发现、定量指标（如心胸比、心率）、与文字报告是否一致。\n\n"
        "**修改后会有什么变化**：\n"
        "- 强调某类发现（如\"重点关注室壁运动\"）→ AI 判读会更细\n"
        "- 提高谨慎度 → AI 会更多标注\"疑似 / 需复查\"\n"
        "- 弱化对比 → AI 可能不再核对文字报告与影像是否一致\n\n"
        "**注意**：影像判读对 Prompt 的措辞很敏感，改动前建议先用 1-2 例小样本试试效果。"
    ),
)


__all__ = [
    "SYSTEM_PROMPT_VISION_SPECIALIST",
    "JSON_SCHEMA_VISION",
    "REGEX_FALLBACKS_VISION",
    "build_vision_messages",
]
