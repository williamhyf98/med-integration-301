"""
backend.core.config
-------------------

统一环境变量加载中心。对标 ARCHITECTURE.md 第五部分基建定位与团队
核心常量清单：

.. code-block::

    LLM_API_BASE              = http://10.31.112.47:8000/v1
    LLM_MODEL_NAME            = Qwen3.5-122B-A10B-stage3-16k-ckpt212
    LLM_API_KEY               = EMPTY
    LLM_TEMPERATURE           = 0.1
    RAG_API_BASE              = http://127.0.0.1:18080
    SYSTEM_MAX_RETRIES        = 3
    MAX_REFLECTION_ITERATIONS = 2

约束
~~~~
1. 任何业务代码 **禁止** 直接 ``os.environ.get(...)``；必须通过
   ``get_settings()`` 拿到强类型 :class:`Settings`。
2. 任何常量（例如 122B 的 IP、模型名、退避秒数、反思上限）都 **禁止**
   硬编码于业务/Agent/Prompt 内；只能在此声明默认值，并允许 ``.env``
   或系统环境覆盖。
3. 本模块不感知业务，不引入 ``agents`` / ``prompts`` / ``core.state``。

命名兼容策略
~~~~~~~~~~~~
团队约定的常量名（``LLM_API_BASE`` / ``RAG_API_BASE`` /
``SYSTEM_MAX_RETRIES`` / ``MAX_REFLECTION_ITERATIONS``）与 pydantic-
settings 的 ``env_prefix`` 命名（``LLM_BASE_URL`` / ``RAG_BASE_URL`` /
``RETRY_MAX_ATTEMPTS`` / ``REFLECTION_MAX_ITERATIONS``）通过
``AliasChoices`` 同时支持。**推荐使用团队清单里的官方命名**。
"""

from __future__ import annotations

from functools import lru_cache
from typing import List, Optional

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# 通用 SettingsConfig
# ---------------------------------------------------------------------------
# 所有分组共用同一份 .env 文件；使用 env_prefix 隔离命名空间，
# 避免不同子系统的字段名相互覆盖。开启 populate_by_name 允许
# validation_alias 与字段名共存。
_ENV_FILE = ".env"
_ENV_ENCODING = "utf-8"


def _make_config(prefix: str) -> SettingsConfigDict:
    return SettingsConfigDict(
        env_prefix=prefix,
        env_file=_ENV_FILE,
        env_file_encoding=_ENV_ENCODING,
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )


# ---------------------------------------------------------------------------
# 应用运行时
# ---------------------------------------------------------------------------
class AppSettings(BaseSettings):
    """服务级配置：环境标识、监听地址、日志级别。"""

    model_config = _make_config("APP_")

    env: str = Field(default="dev", description="dev / staging / prod")
    debug: bool = Field(default=False)
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8012, ge=1, le=65535)
    log_level: str = Field(default="INFO")
    # 单次诊断请求最长挂起时间（秒），触发人机协同回调后使用。
    request_timeout_seconds: int = Field(default=300, ge=10)

    # ---- 前端 /api/diagnosis/* 相关 ----------------------------------
    #: 服务器端病例根目录（GET /api/diagnosis/cases 从中扫描 case_id）
    data_root: str = Field(
        default="data",
        description=(
            "服务器端病例根目录；每个直接子目录视为一个 case_id（含 "
            "医学影像/检查报告/检验报告/文书资料 4 类子目录）"
        ),
    )
    #: 前端上传病例落盘目录（每次上传生成一个 upload_<uuid> 子目录）
    uploads_dir: str = Field(
        default="data/uploads",
        description="POST /api/diagnosis/parse-sources 落盘目录",
    )
    #: SQLite 数据库路径（存病例元数据 + 报告）
    db_path: str = Field(
        default="data/med-mas.db",
        description="SQLite 存储路径；cases + reports 两张表",
    )
    #: 前端并发批处理默认上限（run_batch.py 与 /api/diagnosis/batch 均消费）
    max_concurrent_cases: int = Field(
        default=8,
        ge=1,
        le=64,
        description="并发跑病例的最大数量（vLLM 侧承受上限）",
    )

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, v: str) -> str:
        v = v.upper()
        if v not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"Unsupported log level: {v}")
        return v


# ---------------------------------------------------------------------------
# 122B 大模型
# ---------------------------------------------------------------------------
class LLMSettings(BaseSettings):
    """Qwen3.5-122B-A10B（vLLM 部署，OpenAI 兼容接口）。

    参见 ARCHITECTURE.md §四 与团队常量清单。
    """

    model_config = _make_config("LLM_")

    # 团队清单：LLM_API_BASE=http://10.31.112.47:8000/v1
    # 同时兼容 LLM_BASE_URL 命名（pydantic-settings env_prefix 派生）。
    base_url: str = Field(
        default="http://10.31.112.47:8000/v1",
        validation_alias=AliasChoices("LLM_API_BASE", "LLM_BASE_URL"),
        description="vLLM 接口地址（必须带 /v1 后缀）",
    )
    api_key: str = Field(
        default="EMPTY",
        validation_alias=AliasChoices("LLM_API_KEY"),
        description="vLLM 通常不校验，占位即可",
    )
    model_name: str = Field(
        default="Qwen3.5-122B-A10B-stage3-16k-ckpt212",
        validation_alias=AliasChoices("LLM_MODEL_NAME"),
        description="比赛使用 122B；后续 301 侧可切换为 G9-V-Med-9B",
    )
    temperature: float = Field(
        default=0.1,
        ge=0.0,
        le=2.0,
        validation_alias=AliasChoices("LLM_TEMPERATURE"),
        description="医疗场景要求极高确定性，锁死极低值",
    )

    # 以下为工程层参数，无团队清单约束，走 env_prefix 命名。
    # 多模态调用（12 张 PNG + 视频）单请求可达数 MB，122B-VL 推理可能超 60s；
    # 首轮 FA001 live 建议 ≥180s，vLLM 稳定后可下调。
    timeout_seconds: float = Field(default=180.0, gt=0)
    stream_read_timeout_seconds: float = Field(default=30.0, gt=0)
    top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    max_tokens: int = Field(default=4096, ge=16, le=32768)
    enable_response_format_json: bool = Field(default=True)
    # 全局并发上限：所有 LLMClient.chat*/chat_multimodal* 都受此 Semaphore 保护，
    # 避免 vision 内部 gather + 批量多病例并发时把 vLLM 打爆。默认 6 = 与
    # vLLM 侧启动的 8 并行留 2 slot buffer 应对波动。
    max_concurrent_requests: int = Field(
        default=6,
        ge=1,
        le=64,
        description="LLMClient 全局 in-flight 上限；与 vLLM 侧 max_num_seqs 挂钩",
    )


# ---------------------------------------------------------------------------
# RAG（UltraRAG）
# ---------------------------------------------------------------------------
class RAGSettings(BaseSettings):
    """MedRAS / UltraRAG 知识底座接口配置。

    参见 ARCHITECTURE.md §2.1 L2 知识与幻觉围栏、§三 RAG Query Agent。

    支持三种契约风格
    ~~~~~~~~~~~~~~~~
    med-mas 侧统一封装，同时支持团队 MedRAS 服务、UltraRAG 官方服务、
    以及自定义结构化响应：

    - **medras（默认，推荐）** —— 团队 MedRAS 服务真实契约：

      - ``POST /retrieve``
      - Request:  ``{"query": str, "top_k": int, "max_chars_per_chunk": int}``
      - Response: ``{"question", "top_k", "results": [{rank, score, chunk_id,
        doc_id, title, section_title, data_layer, evidence_grade,
        evidence_quality, evidence_ids, retrieval_blocked_by_assets, text}],
        "context"}``
      - 字段映射：``chunk_id→evidence_id``、``text→snippet``、``title→source_title``、
        ``data_layer→grade``、``retrieval_blocked_by_assets→retrieval_blocked``；
        ``evidence_ids / doc_id / section_title / rank / evidence_grade /
        evidence_quality`` 挂进 ``metadata``。

    - **ultrarag** —— UltraRAG 官方 ``retriever_deploy_search`` 契约：

      - ``POST /search``
      - Request:  ``{"query_list": [str], "top_k": int, "query_instruction": str}``
      - Response: ``{"ret_psg": [[str, str, ...], ...]}``
      - 无 evidence_id / retrieval_blocked，med-mas 侧为每条 passage 生成
        ``ur_<sha1>[:12]`` 作为 evidence_id、blocked 恒为 False。

    - **custom** —— med-mas 自定义结构化契约（``results`` dict 数组每条自带
      evidence_id / blocked / grade），字段名可通过
      ``RAG_EVIDENCE_FIELD`` / ``RAG_BLOCKED_FIELD`` 覆写。
    """

    model_config = _make_config("RAG_")

    # 总开关：关闭时跳过真实检索，以空证据继续 scribe（便于无 RAG 服务时出方案）。
    # 环境变量：RAG_ENABLED=0/false/off （默认）或 1/true/on
    enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("RAG_ENABLED", "RAG_ENABLE"),
        description="是否调用外部 RAG；False 时跳过检索并以空 evidence 继续写方案",
    )

    base_url: str = Field(
        default="http://127.0.0.1:18080",
        validation_alias=AliasChoices("RAG_API_BASE", "RAG_BASE_URL"),
        description="MedRAS/UltraRAG 接口地址（medras 默认不带 /v1）",
    )
    # medras 契约：POST /retrieve
    retrieve_path: str = Field(default="/retrieve")
    timeout_seconds: float = Field(default=30.0, gt=0)

    top_k: int = Field(default=6, ge=1, le=50)
    # medras 契约的 max_chars_per_chunk（服务端会按此上限截断每个 chunk）
    max_chars_per_chunk: int = Field(
        default=300,
        ge=32,
        le=8192,
        description="medras 契约每 chunk 文本最大字符数（服务端裁剪）",
    )

    # ---- 请求/响应契约切换 --------------------------------------------
    # medras   : 团队 MedRAS 真实契约（当前默认）
    # ultrarag : UltraRAG 官方 retriever_deploy_search 契约
    # custom   : med-mas 自定义契约（每条 evidence 有 evidence_id/blocked/grade）
    request_style: str = Field(
        default="medras",
        description="medras / ultrarag / custom — 请求体字段风格",
    )
    response_style: str = Field(
        default="auto",
        description="medras / ultrarag / custom / auto — 响应体解析风格；auto 自动探测",
    )
    # 传给 UltraRAG 的 query_instruction 前缀（可以为空）
    query_instruction: str = Field(
        default="",
        description="拼接在每条 query 前的指令前缀（UltraRAG 风格）",
    )

    # ---- 兼容旧 custom 契约的字段名（仅 response_style=custom 时生效）---
    blocked_field: str = Field(default="retrieval_blocked")
    evidence_field: str = Field(default="evidence_id")


# ---------------------------------------------------------------------------
# 重试与降级
# ---------------------------------------------------------------------------
class RetrySettings(BaseSettings):
    """指数退避重试 + 结构化输出降级参数。

    对标 ARCHITECTURE.md §2.3 与团队清单：
    ``SYSTEM_MAX_RETRIES=3``
    """

    model_config = _make_config("RETRY_")

    # 团队清单：SYSTEM_MAX_RETRIES。同时兼容 RETRY_MAX_ATTEMPTS。
    max_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias=AliasChoices("SYSTEM_MAX_RETRIES", "RETRY_MAX_ATTEMPTS"),
        description="接口请求遇到网络波动或超时时的最大重试次数",
    )

    # 每次失败后等待的秒数序列；默认锁定 1s / 3s / 7s（架构文档 §2.3）。
    backoff_delays_seconds: List[float] = Field(default_factory=lambda: [1.0, 3.0, 7.0])
    # 在退避之上增加的抖动上限（秒），缓解上游同时恢复时的雪崩。
    jitter_seconds: float = Field(default=0.5, ge=0.0)

    # JSON 解析连续失败多少次后降级到 Regex 抽取。
    max_json_parse_attempts: int = Field(default=3, ge=1, le=10)

    @field_validator("backoff_delays_seconds")
    @classmethod
    def _sorted_non_negative(cls, v: List[float]) -> List[float]:
        if any(x < 0 for x in v):
            raise ValueError("backoff_delays_seconds 不允许出现负数")
        return v

    def get_backoff(self, attempt_index: int) -> float:
        """给定 0-based 的失败次数，返回下一次等待秒数。

        若序列长度不足则复用最后一个值，保证不越界。
        """
        if not self.backoff_delays_seconds:
            return 0.0
        idx = min(attempt_index, len(self.backoff_delays_seconds) - 1)
        return self.backoff_delays_seconds[idx]


# ---------------------------------------------------------------------------
# 反思迭代
# ---------------------------------------------------------------------------
class ReflectionSettings(BaseSettings):
    """内环 / 外环反思机制配置。

    对标团队清单：``MAX_REFLECTION_ITERATIONS=2``。

    - :attr:`max_iterations` 是**统一入口**；同时支配 Scribe 内环与
      Critique 外环。
    - :attr:`max_scribe_reflections_override` 与
      :attr:`max_critique_callbacks_override` 是可选的细分覆盖，
      不设置则继承 ``max_iterations``。
    """

    model_config = _make_config("REFLECTION_")

    max_iterations: int = Field(
        default=2,
        ge=1,
        le=10,
        validation_alias=AliasChoices(
            "MAX_REFLECTION_ITERATIONS", "REFLECTION_MAX_ITERATIONS"
        ),
        description="内环/外环反思机制允许的最大循环次数，防止死循环",
    )
    max_scribe_reflections_override: Optional[int] = Field(default=None, ge=1)
    max_critique_callbacks_override: Optional[int] = Field(default=None, ge=1)

    @property
    def max_scribe_reflections(self) -> int:
        return self.max_scribe_reflections_override or self.max_iterations

    @property
    def max_critique_callbacks(self) -> int:
        return self.max_critique_callbacks_override or self.max_iterations


# ---------------------------------------------------------------------------
# DICOM 转换与视觉推理
# ---------------------------------------------------------------------------
class DicomProcessingSettings(BaseSettings):
    """DICOM → PNG/MP4 转换 + 视觉推理相关配置。

    对标 §四"数据解析层 pydicom"，同时是"多模态 LLM 输入"的入口配置。

    视频默认 **打开**（同事验证 Qwen3.5-VL 对超声 cine 视频判读效果好于
    keyframe grid）；超声多帧会同时导出 MP4 与 keyframe grid PNG，MP4 供
    vLLM 多模态判读，PNG 作为静态兜底。
    """

    model_config = _make_config("DICOM_")

    # 图片资产落盘目录；按 SOPInstanceUID 稳定命名，天然缓存
    output_dir: str = Field(
        default="data/derived/dicom",
        description="图片资产落盘根目录；每个病人一个子目录",
    )

    # 上下文预算（供 image_context_budget 使用）
    max_context_tokens: int = Field(default=131_072, ge=8192)
    reserved_text_tokens: int = Field(default=8192, ge=1024)
    reserved_output_tokens: int = Field(default=4096, ge=512)
    safety_margin_tokens: int = Field(default=4096, ge=0)

    # 超声视频/网格开关
    us_export_video: bool = Field(
        default=True,
        description=(
            "超声多帧是否导出 MP4；默认打开（同事验证 Qwen3.5-VL 对超声 cine "
            "视频判读效果好于 keyframe grid）"
        ),
    )
    us_export_grid: bool = Field(
        default=True,
        description="超声多帧是否导出 4x4 keyframe grid PNG；作为视频的静态兜底",
    )
    us_grid_cols: int = Field(default=4, ge=1, le=8)
    us_grid_rows: int = Field(default=4, ge=1, le=8)

    max_frames_per_non_us: Optional[int] = Field(
        default=None,
        description="非超声 DICOM 单文件最大帧数（None 不限）",
    )

    @field_validator("max_frames_per_non_us", mode="before")
    @classmethod
    def _empty_string_as_none(cls, v):
        """.env 中 ``DICOM_MAX_FRAMES_PER_NON_US=`` 会读到空串；
        pydantic v2 不会把 ``""`` 视为 None，需要手动兜底，避免解析失败。"""

        if isinstance(v, str) and not v.strip():
            return None
        return v

    # 视觉推理开关（第二阶段的 vision_specialist_agent）
    enable_vision_specialist: bool = Field(
        default=True,
        description="是否启用 vision_specialist_agent 节点（多模态 LLM 影像所见）",
    )
    # 多模态是否同时把视频挂到 chat_multimodal 里
    send_video_to_llm: bool = Field(
        default=True,
        description=(
            "chat_multimodal 是否发送 video_url 内容。开关分离，避免 vLLM 侧"
            "视频兼容性问题时 image 通路也被拖垮"
        ),
    )


# ---------------------------------------------------------------------------
# ECG 双模式（signal / image）
# ---------------------------------------------------------------------------
class EcgProcessingSettings(BaseSettings):
    """ECG XML → signal 数字摘要 / 12-lead PNG 图片 的双模式配置。

    组长要求：同时试 **原始信号数字** 与 **心电图片** 两种给 122B 的
    输入形式，方便对比。因此本模块允许 signal / image / both 三种渲染模式：

    - ``signal`` —— 仅解析 XML 生成 :class:`EcgSignalArtifact`
      （供 specialist_agent 通过文本喂给 122B）
    - ``image``  —— 仅渲染 :class:`EcgImageAsset` PNG
      （供 vision_specialist_agent 通过多模态调用喂给 122B）
    - ``both``   —— 两个都生成（默认；两条通路并行，方便 A/B 消融）

    完整 mV 波形不会进 State（12 导联 × 5000 点太大）；signal 模式只在
    :attr:`EcgSignalArtifact.samples_preview_mv` 保留每导联前 N 个样点做
    形态感知（N 由 :attr:`signal_samples_per_lead_preview` 控制）。
    """

    model_config = _make_config("ECG_")

    output_dir: str = Field(
        default="data/derived/ecg",
        description="ECG PNG 落盘根目录；每病人一个子目录",
    )
    render_mode: str = Field(
        default="both",
        description="signal / image / both — 双模式开关",
    )
    signal_samples_per_lead_preview: int = Field(
        default=200,
        ge=0,
        le=5000,
        description=(
            "signal 模式给 122B 的每导联抽样点数；0 表示不下发波形样点，"
            "只给统计摘要"
        ),
    )
    # 波形渲染约定（覆盖 backend.parsers.ecg 默认值）
    render_px_per_mm: int = Field(default=4, ge=2, le=8)
    render_speed_mm_per_s: float = Field(default=25.0, gt=0)
    render_gain_mm_per_mv: float = Field(default=10.0, gt=0)
    render_segment_seconds: float = Field(default=2.5, gt=0)


# ---------------------------------------------------------------------------
# WSI（Whole-Slide Image：SVS / NDPI 病理全切片）
# ---------------------------------------------------------------------------
class WsiProcessingSettings(BaseSettings):
    """SVS/NDPI → PNG 缩略图 + metadata 的配置。

    与 :class:`DicomProcessingSettings` 结构对齐，供 :mod:`backend.parsers.wsi_parser`
    的 ``convert_wsi_bundle`` 消费；产物落到 ``output_dir/<patient_id>/wsi_src_<sha1>/``。

    关键约束
    ~~~~~~~~
    - WSI 单文件常 500 MB - 数 GB；**永远不导原分辨率** —— 只保留 thumbnail
      与各 pyramid level 的 <=1024px 缩略图（同事验证足够 VLM 判读整体形态）
    - openslide 用 Python wheel 版本（openslide-bin），无系统级依赖
    """

    model_config = _make_config("WSI_")

    output_dir: str = Field(
        default="data/derived/wsi",
        description="WSI 缩略图落盘根目录；每病人一个子目录",
    )
    thumbnail_max_size: int = Field(
        default=2048, ge=256, le=4096,
        description="整张切片总览 thumbnail 的最大边长像素",
    )
    level_thumbnail_max_size: int = Field(
        default=1024, ge=256, le=4096,
        description="每 pyramid level 缩略图的最大边长像素",
    )
    export_level_thumbnails: bool = Field(
        default=True,
        description="是否为每个 pyramid level 导一张缩略图（False 时只导总览 thumbnail）",
    )
    export_associated_images: bool = Field(
        default=True,
        description="是否导出 WSI 自带的 label/macro 附属图（供 VLM 参考）",
    )


# ---------------------------------------------------------------------------
# 状态持久化
# ---------------------------------------------------------------------------
class StorageSettings(BaseSettings):
    """Redis / PostgreSQL 用于 LangGraph checkpoint 与挂起回调。

    对标 ARCHITECTURE.md §四 后端服务：Redis / PostgreSQL。
    """

    model_config = _make_config("STORAGE_")

    redis_url: str = Field(default="redis://127.0.0.1:6379/0")
    postgres_dsn: Optional[str] = Field(default=None)
    # checkpoint 过期时间（秒）；默认 3 天，覆盖典型病例挂起周期。
    checkpoint_ttl_seconds: int = Field(default=60 * 60 * 24 * 3, ge=60)


# ---------------------------------------------------------------------------
# 聚合入口
# ---------------------------------------------------------------------------
class Settings:
    """所有分组配置的聚合根。业务代码请通过 :func:`get_settings` 获取。"""

    __slots__ = ("app", "llm", "rag", "retry", "reflection", "storage", "dicom", "ecg", "wsi")

    def __init__(self) -> None:
        self.app: AppSettings = AppSettings()
        self.llm: LLMSettings = LLMSettings()
        self.rag: RAGSettings = RAGSettings()
        self.retry: RetrySettings = RetrySettings()
        self.reflection: ReflectionSettings = ReflectionSettings()
        self.storage: StorageSettings = StorageSettings()
        self.dicom: DicomProcessingSettings = DicomProcessingSettings()
        self.ecg: EcgProcessingSettings = EcgProcessingSettings()
        self.wsi: WsiProcessingSettings = WsiProcessingSettings()

    def to_safe_dict(self) -> dict:
        """输出用于日志/健康检查的脱敏字典（隐藏 api_key、DSN 中的口令）。"""

        def _mask(value: Optional[str]) -> Optional[str]:
            if not value:
                return value
            if len(value) <= 4:
                return "***"
            return value[:2] + "***" + value[-2:]

        return {
            "app": self.app.model_dump(),
            "llm": {**self.llm.model_dump(), "api_key": _mask(self.llm.api_key)},
            "rag": self.rag.model_dump(),
            "retry": self.retry.model_dump(),
            "reflection": {
                "max_iterations": self.reflection.max_iterations,
                "max_scribe_reflections": self.reflection.max_scribe_reflections,
                "max_critique_callbacks": self.reflection.max_critique_callbacks,
            },
            "storage": {
                **self.storage.model_dump(),
                "postgres_dsn": _mask(self.storage.postgres_dsn),
            },
            "dicom": self.dicom.model_dump(),
            "ecg": self.ecg.model_dump(),
            "wsi": self.wsi.model_dump(),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程级单例。测试中可通过 ``get_settings.cache_clear()`` 重置。"""

    return Settings()


__all__ = [
    "AppSettings",
    "LLMSettings",
    "RAGSettings",
    "RetrySettings",
    "ReflectionSettings",
    "StorageSettings",
    "DicomProcessingSettings",
    "EcgProcessingSettings",
    "WsiProcessingSettings",
    "Settings",
    "get_settings",
]
