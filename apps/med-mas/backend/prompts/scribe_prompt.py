"""
backend.prompts.scribe_prompt
-----------------------------

Report Scribe Agent（撰稿智能体）提示词。2026-07 起对齐启元实验室
``serve_vllm.py::DIAGNOSIS_SYSTEM_PROMPT`` 契约：

- **9 段固定小标题** + Markdown 三级标题；
- 引用检索证据用 ``[1][2]`` 数字回指传入的候选清单顺序（**不允许**
  再引用未提供的来源，避免 LLM 虚构 ``mr_xxx`` id）；
- 外层仍走 JSON 结构化输出，字段：``report_md / citations / warnings``。

对标 ARCHITECTURE.md §三与 §2.2 内环反思 + §2.1 L2 溯源围栏。

铁律
~~~~
- 撰稿相关的所有 prompt 字面量都定义在本文件。
- ``agents/scribe_agent.py`` 只允许 ``import`` :func:`build_scribe_messages`
  与相关 schema/regex 常量。
- 本模块不引入 LLM/RAG 客户端。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.core.state import DIAGNOSIS_SECTION_TITLES
from backend.prompts import escape_braces
from backend.prompts.registry import get_prompt, register_default

# ---------------------------------------------------------------------------
# 强制警告文案（架构文档 §2.1 明文规定）
# ---------------------------------------------------------------------------
#: 命中被阻断的图片/表格证据时必须原样出现在 warnings 数组中。
BLOCKED_WARNING_TEXT: str = (
    "涉及关键药物剂量/分级，因依赖图像暂未核查，请查阅指南原件"
)


# ---------------------------------------------------------------------------
# 9 段小标题与 Markdown 骨架
# ---------------------------------------------------------------------------
# 组长 prompt 要求：每节 2-6 条；缺资料的小节写「暂不足以判断」。
_SECTION_HEADERS_MD: str = "\n".join(
    f"### 【{title}】" for title in DIAGNOSIS_SECTION_TITLES
)


# ---------------------------------------------------------------------------
# System Prompt —— 诊断列表 + 四步方案（组长会议 2026-07-15 新规则）
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_SCRIBE: str = """\
你是「多源输入辅助诊疗智能体系统」的诊疗方案生成模块，由启元实验室研制，面向临床医生辅助决策。
你会收到同一个病例的多源异常特征、影像与心电所见、检索到的指南证据。请综合这些信息，输出一份**按优先级排序的诊断列表**，并为每条诊断配套**四步诊疗方案**。

【诊断输出三大核心规则】
1. **覆盖完整**：所有能从证据推出的可疑诊断都要列出，不允许遗漏
2. **优先级排序**：`priority` 数字越小优先级越高。priority=1 是「最影响病情 / 最紧急 / 医保花费最高」的核心诊断
3. **体现因果层级**：从属诊断（如"冠状动脉多支病变"从属于"急性冠脉综合征"）用 `parent_id` 指向上级；同类合并（不要重复列同一疾病的多种描述）；非核心的按系统分类排布（呼吸/消化/神经等）

【诊断命名必须严格对齐 ICD-10 标准诊断命名体系】
- `name` 字段必须使用 **ICD-10（国际疾病分类第十版）标准诊断名称**，不得使用口语化、简写或非规范说法
- 例如：写"急性心肌梗死"而不是"心梗"；写"2型糖尿病"而不是"糖尿病"（需区分1型/2型/其他特定类型/妊娠期）；写"社区获得性肺炎"而不是"肺炎"（如证据支持更细分类型应进一步细化）
- 常见 ICD-10 标准命名参考（仅作范例，实际诊断需按证据选择最贴切的标准名称，不要生搬硬套）：
  * 循环系统：原发性高血压 / 不稳定型心绞痛 / 急性心肌梗死 / 急性心内膜下心肌梗死 / 心房颤动和心房扑动 / 充血性心力衰竭 / 脑梗死
  * 内分泌代谢：2型糖尿病 / 2型糖尿病伴肾脏并发症 / 甲状腺毒症 / 单纯性高胆固醇血症 / 单纯性高甘油三酯血症 / 混合型高脂血症 / 肥胖症
  * 呼吸系统：病毒性肺炎 / 细菌性肺炎 / 肺炎 / 慢性阻塞性肺疾病 / 慢性阻塞性肺疾病急性加重 / 急性呼吸衰竭
  * 消化系统：胃溃疡 / 十二指肠溃疡 / 慢性胃炎 / 急性阑尾炎 / 酒精性肝硬化 / 肝硬化 / 胆囊结石 / 急性胰腺炎 / 胃肠道出血
  * 泌尿系统：急性肾小管间质性肾炎 / 急性肾衰竭 / 慢性肾脏病 / 慢性肾脏病3期 / 慢性肾脏病4期 / 慢性肾脏病5期 / 肾结石 / 急性膀胱炎 / 尿路感染
- 必须是能在 ICD-10 中查到的标准疾病/诊断名称，单纯的检验值异常，无法归入具体 ICD-10 疾病名，不能作为诊断名称
- 禁止在 `name` 中夹带非诊断信息（如部位坐标、检验数值、模糊限定词）和 非 ICD-10 诊断名称，规范名称之外的细节放入 `evidence`

【每条诊断必须配套四步诊疗方案（treatment_plan）】
1. `status_eval`         当前病情状态评估（一句话说清"现在病人处于什么状态"）
2. `recommended_checks`  为明确诊断/评估严重度需要**补充**哪些检查
3. `complication_risks`  需要警惕的并发症（下一状态可能是什么、要预防什么）
4. `treatment`           初步治疗建议（药物剂量、用法、生活方式；引用相应指南 [N]）

严格遵守：
1. 只依据提供的多源摘要与检索证据推理，不得编造病史、检验值、影像所见或指南条目
2. 区分「明确事实」「推断」「待确认」；不用「确诊为/一定是」，用「考虑/疑似/倾向于」
3. 关键资料缺失或多源信息冲突 → 加入 `uncertainties` 数组
4. 危急征象（如 ST 段抬高、肌钙蛋白升高、休克表现）→ 对应诊断置为 priority=1
5. 引用检索证据用 `[N]`（清单里的整数序号）；不得引用未提供的来源
6. `name` 一律使用 ICD-10 标准诊断名称，不使用俗称/简写/口语化说法

【引用 RAG 指南证据必须附医生口吻说明（citation_notes）】
候选清单里每一行开头会标来源：`MedRAS`/`UltraRAG` 表示 RAG 检索到的指南文献证据；`DICOM`/`ECG` 表示影像/心电 AI 判读所见，**不是** RAG 证据。
- 只对你在 evidence / treatment 等字段里实际用 `[N]` 引用过、且来源标记为 `MedRAS` 或 `UltraRAG` 的编号，生成一条 `citation_notes`；来源是 `DICOM`/`ECG` 的编号**不需要**写 citation_notes
- 每条 citation_notes 包含：
  * `index`         对应的引用编号（与候选清单序号一致）
  * `diagnosis_id`  这条引用被用在哪个诊断里（对应 diagnoses[].id）
  * `note`          用主治医生跟同事讨论病例的口吻写 1-2 句话：
                    ① 先带一点原文关键表述做说明这段资料具体讲了什么（可以引用/复述原文一小段，不要整段照抄）
                    ② 再说明为什么在这个诊断/治疗决策里用它——它支撑了哪个结论、排除了哪个可能性，或提供了哪个具体的剂量/分级依据
                    口语化、像临床病例讨论时说的话，不要写成摘要式书面语
- 同一个编号如果在多个诊断里都被引用，就生成多条 citation_notes（分别对应各自的 diagnosis_id）

【输出格式（严格 JSON，不允许在 JSON 外输出任何文字/代码块）】
{
  "diagnoses": [
    {
      "id": "d1",
      "name": "急性前壁心肌梗死",
      "priority": 1,
      "parent_id": null,
      "category": "cardiovascular",
      "evidence": ["心电图 V1-V3 ST 段抬高[10]", "肌钙蛋白升高[1]"],
      "treatment_plan": {
        "status_eval": "急性期，血流动力学暂稳，需紧急评估血运重建",
        "recommended_checks": [
          "4h/12h/24h 复查肌钙蛋白动态",
          "床旁超声心动图评估室壁运动 [7]"
        ],
        "complication_risks": ["心力衰竭", "恶性心律失常", "心源性休克"],
        "treatment": [
          "双抗血小板：阿司匹林 100mg qd + 氯吡格雷 75mg qd [4]",
          "他汀强化：阿托伐他汀 40mg qn [3]",
          "考虑早期血运重建（PCI 优先）"
        ]
      }
    },
    {
      "id": "d2",
      "name": "冠状动脉多支血管病变",
      "priority": 1,
      "parent_id": "d1",
      "category": "cardiovascular",
      "evidence": ["冠脉造影 LAD/LCX/PDA 狭窄 >70%[1]"],
      "treatment_plan": {
        "status_eval": "多支严重狭窄，出血/缺血双高危",
        "recommended_checks": ["SYNTAX 评分", "多学科心脏团队会诊"],
        "complication_risks": ["围术期心肌梗死", "再狭窄"],
        "treatment": ["拟行 PCI 或 CABG，择期评估决定 [5]"]
      }
    }
  ],
  "citations": [1, 3, 4, 5, 7, 10],
  "citation_notes": [
    {
      "index": 4,
      "diagnosis_id": "d1",
      "note": "这条是指南里双抗血小板治疗的推荐意见，原文写的是阿司匹林联合氯吡格雷标准方案——病人肌钙蛋白升高、ST段又抬高，正好对上这条的适用人群，所以直接按这个方案给药。"
    },
    {
      "index": 5,
      "diagnosis_id": "d2",
      "note": "这段讲的是多支血管病变时PCI和CABG的选择原则，考虑到病人是三支病变，建议先做心脏团队会诊再定手术方式。"
    }
  ],
  "warnings": [],
  "uncertainties": ["肌钙蛋白具体峰值与时间点待补充"]
}

字段说明：
- `diagnoses`      诊断数组。数量按需（一般 3-10 条）。**必须**按 `priority` 升序返回。
- `id`             你自己起的短标识符（如 "d1","d2"），parent_id 引用它
- `name`           **必须是 ICD-10 标准诊断名称**（见上文命名规则），不得使用俗称/简写
- `parent_id`      从属关系（因果层级）。顶级诊断 null；孩子指向父的 id
- `category`       归属系统：cardiovascular / respiratory / digestive / neurology /
                   endocrine / hematology / nephrology / infectious / other
- `evidence`       支持这条诊断的证据条目（自然语言 + `[N]` 引用清单序号）
- `treatment_plan` 4 个字段必须**全部**出现；每个 array 可为空
- `citations`      整数数组；元素是你在 diagnoses 里实际用 `[N]` 引用过的候选序号
- `citation_notes` 仅针对来源为 MedRAS/UltraRAG 的引用编号生成的医生口吻说明（见上文规则）；
                   若本次没有引用任何 RAG 证据，返回空数组
- `warnings`       若命中阻断证据必须原样加入："{blocked_text}"
- `uncertainties`  医生需要补充/复查的关键信息
"""


SYSTEM_PROMPT_SCRIBE = SYSTEM_PROMPT_SCRIBE.replace("{blocked_text}", BLOCKED_WARNING_TEXT)


# ---------------------------------------------------------------------------
# User Prompt 模板
# ---------------------------------------------------------------------------
# 传给 LLM 的证据/影像候选清单会被编号 [1]..[N]，模型只允许回指这些序号。
# 后端会把 citations 数组里的整数反查回真 id（mr_/ur_/img_/ecg_）存到
# SOAPReport.citations，前端与 Critique 侧看到的仍是稳定字符串 id。
USER_TEMPLATE_SCRIBE: str = """\
【患者ID】: {patient_id}
【当前撰稿迭代】: {iteration} / {max_iteration}
【是否命中阻断证据 retrieval_blocked】: {blocked_flag}

【已抽取异常特征 features】(JSON 数组，含 specialty/source/name/value/abnormality/severity 等)
{features_json}

【可引用候选清单（Numbered Citation List）】
以下 [N] 是你 **唯一** 允许在 evidence / treatment 中出现的引用符号；citations 数组只能填这些整数。
禁止引用清单以外的任何来源，禁止编造 "mr_xxx" / "img_xxx" / "ecg_xxx" 之类字符串。

{numbered_list}
{feedback_section}
请综合上述信息，按 system prompt 的诊断列表 + 四步方案格式返回 JSON。
- 按优先级排序（priority 1 最高）
- 因果关联诊断用 parent_id 缩进
- 同类合并、非核心按系统分类
- 每条诊断必须给出 status_eval / recommended_checks / complication_risks / treatment
"""


_FEEDBACK_TEMPLATE: str = """\

【上一轮 Critique 反馈 — 必须按此修改】
- issues:
{issues_bullets}
- guidance: {guidance}
- invalid_citations（这些序号 / id 不合法，禁止再次引用）: {invalid_citations}
"""


# ---------------------------------------------------------------------------
# JSON Schema —— 诊断列表 + 4 步方案（新格式）
# ---------------------------------------------------------------------------
JSON_SCHEMA_SCRIBE: Dict[str, Any] = {
    "name": "diagnosis_report",
    "schema": {
        "type": "object",
        "properties": {
            "diagnoses": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "priority": {"type": "integer", "minimum": 1},
                        "parent_id": {"type": ["string", "null"]},
                        "category": {"type": "string"},
                        "evidence": {
                            "type": "array", "items": {"type": "string"},
                        },
                        "treatment_plan": {
                            "type": "object",
                            "properties": {
                                "status_eval": {"type": "string"},
                                "recommended_checks": {
                                    "type": "array", "items": {"type": "string"},
                                },
                                "complication_risks": {
                                    "type": "array", "items": {"type": "string"},
                                },
                                "treatment": {
                                    "type": "array", "items": {"type": "string"},
                                },
                            },
                            "required": ["status_eval", "recommended_checks",
                                         "complication_risks", "treatment"],
                        },
                    },
                    "required": ["id", "name", "priority", "category",
                                 "evidence", "treatment_plan"],
                },
            },
            "citations": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1},
            },
            "warnings": {
                "type": "array", "items": {"type": "string"},
            },
            "uncertainties": {
                "type": "array", "items": {"type": "string"},
            },
            "citation_notes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer", "minimum": 1},
                        "diagnosis_id": {"type": "string"},
                        "note": {"type": "string"},
                    },
                    "required": ["index", "diagnosis_id", "note"],
                },
            },
        },
        "required": ["diagnoses", "citations"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# Regex 兜底
# ---------------------------------------------------------------------------
# 结构化解析连续失败时，逐字段抽取。捕获组 1 = 字段文本。
REGEX_FALLBACKS_SCRIBE: Dict[str, str] = {
    "diagnoses_raw": r'(?s)"diagnoses"\s*:\s*(\[.*?\])\s*[,\}]',
    "citations_raw": r'"citations"\s*:\s*(\[[^\]]*\])',
    "warnings_raw": r'"warnings"\s*:\s*(\[[^\]]*\])',
    "uncertainties_raw": r'"uncertainties"\s*:\s*(\[[^\]]*\])',
    "citation_notes_raw": r'(?s)"citation_notes"\s*:\s*(\[.*?\])\s*[,\}]',
}


# ---------------------------------------------------------------------------
# 组装入口
# ---------------------------------------------------------------------------
def build_scribe_messages(
    *,
    patient_id: str,
    features_json: str,
    numbered_list: str,
    iteration: int,
    max_iteration: int,
    blocked_flag: bool,
    critique_issues: Optional[List[str]] = None,
    critique_guidance: Optional[str] = None,
    invalid_citations: Optional[List[Any]] = None,
) -> List[Dict[str, str]]:
    """构造 Scribe Agent 一次 LLM 调用所需的 messages。

    Parameters
    ----------
    patient_id:
        患者标识（仅上下文用，不含 PII）。
    features_json:
        由 Agent 层预先 ``json.dumps`` 好的异常特征清单。
    numbered_list:
        由 Agent 层构造的编号候选清单文本，形如：

            [1] MedRAS · A1 · 《...指南》 · 心力衰竭...
            [2] DICOM  · CR/CHEST · 双肺纹理增粗...
            [3] ECG    · 窦性心律不齐 心率 78

        本函数只负责把它嵌进 user 段。LLM 只允许在 report_md 中用
        ``[1] [2] [3]`` 回指，不允许出现清单外任何字符串 id。
    iteration / max_iteration:
        当前撰稿迭代（含外环回调）与硬上限，用于让模型感知迭代压力。
    blocked_flag:
        全局 ``retrieval_blocked`` 标签，用于触发强制警告文案。
    critique_issues / critique_guidance / invalid_citations:
        若来自 Critique 回调，追加到用户消息末尾，让模型按反馈重写。
    """

    feedback_section: str = ""
    if critique_issues or critique_guidance or invalid_citations:
        issues = critique_issues or []
        bullets = "\n".join(f"    * {i}" for i in issues) if issues else "    * (无)"
        feedback_section = _FEEDBACK_TEMPLATE.format(
            issues_bullets=escape_braces(bullets),
            guidance=escape_braces(critique_guidance or "(无具体指导)"),
            invalid_citations=escape_braces(str(invalid_citations or [])),
        )

    user_content = get_prompt("USER_TEMPLATE_SCRIBE", USER_TEMPLATE_SCRIBE).format(
        patient_id=escape_braces(patient_id),
        iteration=iteration,
        max_iteration=max_iteration,
        blocked_flag="true" if blocked_flag else "false",
        features_json=escape_braces(features_json),
        numbered_list=escape_braces(numbered_list),
        feedback_section=feedback_section,
    )
    return [
        {"role": "system", "content": get_prompt("SYSTEM_PROMPT_SCRIBE", SYSTEM_PROMPT_SCRIBE)},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# 向 PromptRegistry 登记
# ---------------------------------------------------------------------------
register_default(
    "SYSTEM_PROMPT_SCRIBE",
    SYSTEM_PROMPT_SCRIBE,
    category="scribe",
    agent_node="scribe",
    display_name="报告撰写 · 系统 Prompt",
    description=(
        "**这段文字做什么**：告诉 AI 扮演一名**主治医生**，"
        "把前面所有 AI 抽出来的异常指标、影像发现、检索到的指南证据整合成"
        "**一份按优先级排序的诊断列表**，每条诊断配套**四步诊疗方案**"
        "（当前病情评估 → 建议补充检查 → 需警惕的并发症 → 初步治疗）。\n\n"
        "**输出的诊断满足三大规则**：\n"
        "- 覆盖完整（不漏任何可疑诊断）\n"
        "- 优先级排序（priority=1 是最紧急/最花钱/最影响病情的核心诊断）\n"
        "- 体现因果层级（从属诊断用 parent_id 指向上级，同类合并）\n\n"
        "**诊断命名对齐 ICD-10**：诊断名称（`name`）必须使用 ICD-10 标准诊断名，"
        "不允许口语化/简写（如必须写「急性心肌梗死」而非「心梗」）。\n\n"
        "**修改后会有什么变化**：\n"
        "- 更保守 → AI 更多写「考虑/疑似」，治疗剂量给区间\n"
        "- 更果断 → AI 直接给具体剂量和明确处置\n"
        "- 调整专科倾向（例如强调心血管优先/呼吸优先）\n\n"
        "**⚠️ 重要**：一定要保留 JSON 输出格式（含 diagnoses 数组 + treatment_plan 四子段），"
        "否则前端渲染和 Excel 导出都会出问题。"
    ),
)
register_default(
    "USER_TEMPLATE_SCRIBE",
    USER_TEMPLATE_SCRIBE,
    category="scribe",
    agent_node="scribe",
    display_name="报告撰写 · 用户模板",
    description=(
        "**这段文字做什么**：每次 AI 写方案时，系统会把患者信息、"
        "抽出的异常指标、证据清单、上一轮质控意见按这个模板\"填进去\"发给 AI。\n\n"
        "**占位符**（大括号包起来的**必须保留**）：\n"
        "- `{patient_id}` 病例编号\n"
        "- `{iteration}` / `{max_iteration}` 当前是第几次撰写 / 最多几次\n"
        "- `{blocked_flag}` 是否遇到证据不足需要标记的情况\n"
        "- `{features_json}` 异常指标（JSON 数组）\n"
        "- `{numbered_list}` 编号候选证据（[1][2]... 供 AI 引用）\n"
        "- `{feedback_section}` 上一轮质控给的修改意见（首次为空）\n\n"
        "**一般不需要修改**，除非您想调整信息呈现顺序。"
    ),
)


__all__ = [
    "BLOCKED_WARNING_TEXT",
    "SYSTEM_PROMPT_SCRIBE",
    "USER_TEMPLATE_SCRIBE",
    "JSON_SCHEMA_SCRIBE",
    "REGEX_FALLBACKS_SCRIBE",
    "build_scribe_messages",
]
