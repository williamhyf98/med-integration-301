"""
backend.core.state
------------------

LangGraph 状态机的 **全局血液**：:class:`PatientState`。

对标 ARCHITECTURE.md §三：Orchestrator Agent 维护包含 *原始数据、中间
特征、检索证据、最终报告、报错日志* 的全局上下文；以及 §2.2 关于
Scribe 内环 (max_iterations=2) 与 Critique 外环回调的迭代控制。

设计约束
~~~~~~~~
1. **顶层 State 必须是 TypedDict**：LangGraph checkpoint 与 reducer
   机制以此为契约。累积字段（features / evidence / feedback / errors）
   使用 ``Annotated[List[X], operator.add]``，让每个节点只返回增量。
2. **子结构使用 Pydantic BaseModel**：Specialist / RAG / Scribe /
   Critique 之间的数据契约必须强类型可校验，防止 hallucination 塞进
   非法字段。
3. **evidence_id 与 retrieval_blocked 是 L2 围栏钩子**：不能随意重命名。
4. **迭代上限硬编码为常量**：源自架构文档，可通过 config 覆盖。
"""

from __future__ import annotations

import operator
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from backend.core.config import get_settings

# ---------------------------------------------------------------------------
# 迭代上限（源自 ARCHITECTURE.md §2.2 + 团队常量 MAX_REFLECTION_ITERATIONS）
# ---------------------------------------------------------------------------
def get_max_scribe_reflections() -> int:
    """Scribe Agent 内环自我纠错的最大次数。

    默认取 ``MAX_REFLECTION_ITERATIONS``；可通过
    ``REFLECTION_MAX_SCRIBE_REFLECTIONS_OVERRIDE`` 精细覆盖。
    """

    return get_settings().reflection.max_scribe_reflections


def get_max_critique_callbacks() -> int:
    """Critique Agent 外环回调的最大次数。

    默认取 ``MAX_REFLECTION_ITERATIONS``；可通过
    ``REFLECTION_MAX_CRITIQUE_CALLBACKS_OVERRIDE`` 精细覆盖。
    超过后强制触发 human_review。
    """

    return get_settings().reflection.max_critique_callbacks


# NOTE: 历史遗留的 MAX_SCRIBE_INTERNAL_REFLECTIONS / MAX_CRITIQUE_CALLBACKS
# 曾在进程启动时被冻结为快照常量；已迁移至上面两个 accessor 函数。所有运行
# 时代码（workflow / scribe / critique）都直接调用 get_* 以感知 env 覆盖。


# ---------------------------------------------------------------------------
# 通用类型
# ---------------------------------------------------------------------------
WorkflowStatus = Literal[
    "created",
    "ingested",
    "specialists_running",
    "features_extracted",
    "retrieving",
    "evidence_ready",
    "drafting",
    "critiquing",
    "callback_pending",
    "needs_human",
    "done",
    "failed",
]

CallbackTarget = Literal["rag_query", "scribe"]
Severity = Literal["info", "warn", "block", "critical"]
AbnormalityLevel = Literal["low", "high", "abnormal", "critical", "normal", "unknown"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _StrictModel(BaseModel):
    """所有子结构的公共基类：禁额外字段、允许通过 dict 构造。"""

    model_config = ConfigDict(
        extra="forbid",
        arbitrary_types_allowed=False,
        str_strip_whitespace=True,
    )


# ---------------------------------------------------------------------------
# 原始数据
# ---------------------------------------------------------------------------
class RawXmlDocument(_StrictModel):
    """由 parsers.hl7_xml_parser 输出的一份 XML 文书。"""

    doc_id: str
    doc_type: str = Field(description="文书类型，例如 检查报告/检验报告/病历首页")
    parsed: Dict[str, Any] = Field(default_factory=dict, description="结构化解析结果")
    source_path: Optional[str] = None


class DicomImageAsset(_StrictModel):
    """一张 DICOM 转出的 PNG 图片资产（本体不进 State，只存路径与摘要）。"""

    path: str = Field(description="本地 PNG 路径（相对项目根或绝对）")
    kind: Literal["still", "grid", "keyframe"] = "still"
    caption: Optional[str] = Field(
        default=None,
        description="元信息 caption（例如 'CR image of the chest (W CHEST PA) [lung window]'）"
                    "非临床解读；临床级 caption 由 vision_specialist 单独生成。",
    )
    frame_index: Optional[int] = None
    modality_category: Optional[str] = Field(
        default=None,
        description="ultrasound / X-ray / CT / MRI / mammography / PET / nuclear_medicine / ECG / pathology / other",
    )
    us_mode: Optional[str] = Field(
        default=None,
        description="超声专用: B-mode / Color Doppler / PW / CW / M-mode 等",
    )
    window_name: Optional[str] = Field(
        default=None,
        description="CT 窗口名: lung / mediastinum / bone / brain / soft_tissue / minmax",
    )
    size: Optional[List[int]] = Field(
        default=None,
        description="图像尺寸 [width, height]",
    )
    source_dicom_path: Optional[str] = None


class DicomVideoAsset(_StrictModel):
    """一段 DICOM 多帧转出的 MP4 视频资产（当前默认不产出）。"""

    path: str
    caption: Optional[str] = None
    num_frames: int
    fps: Optional[float] = None
    frames_to_sample: Optional[int] = Field(
        default=None,
        description="image_context_budget 建议的抽帧数",
    )
    source_dicom_path: Optional[str] = None


class DicomAiFinding(_StrictModel):
    """由 vision_specialist_agent 生成的临床影像所见。

    ``finding_id`` 稳定（sha1 based），与 UltraRAG evidence_id 走同一命名空间，
    可被 SOAP.citations 引用；触发 L2 围栏时 ``retrieval_blocked=True``。
    """

    finding_id: str = Field(
        description="稳定 ID，格式 'img_<12hex>'；供 Scribe citations 引用",
    )
    series_id: str = Field(description="对应的 RawDicomSeries.series_id")
    modality: str
    body_part: Optional[str] = None
    narrative: str = Field(description="影像临床所见（中文自然语言）")
    quantitative: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="[{metric, value, unit, reference_range, abnormality}]",
    )
    detected_findings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="[{category, location, severity, narrative}]",
    )
    consistency_with_xml_report: Optional[
        Literal["consistent", "extends", "conflicts", "no_report"]
    ] = None
    source_image_paths: List[str] = Field(default_factory=list)
    retrieval_blocked: bool = Field(
        default=False,
        description="L2 围栏钩子：图像质量差 / 判读能力不足 时置 True",
    )
    blocked_reason: Optional[str] = None


class RawDicomSeries(_StrictModel):
    """一份 DICOM series 的完整数据契约（元数据 + 图片资产 + AI 影像所见）。

    - :attr:`meta`           —— pydicom 抽取的原始元数据（Modality / SeriesUID / KVP / ...）
    - :attr:`image_assets`   —— 由 :mod:`backend.parsers.dicom` 转出的 PNG 资产
                                （含每张图的元信息 caption，例如 "CR image of the chest"）
    - :attr:`video_assets`   —— 视频资产；默认打开（``DICOM_US_EXPORT_VIDEO=true``），
                                超声多帧 cine 会导出 MP4 供 vLLM 多模态判读
    - :attr:`ai_findings`    —— 由 vision_specialist_agent 生成的临床影像所见 + 定量测量
    """

    series_id: str
    modality: str
    body_part: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)
    source_path: Optional[str] = None

    # 新增（additive）：影像元信息
    study_uid: Optional[str] = None
    series_description: Optional[str] = None
    manufacturer: Optional[str] = None

    # 新增：图片/视频资产（供多模态 LLM 与前端消费）
    image_assets: List[DicomImageAsset] = Field(default_factory=list)
    video_assets: List[DicomVideoAsset] = Field(default_factory=list)

    # 新增：由 vision_specialist_agent 填充的 AI 影像所见
    ai_findings: List[DicomAiFinding] = Field(default_factory=list)


class EcgImageAsset(_StrictModel):
    """一张 ECG 波形 PNG 资产（由 aECG XML 渲染出的标准 12-lead 图片）。

    - 只保存路径，本体不进 State。
    - 布局固定为 :data:`backend.parsers.ecg.STANDARD_LAYOUT`（I/aVR/V1/V4
      三行 + long lead II），走 25 mm/s × 10 mm/mV 标准约定。
    - 该资产可被 vision_specialist_agent 送入多模态 LLM 判读。
    """

    path: str = Field(description="本地 PNG 路径（相对项目根或绝对）")
    kind: Literal["standard_12lead", "rhythm_strip"] = "standard_12lead"
    caption: Optional[str] = Field(
        default=None,
        description=(
            "元信息 caption，例如 'Standard 12-lead ECG (25 mm/s, 10 mm/mV) "
            "from FA001/xxx.xml'；非临床解读"
        ),
    )
    num_leads: Optional[int] = None
    duration_seconds: Optional[float] = None
    sampling_frequency_hz: Optional[float] = None
    lead_names: List[str] = Field(default_factory=list)
    source_xml_path: Optional[str] = None


class EcgSignalArtifact(_StrictModel):
    """ECG 原始信号数字摘要（signal 模式产物）。

    保留完整波形不现实（12 导联 × 5000 点 = 60000 float），只保留：
    - 每导联 min/max/mean 等统计
    - 每导联前 N 个样点作为形态预览（供 122B 直接读文本感知）

    大小可控：默认 200 样点/导联 × 12 导联 ≈ 20KB 文本；供 specialist_agent
    在 raw_summary 中原样带给 122B。
    """

    format: str = Field(default="HL7 AnnotatedECG XML")
    num_leads: int
    samples_per_lead: int
    sampling_frequency_hz: float
    duration_seconds: float
    sample_interval_seconds: float
    units: str = Field(default="mV")
    lead_names: List[str] = Field(default_factory=list)
    lead_stats: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="[{name, min_mv, max_mv, mean_mv, rms_mv, num_samples}]",
    )
    samples_preview_mv: Dict[str, List[float]] = Field(
        default_factory=dict,
        description=(
            "{lead_name: [前 N 个 mV 值]}；N 由 EcgProcessingSettings."
            "signal_samples_per_lead_preview 控制"
        ),
    )
    samples_preview_count: int = Field(
        default=0,
        description="每导联抽样点数（= samples_preview_mv 每 list 的长度）",
    )
    source_xml_path: Optional[str] = None


class EcgAiFinding(_StrictModel):
    """由 vision_specialist_agent 对 ECG 12-lead PNG 生成的临床判读。

    与 :class:`DicomAiFinding` 对称，专门针对心电图判读：节律 / 心率 /
    间期（PR/QRS/QT）/ ST-T 改变 / 传导异常 / 房室肥大 等。

    ``finding_id`` 稳定（sha1 based），与 DicomAiFinding / RAG evidence_id
    走同一命名空间，可被 SOAP.citations 引用；触发 L2 围栏时
    ``retrieval_blocked=True``。
    """

    finding_id: str = Field(
        description="稳定 ID，格式 'ecg_<12hex>'；供 Scribe citations 引用",
    )
    record_id: str = Field(description="对应的 RawEcgRecord.record_id")
    narrative: str = Field(description="心电图临床判读（中文自然语言）")
    quantitative: List[Dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "[{metric, value, unit, reference_range, abnormality}]；常见 metric："
            "heart_rate_bpm, PR_ms, QRS_ms, QT_ms, QTc_ms, axis_degree"
        ),
    )
    detected_findings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "[{category, location, severity, narrative}]；常见 category："
            "rhythm_abnormality, ST_elevation, ST_depression, T_wave_inversion, "
            "conduction_block, chamber_hypertrophy, arrhythmia"
        ),
    )
    consistency_with_xml_report: Optional[
        Literal["consistent", "extends", "conflicts", "no_report"]
    ] = None
    source_image_paths: List[str] = Field(default_factory=list)
    retrieval_blocked: bool = Field(
        default=False,
        description="L2 围栏钩子：图像质量差 / 判读能力不足 时置 True",
    )
    blocked_reason: Optional[str] = None


class RawEcgRecord(_StrictModel):
    """一份 ECG 记录的完整数据契约。

    双模式产物挂在同一条记录上（便于团队做 signal vs image 对比消融）：

    - :attr:`signal_artifact` —— **signal 模式**：从 aECG XML 抽的原始波形
      数字摘要（供 specialist_agent 通过文本喂给 122B）
    - :attr:`image_assets`    —— **image 模式**：由 backend.parsers.ecg 渲染
      的标准 12-lead PNG（供 vision_specialist_agent 通过多模态调用喂给 122B）

    两个模式互不依赖；上层通过 :class:`EcgProcessingSettings.render_mode`
    决定是否生成任一或全部（默认 ``both``）。
    """

    record_id: str
    lead_count: Optional[int] = None
    duration_seconds: Optional[float] = None
    sampling_rate_hz: Optional[float] = None
    summary: Dict[str, Any] = Field(default_factory=dict)
    source_path: Optional[str] = None

    # 双模式产物
    signal_artifact: Optional[EcgSignalArtifact] = None
    image_assets: List[EcgImageAsset] = Field(default_factory=list)

    # 由 vision_specialist_agent 对 image_assets 判读产生的临床所见
    ai_findings: List[EcgAiFinding] = Field(default_factory=list)


class RawDataBundle(_StrictModel):
    """所有原始输入的聚合，来自 parsers 层。"""

    patient_id: str
    xml_documents: List[RawXmlDocument] = Field(default_factory=list)
    dicom_series: List[RawDicomSeries] = Field(default_factory=list)
    ecg_records: List[RawEcgRecord] = Field(default_factory=list)
    intake_meta: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 中间特征（Specialist Agent 输出）
# ---------------------------------------------------------------------------
class ClinicalFeature(_StrictModel):
    """一条精简的异常特征，供 RAG 查询与撰稿使用。"""

    specialty: str = Field(description="归属科室，例如 cardiology / hematology")
    source: str = Field(description="原始来源，四选一：history / lab / exam / imaging（与前端四板块一一对应）")
    name: str = Field(description="指标/所见名称")
    value: Optional[str] = None
    unit: Optional[str] = None
    reference_range: Optional[str] = None
    abnormality: AbnormalityLevel = "abnormal"
    severity: Optional[str] = Field(default=None, description="mild / moderate / severe")
    evidence_anchor: Optional[str] = Field(
        default=None,
        description="回指原始数据的锚点（doc_id / 段落号 / 时间戳）",
    )
    extracted_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# RAG 检索
# ---------------------------------------------------------------------------
class RAGQuery(_StrictModel):
    """RAG Agent 一次查询的记录。Critique 回调会追加新的 RAGQuery。"""

    query_id: str
    query_text: str
    tags: List[str] = Field(default_factory=list)
    top_k: int
    triggered_by: str = Field(
        default="rag_query_agent",
        description="rag_query_agent / critique_callback / human_review",
    )
    created_at: datetime = Field(default_factory=_utcnow)


class EvidenceItem(_StrictModel):
    """RAG 返回的指南证据切片，必须携带 evidence_id 与 blocked 标签。

    - ``evidence_id`` 用于溯源强制校验（§2.1）。若无法通过正则/哈希校验，
      Critique 将剔除相关结论。
    - ``retrieval_blocked`` 为 True 表示命中的切片包含未核查图片/表格，
      系统必须在报告中插入警告文案。
    """

    evidence_id: str = Field(min_length=1)
    source_title: str
    snippet: str
    grade: Optional[str] = Field(default=None, description="指南等级，例如 A1 / A2")
    retrieval_blocked: bool = False
    blocked_reason: Optional[str] = None
    query_id: Optional[str] = None
    score: Optional[float] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
#: 组长指定的 9 段固定小标题（Markdown 三级标题），来源：
#: 启元实验室 ``serve_vllm.py::DIAGNOSIS_SYSTEM_PROMPT``。
#: 顺序即渲染顺序，key 也作为 ``SOAPReport.sections_md`` 的字典键。
DIAGNOSIS_SECTION_TITLES: List[str] = [
    "病例综合摘要",
    "主要问题列表",
    "风险分层与危急提示",
    "建议诊断方向",
    "建议检查与补充资料",
    "初步治疗与处置建议",
    "转诊/分级救治建议",
    "待确认项",
    "不确定性声明",
]


class SOAPReport(_StrictModel):
    """Scribe Agent 输出的结构化诊疗报告。

    历史兼容
    ~~~~~~~~
    早期版本按 SOAP 四段（subjective/objective/assessment/plan）设计；组长
    2026-07 起要求切换为 **9 段固定小标题** + Markdown 三级标题渲染 +
    数字 ``[N]`` 引用（见 :data:`DIAGNOSIS_SECTION_TITLES`）。为不破坏
    API 兼容，本 schema 采取**双通路**方案：

    - **新字段（推荐）**：
        - :attr:`report_md`   —— LLM 生成的完整 Markdown 报告
        - :attr:`sections_md` —— 按 9 段标题拆好的 dict（key 与
          :data:`DIAGNOSIS_SECTION_TITLES` 中一一对应）
    - **旧字段**（向前兼容前端 / 老 API 消费方）：
        - subjective / objective / assessment / plan —— 由 Scribe 层从
          ``sections_md`` 中挑对应段落映射填充：
              * subjective ← 病例综合摘要
              * objective  ← 主要问题列表
              * assessment ← 建议诊断方向 + 风险分层与危急提示
              * plan       ← 初步治疗与处置建议 + 建议检查与补充资料 +
                              转诊/分级救治建议

    citations 保持 ``List[str]``，元素为**反查后的真 id**（``mr_/ur_/
    img_/ecg_ 前缀``）；Scribe 层负责把 LLM 输出的 ``[1][2]`` 数字回指
    映射回真 id 后再存入本字段。
    """

    # ---- 旧 SOAP 4 段（可能为空，从 sections_md 映射填充） -------------
    subjective: str = ""
    objective: str = ""
    assessment: str = ""
    plan: str = ""

    # ---- 新 9 段 Markdown 报告 -----------------------------------------
    report_md: str = Field(
        default="",
        description="完整 Markdown 诊疗报告，含 9 段三级标题",
    )
    sections_md: Dict[str, str] = Field(
        default_factory=dict,
        description=(
            "按 DIAGNOSIS_SECTION_TITLES 拆好的段落字典；"
            "缺资料的段其值为 '暂不足以判断'"
        ),
    )

    citations: List[str] = Field(
        default_factory=list,
        description=(
            "使用的合法 id 集合（mr_/ur_/img_/ecg_ 前缀）；Critique 会"
            "与 State.evidence + ai_findings 交叉校验"
        ),
    )
    diagnoses: List[Dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "**新版核心输出**：诊断列表 + 四步诊疗方案（组长 2026-07-15 会议规则）。\n"
            "每条：{id, name, priority, parent_id, category, evidence:[],\n"
            "  treatment_plan:{status_eval, recommended_checks:[], complication_risks:[], treatment:[]}}\n"
            "按 priority 升序；parent_id 体现因果层级；同类合并。\n"
            "旧格式 report_md/sections_md 会从本字段自动生成，保证向前兼容。"
        ),
    )
    uncertainties: List[str] = Field(
        default_factory=list,
        description="LLM 判定为「关键待确认」的信息缺口清单",
    )
    warnings: List[str] = Field(
        default_factory=list,
        description="因 retrieval_blocked 等 L2 触发而插入的显式警告文案",
    )
    fallback_level: str = Field(
        default="json",
        description="生成时最终的 LLM 结构化降级级别，供 Critique 参考",
    )
    scribe_iteration: int = 0
    citation_notes: Dict[str, str] = Field(
        default_factory=dict,
        description=(
            "evidence_id -> 医生口吻说明文字；仅对来源为 MedRAS/UltraRAG"
            "（mr_/ur_ 前缀）且被实际引用的证据生成，DICOM/ECG 不生成"
        ),
    )
    generated_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# Critique 反馈
# ---------------------------------------------------------------------------
class CritiqueFeedback(_StrictModel):
    """外环同行评议的一次评审结果。

    当 ``passed`` 为 False 时，``reroute_to`` 决定回调链路走向：
    ``rag_query`` 会带上 ``add_tags`` 让检索智能体叠加标签重检索；
    ``scribe`` 则跳过检索，直接让撰稿智能体依据 ``guidance`` 重写。
    """

    critique_iteration: int
    passed: bool
    severity: Severity = "info"
    issues: List[str] = Field(default_factory=list, description="不合格点清单")
    guidance: str = Field(
        default="",
        description="给下游 Agent 的可执行修改指令（不含具体医学 prompt）",
    )
    reroute_to: Optional[CallbackTarget] = None
    add_tags: List[str] = Field(default_factory=list)
    invalid_citations: List[str] = Field(
        default_factory=list,
        description="被溯源校验判为非法的 evidence_id 列表",
    )
    triggers_human_review: bool = False
    human_review_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# 错误日志
# ---------------------------------------------------------------------------
class ErrorLog(_StrictModel):
    """一条运行时错误。所有异常路径都应写入此列表。"""

    where: str = Field(description="发生位置：模块名/节点名/agent 名")
    kind: str = Field(description="错误类型：exception 类名或业务错误码")
    message: str
    severity: Severity = "warn"
    at: datetime = Field(default_factory=_utcnow)
    context: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 顶层 State（LangGraph TypedDict）
# ---------------------------------------------------------------------------
def _merge_narrative_dict(
    a: Optional[Dict[str, str]], b: Optional[Dict[str, str]]
) -> Dict[str, str]:
    """PatientState.per_source_narrative 的 reducer（SPLIT 模式必需）。

    合并规则
    ~~~~~~~~
    - 结果按 key 逐一合并；``b`` 的非空值覆盖 ``a`` 的同名 key
    - **空字符串不覆盖已有非空内容**（避免某 agent 返回 ``{"lab":""}`` 把
      lab_specialist 已写好的内容洗掉）
    - ``a`` 和 ``b`` 都是 ``None`` 或缺失时返回空 dict

    多个 fan-out agent（history/lab/exam/vision）同一 super-step 里各自
    ``return {"per_source_narrative": {"lab": "..."}}`` 时，LangGraph
    会调本函数把它们合并成一个完整 4-key 字典。
    """

    out: Dict[str, str] = dict(a or {})
    for k, v in (b or {}).items():
        if isinstance(v, str) and v.strip():
            out[k] = v
        elif k not in out:
            # 首次写入即使是空字符串也保留（占位）
            out[k] = v or ""
    return out


def _pick_latest_status(
    a: Optional[str], b: Optional[str]
) -> str:
    """PatientState.status 的 reducer。

    SPLIT 模式 3 个 fan-out agent 同一 super-step 都返回 status="features_extracted"，
    LangGraph 要求同一步只能有 1 个值。用这个 reducer：
    - 若 ``b`` 非空 → 取 ``b``（更新覆盖）
    - 否则保留 ``a``
    - 同一 super-step 里多个 agent 都返回 "features_extracted" → 结果仍然是
      "features_extracted"（reducer 幂等）
    """

    if b:
        return b
    return a or "created"


def _pick_latest_updated_at(
    a: Optional[str], b: Optional[str]
) -> str:
    """PatientState.updated_at 的 reducer：取字典序更晚的（ISO 8601 时间戳）。"""

    if not a and not b:
        return ""
    if not a:
        return b or ""
    if not b:
        return a
    return b if b >= a else a


def _reduce_fallback_level_max(
    a: Optional[str], b: Optional[str]
) -> str:
    """PatientState.fallback_level_max 的 reducer：取两者中更严重的。

    直接复用 :func:`escalate_fallback`。SPLIT 模式 3 个 fan-out agent 都写
    fallback_level_max 时会用本函数合并。
    """

    if not a:
        return b or "json"
    if not b:
        return a
    return escalate_fallback(a, b)


class PatientState(TypedDict, total=False):
    """LangGraph 全局状态。

    字段合并策略
    ~~~~~~~~~~~~
    - ``Annotated[List[X], operator.add]`` 字段：节点返回增量列表即可，
      LangGraph 自动 append。适用于 features / evidence / rag_queries /
      critique_feedback / errors。
    - ``Annotated[Dict[str, str], _merge_narrative_dict]``：多个 fan-out
      agent 各写一个 key（history/lab/exam/imaging），LangGraph super-step
      结束时合并（空值不覆盖非空值）。适用于 per_source_narrative。
    - ``Annotated[str, _pick_latest_status]`` / ``_pick_latest_updated_at`` /
      ``_reduce_fallback_level_max``：SPLIT 模式并发写这些标量字段需要，
      MONO 模式下等价于普通覆盖语义。
    - 其余字段为默认 replace 语义：节点返回同名字段即覆盖旧值。

    节点返回值约定
    ~~~~~~~~~~~~~~
    Agent 节点应返回一个 **只包含它变更过的字段** 的 partial dict，
    避免误覆盖其他节点的产出。
    """

    # ---- 元数据 --------------------------------------------------------
    trace_id: str
    patient_id: str
    status: Annotated[WorkflowStatus, _pick_latest_status]
    created_at: str
    updated_at: Annotated[str, _pick_latest_updated_at]

    # ---- 原始数据 -------------------------------------------------------
    raw_data: RawDataBundle

    # ---- Specialist 输出 ------------------------------------------------
    features: Annotated[List[ClinicalFeature], operator.add]
    #: 分源精炼摘要（4 类固定 key：history / lab / exam / imaging），供前端
    #: 「分源摘要」tab 直接展示。
    #:
    #: SPLIT 模式（2026-07-17 起）：4 个 agent 各自往对应 key 写；
    #: LangGraph 在 super-step 里会调 ``_merge_narrative_dict`` 合并，
    #: 空字符串不覆盖已有非空内容，避免相互清洗。
    #: MONO 模式（老路径，回滚用）：specialist_agent 一次性写全 4 key。
    per_source_narrative: Annotated[Dict[str, str], _merge_narrative_dict]

    #: 患者背景上下文（SPLIT 模式下 history_specialist_agent 抽取，供下游
    #: lab/exam/vision agent 作交叉参考的短文本；如"39 岁男性；冠心病支架
    #: 术后；当前用药 XX"）。MONO 模式为空字符串。
    patient_context: str

    # ---- RAG 检索 -------------------------------------------------------
    rag_queries: Annotated[List[RAGQuery], operator.add]
    evidence: Annotated[List[EvidenceItem], operator.add]
    #: 只要任何一批 evidence 命中被阻断的图片/表格，本字段置 True，
    #: 报告必须插入 §2.1 定义的警告文案。
    retrieval_blocked: bool
    #: 用于 Critique 回调时叠加的额外检索标签，被 RAG Agent 消费后清空。
    pending_query_tags: List[str]

    # ---- 报告 -----------------------------------------------------------
    report_draft: Optional[SOAPReport]
    #: 记录本次会话中 LLM 出现过的 **最严重** 结构化降级级别。
    fallback_level_max: Annotated[str, _reduce_fallback_level_max]

    # ---- 反馈链 ---------------------------------------------------------
    critique_feedback: Annotated[List[CritiqueFeedback], operator.add]

    # ---- 迭代计数 -------------------------------------------------------
    scribe_iterations: int
    critique_iterations: int

    # ---- 人机协同 -------------------------------------------------------
    human_review_needed: bool
    human_review_reason: Optional[str]

    # ---- 错误 -----------------------------------------------------------
    errors: Annotated[List[ErrorLog], operator.add]


# ---------------------------------------------------------------------------
# 工厂与辅助函数
# ---------------------------------------------------------------------------
def initial_state(
    *,
    patient_id: str,
    raw_data: RawDataBundle,
    trace_id: Optional[str] = None,
) -> PatientState:
    """构造一份全新的 :class:`PatientState`，供 Orchestrator 入口使用。"""

    now_iso = _utcnow().isoformat()
    state: PatientState = {
        "trace_id": trace_id or "",
        "patient_id": patient_id,
        "status": "created",
        "created_at": now_iso,
        "updated_at": now_iso,
        "raw_data": raw_data,
        "features": [],
        "rag_queries": [],
        "evidence": [],
        "retrieval_blocked": False,
        "pending_query_tags": [],
        "report_draft": None,
        "fallback_level_max": "json",
        "critique_feedback": [],
        "scribe_iterations": 0,
        "critique_iterations": 0,
        "human_review_needed": False,
        "human_review_reason": None,
        "errors": [],
    }
    return state


# ---- 降级级别聚合 ---------------------------------------------------------
# 数值越大越严重，用于 fallback_level_max 的合并判断。
_FALLBACK_ORDER: Dict[str, int] = {
    "json": 0,
    "json_cleaned": 1,
    "regex": 2,
    "markdown": 3,
}


def escalate_fallback(current: str, incoming: str) -> str:
    """取两个降级级别中更严重的一个。未知级别按最严重处理。"""

    a = _FALLBACK_ORDER.get(current, len(_FALLBACK_ORDER))
    b = _FALLBACK_ORDER.get(incoming, len(_FALLBACK_ORDER))
    return incoming if b > a else current


# ---- 错误构造 -------------------------------------------------------------
def make_error(
    *,
    where: str,
    kind: str,
    message: str,
    severity: Severity = "warn",
    context: Optional[Dict[str, Any]] = None,
) -> ErrorLog:
    return ErrorLog(
        where=where,
        kind=kind,
        message=message,
        severity=severity,
        context=context or {},
    )


# ---- 快照（用于日志 / checkpoint 备份）-----------------------------------
def snapshot(state: PatientState, *, include_raw: bool = False) -> Dict[str, Any]:
    """把 State 转为 JSON-friendly dict，便于日志打印与外部备份。

    :param include_raw: 是否包含 ``raw_data``。默认关闭，避免日志膨胀。
    """

    def _dump(v: Any) -> Any:
        if isinstance(v, BaseModel):
            return v.model_dump(mode="json")
        if isinstance(v, list):
            return [_dump(x) for x in v]
        if isinstance(v, dict):
            return {k: _dump(x) for k, x in v.items()}
        if isinstance(v, datetime):
            return v.isoformat()
        return v

    out: Dict[str, Any] = {}
    for key, value in state.items():
        if key == "raw_data" and not include_raw:
            # 只保留原始数据的摘要信息
            raw = value if isinstance(value, RawDataBundle) else None
            out["raw_data_summary"] = (
                {
                    "patient_id": raw.patient_id,
                    "n_xml": len(raw.xml_documents),
                    "n_dicom": len(raw.dicom_series),
                    "n_ecg": len(raw.ecg_records),
                }
                if raw
                else None
            )
            continue
        out[key] = _dump(value)
    return out


__all__ = [
    # 常量与访问函数
    "get_max_scribe_reflections",
    "get_max_critique_callbacks",
    # 枚举类型别名
    "WorkflowStatus",
    "CallbackTarget",
    "Severity",
    "AbnormalityLevel",
    # 子结构
    "RawXmlDocument",
    "RawDicomSeries",
    "DicomImageAsset",
    "DicomVideoAsset",
    "DicomAiFinding",
    "RawEcgRecord",
    "EcgImageAsset",
    "EcgSignalArtifact",
    "EcgAiFinding",
    "RawDataBundle",
    "ClinicalFeature",
    "RAGQuery",
    "EvidenceItem",
    "SOAPReport",
    "DIAGNOSIS_SECTION_TITLES",
    "CritiqueFeedback",
    "ErrorLog",
    # 顶层 State
    "PatientState",
    # 工具函数
    "initial_state",
    "escalate_fallback",
    "make_error",
    "snapshot",
]
