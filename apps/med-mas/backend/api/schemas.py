"""
backend.api.schemas
-------------------

FastAPI 上下游数据契约。对标 ARCHITECTURE.md §五：

    "对接上下游的数据格式定义"

设计约束
~~~~~~~~
1. **对外契约独立**：本文件不 re-export :mod:`backend.core.state` 中的
   ``PatientState``。State 是内部数据结构，对外暴露的字段应经过精心
   遴选与脱敏（例如不返回 raw_data 明细）。
2. **强校验**：所有请求 body 走 pydantic v2，缺失关键字段直接 422。
3. **明文警告一等公民**：``ReportPayload.warnings`` 与
   ``human_review`` 是前端必展示信息，字段名固定。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.core.state import RawDataBundle

# ---------------------------------------------------------------------------
# 请求
# ---------------------------------------------------------------------------
class DiagnoseRequest(BaseModel):
    """POST /v1/diagnose 请求体。

    调用方需自行完成 XML / DICOM / ECG 的解析（由 parsers 层复用），
    以 :class:`RawDataBundle` 结构上传。
    """

    model_config = ConfigDict(extra="forbid")

    patient_id: str = Field(min_length=1)
    raw_bundle: RawDataBundle
    #: 可选的调用方追踪号。缺省时由服务端生成；始终以服务端最终值为准。
    client_trace_id: Optional[str] = Field(default=None)
    #: 采样参数覆盖（谨慎使用；生产环境应交由服务端配置）
    temperature_override: Optional[float] = Field(default=None, ge=0.0, le=2.0)


class HumanReviewDecision(BaseModel):
    """POST /v1/diagnose/{trace_id}/resume 请求体。"""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "modify"]
    #: 主治医生留言，写入终态审计。
    reviewer_id: str = Field(min_length=1)
    notes: str = Field(default="")
    #: decision == "modify" 时可选：以此内容覆盖 report_draft 后完成会话。
    override_report: Optional["ReportPayload"] = None


# ---------------------------------------------------------------------------
# 响应
# ---------------------------------------------------------------------------
class EvidencePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    source_title: str
    grade: Optional[str] = None
    retrieval_blocked: bool = False
    blocked_reason: Optional[str] = None
    score: Optional[float] = None
    snippet: str = ""


class FeaturePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    specialty: str
    source: str
    name: str
    value: Optional[str] = None
    unit: Optional[str] = None
    reference_range: Optional[str] = None
    abnormality: str
    severity: Optional[str] = None
    evidence_anchor: Optional[str] = None


class ReportPayload(BaseModel):
    """诊疗报告对外表示。

    2026-07 契约切换：**新字段** ``report_md`` + ``sections_md`` 是主载荷，
    对齐启元实验室 9 段固定小标题 + Markdown 三级标题。前端应优先渲染
    这两个字段。旧的 SOAP 四段字段保留供老前端兼容，由 Scribe 从
    sections_md 映射填充；未使用时可能为空字符串。
    """

    model_config = ConfigDict(extra="forbid")

    # 旧 SOAP 4 段（向前兼容；可能为空）
    subjective: str = ""
    objective: str = ""
    assessment: str = ""
    plan: str = ""

    # 新 9 段 Markdown 报告（主载荷）
    report_md: str = Field(
        default="",
        description="完整 Markdown 报告，含 9 段三级标题",
    )
    sections_md: Dict[str, str] = Field(
        default_factory=dict,
        description=(
            "按 9 段小标题拆好的字典（key=病例综合摘要/主要问题列表/...）;"
            "缺资料段落值为『暂不足以判断』"
        ),
    )

    citations: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    #: 生成时的 LLM 结构化降级级别：json / json_cleaned / regex / markdown
    fallback_level: str = "json"


class CritiqueFeedbackPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    critique_iteration: int
    passed: bool
    severity: str
    issues: List[str] = Field(default_factory=list)
    guidance: str = ""
    reroute_to: Optional[str] = None
    add_tags: List[str] = Field(default_factory=list)
    invalid_citations: List[str] = Field(default_factory=list)
    triggers_human_review: bool = False


class ErrorLogPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    where: str
    kind: str
    message: str
    severity: str
    at: datetime


class HumanReviewInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    needed: bool
    reason: Optional[str] = None
    #: 若需要人工介入，前端应引导医生走 resume 接口。
    resume_endpoint: Optional[str] = None


class ImagingReferencePayload(BaseModel):
    """一份 DICOM series 的 AI 影像所见对外表示（供前端展示 + 医生溯源）。"""

    model_config = ConfigDict(extra="forbid")

    series_id: str
    modality: str
    body_part: Optional[str] = None
    series_description: Optional[str] = None
    #: VisionSpecialist 生成的 finding_id（与 SOAP citations 里的 id 相同）
    finding_id: Optional[str] = None
    narrative: Optional[str] = None
    quantitative: List[Dict[str, Any]] = Field(default_factory=list)
    detected_findings: List[Dict[str, Any]] = Field(default_factory=list)
    consistency_with_xml_report: Optional[str] = None
    retrieval_blocked: bool = False
    #: 前端可用于展示原始影像的 URL 列表（当前是本地 path，等后续接影像存储再改）
    image_paths: List[str] = Field(default_factory=list)


class EcgReferencePayload(BaseModel):
    """一条 ECG 记录的 AI 判读对外表示（结构与 :class:`ImagingReferencePayload`
    对称，专门针对心电图 signal / image 双模式产物）。"""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    #: 走 ``ecg_<12hex>`` 命名空间；与 SOAP citations 里的 id 相同
    finding_id: Optional[str] = None
    narrative: Optional[str] = None
    #: 常见 metric: heart_rate_bpm / PR_ms / QRS_ms / QT_ms / QTc_ms / axis_degree
    quantitative: List[Dict[str, Any]] = Field(default_factory=list)
    #: 常见 category: rhythm_abnormality / ST_elevation / ST_depression /
    #: T_wave_inversion / conduction_block / chamber_hypertrophy / arrhythmia
    detected_findings: List[Dict[str, Any]] = Field(default_factory=list)
    consistency_with_xml_report: Optional[str] = None
    retrieval_blocked: bool = False
    #: image 模式产物：12-lead PNG 本地路径（供前端展示）
    image_paths: List[str] = Field(default_factory=list)
    #: signal 模式指标：导联数 / 采样率 / 时长（供 UI 显示"心电基本信息"卡片）
    lead_count: Optional[int] = None
    sampling_frequency_hz: Optional[float] = None
    duration_seconds: Optional[float] = None


class DiagnoseResponse(BaseModel):
    """POST /v1/diagnose 与 GET /v1/diagnose/{trace_id} 的响应体。"""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    patient_id: str
    status: str
    report: Optional[ReportPayload] = None

    #: 会话中出现过的最严重 LLM 降级级别，供前端 UI 显示"数据可信度徽章"。
    fallback_level_max: str = "json"

    #: L2 围栏钩子：是否命中被阻断的证据。
    retrieval_blocked: bool = False

    features: List[FeaturePayload] = Field(default_factory=list)
    evidence: List[EvidencePayload] = Field(default_factory=list)
    critique_feedback: List[CritiqueFeedbackPayload] = Field(default_factory=list)
    errors: List[ErrorLogPayload] = Field(default_factory=list)
    imaging_references: List[ImagingReferencePayload] = Field(default_factory=list)
    ecg_references: List[EcgReferencePayload] = Field(default_factory=list)

    scribe_iterations: int = 0
    critique_iterations: int = 0

    human_review: HumanReviewInfo


class StreamEnvelope(BaseModel):
    """SSE 流式事件的通用载荷。

    与 ``sse-starlette`` 配合时，字段 ``event`` 映射到 SSE 的 event 名，
    ``data`` 会做 JSON 序列化。
    """

    model_config = ConfigDict(extra="forbid")

    event: Literal[
        "workflow.begin",
        "node.begin",
        "node.done",
        "critique.feedback",
        "report.partial",
        "report.final",
        "human_review",
        "workflow.done",
        "error",
        "heartbeat",
    ]
    trace_id: str
    payload: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------
class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded", "unavailable"]
    version: str
    checkpointer_backend: str
    persistent: bool
    llm_endpoint: str
    rag_endpoint: str
    rag_enabled: bool = False
    llm_model: str


# ---------------------------------------------------------------------------
# /api/diagnosis/* payloads —— 对齐组长前端 DiagnosisWorkspace.jsx 契约
# ---------------------------------------------------------------------------
# 契约来源：/local_data/medical/models/G9-V-Med-Demo/serve_vllm.py 中 6 个
# @app.get|post("/diagnosis/*") 端点的实际返回结构。
class DiagnosisSourceItem(BaseModel):
    """左侧"多源资料"列表中的一项。

    - server 病例：由 backend/api/diagnosis_service 扫描目录生成
    - upload 病例：由 POST /api/diagnosis/parse-sources 生成
    """

    model_config = ConfigDict(extra="allow")  # 允许后续字段扩展

    id: str
    type: str  # medical_record / exam_report / lab_report / medical_image / other
    filename: str
    status: str = "parsed"  # uploaded / parsing / parsed / failed / excluded
    included: bool = True
    rel: Optional[str] = None  # 相对 case_dir 的路径，供 source-view 用
    view_kind: Optional[str] = None  # text / image_series / raw / image
    degraded: Optional[str] = None  # 降级说明（DICOM 未解析像素等）
    files: Optional[List[Dict[str, Any]]] = None  # image_series 时的 DICOM 文件列表


class DiagnosisSourceSummary(BaseModel):
    """左侧"资料摘要"卡片内容。"""

    model_config = ConfigDict(extra="allow")

    source_id: str
    source_type: str
    label: str
    summary: str = ""
    key_findings: List[str] = Field(default_factory=list)
    uncertainties: List[str] = Field(default_factory=list)
    confidence: str = "medium"  # low / medium / high


class DiagnosisCaseBrief(BaseModel):
    """GET /api/diagnosis/cases 列表元素。"""

    model_config = ConfigDict(extra="allow")

    case_id: str
    title: Optional[str] = None
    source_type: str = "server"  # server / upload
    categories: List[str] = Field(default_factory=list)
    file_count: int = 0
    has_report: bool = False
    report_status: Optional[str] = None  # done / needs_human / failed
    updated_at: Optional[str] = None


class DiagnosisCaseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base: str = Field(description="数据根目录（APP_DATA_ROOT）")
    cases: List[DiagnosisCaseBrief] = Field(default_factory=list)


class DiagnosisSampleCaseResponse(BaseModel):
    """GET /api/diagnosis/sample-case 返回。"""

    model_config = ConfigDict(extra="allow")

    case_id: str
    title: str
    chief_complaint: str = ""
    sources: List[DiagnosisSourceItem] = Field(default_factory=list)
    summaries: List[DiagnosisSourceSummary] = Field(default_factory=list)


class DiagnosisParseSourcesResponse(BaseModel):
    """POST /api/diagnosis/parse-sources 返回。前端根据 case_id 做后续
    generate-plan 调用。"""

    model_config = ConfigDict(extra="allow")

    case_id: str  # 新生成的 upload_<uuid>
    sources: List[DiagnosisSourceItem] = Field(default_factory=list)
    summaries: List[DiagnosisSourceSummary] = Field(default_factory=list)
    #: 非空时前端应弹提示（例如 sources 为空，或目录结构异常）
    warning: Optional[str] = None


class DiagnosisRagEvidence(BaseModel):
    """generate-plan 返回中的一条检索证据。"""

    model_config = ConfigDict(extra="allow")

    index: int
    title: str
    snippet: str = ""
    score: Optional[float] = None
    used_in_plan: bool = True
    #: 内部真 id（mr_/ur_/img_/ecg_ 前缀），供前端做溯源锚点
    evidence_id: Optional[str] = None
    grade: Optional[str] = None
    retrieval_blocked: bool = False


class DiagnosisGeneratePlanResponse(BaseModel):
    """POST /api/diagnosis/generate-plan 返回。

    - ``plan_markdown``：完整 9 段 Markdown 报告（对齐前端已有 parsePlanSections）
    - ``rag_evidence``：编号候选清单（含 RAG chunk + AI findings）
    - ``sections_md``：已按 9 段小标题拆好的字典，前端可直接卡片渲染
    - ``human_review_needed`` / ``status``：让前端展示"需人工复核"蓝牌
    """

    model_config = ConfigDict(extra="allow")

    case_id: str
    status: str  # done / needs_human / failed
    plan_markdown: str
    sections_md: Dict[str, str] = Field(default_factory=dict)
    rag_evidence: List[DiagnosisRagEvidence] = Field(default_factory=list)
    citations: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    imaging_references: List[ImagingReferencePayload] = Field(default_factory=list)
    ecg_references: List[EcgReferencePayload] = Field(default_factory=list)
    fallback_level: str = "json"
    scribe_iterations: int = 0
    critique_iterations: int = 0
    human_review_needed: bool = False
    human_review_reason: Optional[str] = None
    duration_ms: int = 0
    generated_at: str


# ---------------------------------------------------------------------------
# 批处理接口 payloads
# ---------------------------------------------------------------------------
class DiagnosisBatchRequest(BaseModel):
    """POST /api/diagnosis/batch —— 批量跑一组 case_id。"""

    model_config = ConfigDict(extra="forbid")

    case_ids: List[str] = Field(min_length=1, max_length=128)
    concurrency: Optional[int] = Field(default=None, ge=1, le=64)


class DiagnosisBatchItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    case_id: str
    status: str  # done / needs_human / failed
    duration_ms: int = 0
    error: Optional[str] = None


class DiagnosisBatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    concurrency: int
    total_duration_ms: int
    items: List[DiagnosisBatchItem] = Field(default_factory=list)


# 解析 forward reference（HumanReviewDecision -> ReportPayload）
HumanReviewDecision.model_rebuild()


__all__ = [
    "DiagnoseRequest",
    "DiagnoseResponse",
    "HumanReviewDecision",
    "HumanReviewInfo",
    "ReportPayload",
    "FeaturePayload",
    "EvidencePayload",
    "CritiqueFeedbackPayload",
    "ErrorLogPayload",
    "StreamEnvelope",
    "HealthResponse",
    "ImagingReferencePayload",
    "EcgReferencePayload",
    # /api/diagnosis/* payloads
    "DiagnosisSourceItem",
    "DiagnosisSourceSummary",
    "DiagnosisCaseBrief",
    "DiagnosisCaseListResponse",
    "DiagnosisSampleCaseResponse",
    "DiagnosisParseSourcesResponse",
    "DiagnosisRagEvidence",
    "DiagnosisGeneratePlanResponse",
    "DiagnosisBatchRequest",
    "DiagnosisBatchItem",
    "DiagnosisBatchResponse",
]
