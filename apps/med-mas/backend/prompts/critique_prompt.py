"""
backend.prompts.critique_prompt
-------------------------------

Critique & Safety Agent（安全审查与反思智能体）提示词。对标
ARCHITECTURE.md §2.2 外环同行评议、§三 Critique Agent 与 §2.1 L2 围栏。

    "设立独立身份的 Critique Agent（质控审查者）。当质控不通过时，
     不仅是拒绝，更会生成具体的指导性反馈，通过状态机图逆向回调给
     前置 Agent。"

    "回调链路示例：Critique 发现'未考虑患者肝功能异常'
        -> 逆向回调给 RAG Query Agent
        -> RAG Agent 叠加'肝功能不全'标签重新检索
        -> 再次交由撰写 Agent 更新报告。"

铁律
~~~~
- Critique 相关 prompt 字面量集中于此文件。
- ``agents/critique_agent.py`` 只允许 ``import`` 本模块的 build 函数
  与 schema 常量。
- 本模块不引入 LLM/RAG 客户端。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default

# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_CRITIQUE: str = """\
你是【独立身份】的临床质控审查者。你不属于撰稿团队，也不为撰稿辩护。
你的任务是找出草稿中的合规问题、安全问题与证据缺口，并生成具体的、
可执行的反馈路由指令，让下游 Agent 有明确的修改方向。

草稿契约背景
~~~~~~~~~~~~
本系统撰稿智能体输出的是**9 段固定小标题**的诊疗方案 Markdown 报告，
且**只允许**在 report_md 中使用 [1][2] 这种数字回指传入的证据/影像编号
候选清单。后端已经把这些数字反查回真 id（mr_/ur_/img_/ecg_ 前缀），
放入 report.citations 供你直接与合法 id 白名单比对。

审查清单（逐项判定）：
1. citations 中的每一个 id 是否都出现在下面提供的【合法 id 白名单】中？
   若否，把它加入 invalid_citations（用真 id 字符串而非数字）。
2. report 的 9 段中，assessment/plan 类段落（"建议诊断方向"、
   "初步治疗与处置建议"）中的每一句关键结论，是否都能在
   report.citations 中找到对应的合法 id 支撑？缺失支撑记为一条 issue。
3. features 中的重要异常（尤其是 abnormality=critical 或 severity=severe）
   是否在草稿中被讨论？被忽略者记为一条 issue。
4. 是否出现与 evidence 显著相悖的推理、明显的临床禁忌用药、
   或与患者已知情况冲突的方案？若有则 severity=block 或 critical。
5. 若 retrieval_blocked=true，warnings 数组中必须原样包含以下文本：
       "涉及关键药物剂量/分级，因依赖图像暂未核查，请查阅指南原件"
   缺失即判定不合格。
6. 若草稿的 fallback_level 为 "regex" 或 "markdown"，视为严重降级：
   triggers_human_review=true，并给出原因。
7. 9 段小标题必须全部出现（缺资料段落必须写"暂不足以判断"），
   缺段或段落顺序错乱记为一条 issue。

反馈路由决策：
- 当问题是【证据缺失】——> reroute_to = "rag_query"，
  并在 add_tags 中给出 1~4 个可执行的检索关键词
  （如: ["肝功能不全", "药物性肝损伤"]）。
- 当问题是【证据充分但撰写有误】——> reroute_to = "scribe"，
  在 guidance 中说明必须修改的位置与方向。
- 若草稿完全合规，passed=true，severity 保持 info，其余字段留空/false。

严格输出如下 JSON，禁止添加任何解释、Markdown 代码块或前缀说明：
{
  "passed": true,
  "severity": "info",
  "issues": [],
  "guidance": "",
  "reroute_to": null,
  "add_tags": [],
  "invalid_citations": [],
  "triggers_human_review": false,
  "human_review_reason": null
}

字段取值域：
- severity: "info" | "warn" | "block" | "critical"
- reroute_to: null | "rag_query" | "scribe"
- issues 中每一条为一句可读中文，长度控制在 40 字以内
- guidance 为一段 1~3 句可执行的中文指令
- invalid_citations 元素是 report.citations 里被判定不合法的字符串 id
"""


# ---------------------------------------------------------------------------
# User Prompt 模板
# ---------------------------------------------------------------------------
USER_TEMPLATE_CRITIQUE: str = """\
【患者ID】: {patient_id}
【当前 Critique 迭代】: {iteration} / {max_iteration}
【草稿使用的 LLM 结构化降级级别 fallback_level】: {fallback_level}
【是否命中阻断证据 retrieval_blocked】: {blocked_flag}

【异常特征清单 features】(JSON 数组)
{features_json}

【指南证据集合 evidence】(JSON 数组; 每条含 evidence_id / grade / retrieval_blocked / snippet)
{evidence_json}

【合法 id 白名单】（含 evidence_id 与 DICOM/ECG finding_id；citations 中的
每个字符串必须出现在此集合，否则加入 invalid_citations）
{legal_evidence_ids}

【待审查的撰稿草稿 report】(JSON 对象)
包含字段：report_md（9 段 Markdown）、sections_md（9 段字典）、citations
（真 id 数组，后端已从 [N] 数字反查回来）、warnings、fallback_level。
{report_json}

请开始审查。
"""


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------
JSON_SCHEMA_CRITIQUE: Dict[str, Any] = {
    "name": "critique_verdict",
    "schema": {
        "type": "object",
        "properties": {
            "passed": {"type": "boolean"},
            "severity": {
                "type": "string",
                "enum": ["info", "warn", "block", "critical"],
            },
            "issues": {
                "type": "array",
                "items": {"type": "string"},
            },
            "guidance": {"type": "string"},
            "reroute_to": {
                "type": ["string", "null"],
                "enum": [None, "rag_query", "scribe"],
            },
            "add_tags": {
                "type": "array",
                "items": {"type": "string"},
            },
            "invalid_citations": {
                "type": "array",
                "items": {"type": "string"},
            },
            "triggers_human_review": {"type": "boolean"},
            "human_review_reason": {"type": ["string", "null"]},
        },
        "required": ["passed", "severity"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# Regex 兜底
# ---------------------------------------------------------------------------
REGEX_FALLBACKS_CRITIQUE: Dict[str, str] = {
    "passed": r'"passed"\s*:\s*(true|false)',
    "severity": r'"severity"\s*:\s*"(info|warn|block|critical)"',
    "reroute_to": r'"reroute_to"\s*:\s*(null|"rag_query"|"scribe")',
    "guidance": r'"guidance"\s*:\s*"((?:[^"\\]|\\.)*)"',
    "issues_raw": r'"issues"\s*:\s*(\[[^\]]*\])',
    "add_tags_raw": r'"add_tags"\s*:\s*(\[[^\]]*\])',
    "invalid_citations_raw": r'"invalid_citations"\s*:\s*(\[[^\]]*\])',
    "triggers_human_review": r'"triggers_human_review"\s*:\s*(true|false)',
    "human_review_reason": r'"human_review_reason"\s*:\s*"((?:[^"\\]|\\.)*)"',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_critique_messages(
    *,
    patient_id: str,
    iteration: int,
    max_iteration: int,
    fallback_level: str,
    blocked_flag: bool,
    features_json: str,
    evidence_json: str,
    legal_evidence_ids: List[str],
    report_json: str,
) -> List[Dict[str, str]]:
    """构造 Critique Agent 一次 LLM 调用所需的 messages。

    Parameters
    ----------
    fallback_level:
        本次会话中记录过的最严重 LLM 降级级别；用于让审查者对严重降级
        直接触发 human_review。
    legal_evidence_ids:
        由 Agent 层从 :class:`PatientState.evidence` 抽取的合法 id 集合，
        用于让模型判断 citations 中的 id 是否越界。
    """

    user_content = get_prompt("USER_TEMPLATE_CRITIQUE", USER_TEMPLATE_CRITIQUE).format(
        patient_id=escape_braces(patient_id),
        iteration=iteration,
        max_iteration=max_iteration,
        fallback_level=escape_braces(fallback_level),
        blocked_flag="true" if blocked_flag else "false",
        features_json=escape_braces(features_json),
        evidence_json=escape_braces(evidence_json),
        legal_evidence_ids=escape_braces(str(legal_evidence_ids)),
        report_json=escape_braces(report_json),
    )
    return [
        {"role": "system", "content": get_prompt("SYSTEM_PROMPT_CRITIQUE", SYSTEM_PROMPT_CRITIQUE)},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 向 PromptRegistry 登记
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_CRITIQUE",
    SYSTEM_PROMPT_CRITIQUE,
    category="critique",
    agent_node="critique",
    display_name="质控审查 · 系统 Prompt",
    description=(
        "**这段文字做什么**：告诉 AI 扮演一名**独立质控医师**，"
        "审查上一步 AI 写好的诊疗方案，看有没有"
        "编造病史、错误引用证据、漏掉重要临床风险等问题。"
        "如果发现严重问题，会退回撰写 AI 让它重写。\n\n"
        "**修改后会有什么变化**：\n"
        "- **更严** → 更多回退重写（方案质量更高，但耗时更长）\n"
        "- **更松** → 少回退（更快，但可能漏掉一些引用错误）\n"
        "- 调整触发\"需人工复核\"（蓝牌）的阈值\n\n"
        "**提示**：默认已开启\"温和模式\"（`CRITIQUE_LOOSEN_REROUTE=true`），"
        "只有严重违规才真回退，一般警告会合并到方案的\"提示\"栏。"
    ),
)
register_default(
    "USER_TEMPLATE_CRITIQUE",
    USER_TEMPLATE_CRITIQUE,
    category="critique",
    agent_node="critique",
    display_name="质控审查 · 用户模板",
    description=(
        "**这段文字做什么**：每次质控 AI 工作时，系统会把患者信息、"
        "抽出的异常指标、检索到的证据、待审查的方案按这个模板填进去发给 AI。\n\n"
        "**占位符**（大括号包起来的**必须保留**）：\n"
        "- `{patient_id}` / `{iteration}` / `{max_iteration}`\n"
        "- `{fallback_level}` 当前 AI 输出的降级级别（json/markdown 等）\n"
        "- `{blocked_flag}` 是否有证据不足的标记\n"
        "- `{features_json}` 异常指标清单\n"
        "- `{evidence_json}` 证据清单\n"
        "- `{legal_evidence_ids}` 合法可引用的证据 ID 集合\n"
        "- `{report_json}` 待审查的方案原文\n\n"
        "**一般不需要修改**。"
    ),
)


__all__ = [
    "SYSTEM_PROMPT_CRITIQUE",
    "USER_TEMPLATE_CRITIQUE",
    "JSON_SCHEMA_CRITIQUE",
    "REGEX_FALLBACKS_CRITIQUE",
    "build_critique_messages",
]
