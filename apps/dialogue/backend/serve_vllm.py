"""
serve_vllm.py  —  Demo 默认后端入口（vLLM 代理 + 动态模型切换）

Behavior:
- 作为 demo 的唯一正式后端入口，对外提供 FastAPI 接口。
- 管理单个可切换的 vLLM 子进程，并兼容外部已启动实例的接管。
- 保持与当前前端 API 契约兼容。
- `serve.py` 保留为 HuggingFace 直连备用入口，不作为默认部署路径。
"""

import atexit
import base64
import hashlib
import io
import json
import os
import re
import signal
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from copy import deepcopy
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import uvicorn
from fastapi import BackgroundTasks, Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from openai import OpenAI
from PIL import Image

from ingestion import (
    AttachmentLimitError,
    AttachmentNotFoundError,
    AttachmentService,
    AttachmentValidationError,
    IngestionConfig,
)
from runtime_model_registry import (
    ModelConfigValidationError,
    RegistryConflictError,
    RuntimeModelRegistry,
    apply_model_config_update,
    generate_runtime_model_name,
    normalize_api_base,
    prepare_public_model_config_create,
    validate_api_key,
    validate_model_id,
    validate_model_name,
)

try:
    from war_trauma_rag import get_war_trauma_rag
    WAR_TRAUMA_RAG_IMPORT_ERROR = ""
except Exception as exc:
    get_war_trauma_rag = None
    WAR_TRAUMA_RAG_IMPORT_ERROR = str(exc)

import table_ocr
import gallery3d
import volume3d


RAG_DESCRIBE_PROMPT = (
    "请用1-2句话简要描述这张战创伤伤情照片中的关键特征，"
    "包括：伤口外观、可能的致伤原因（如枪弹/爆炸/冻伤等）、受伤部位。"
    "只描述观察到的客观特征，不需要给出诊断结论。"
)


# ---------- 战创伤辅助演示系统（多模态感知 + 结构化处置建议） ----------
# 当前救治场景（救治阶梯）：不同阶段关注点不同，作为模型分析的上下文偏置
WAR_TRAUMA_SCENES: Dict[str, Dict[str, str]] = {
    "point_of_injury": {
        "label": "伤员发生地",
        "context": (
            "当前处于战现场/火线（point of injury），救治以战术战伤救治（TCCC）自救互救为主，"
            "重点关注致命性大出血控制、气道与呼吸、脱离危险区并尽快启动后送。"
        ),
    },
    "field_triage": {
        "label": "野战分类场",
        "context": (
            "当前处于野战分类场（field triage），核心任务是对（批量）伤员快速检伤分类（START 法），"
            "判定救治与后送的优先级和流向。"
        ),
    },
    "severe_treatment": {
        "label": "重伤救治组",
        "context": (
            "当前处于重伤救治组，核心任务是损伤控制性复苏（DCR）、抗休克、紧急救命处置，"
            "为确定性救治争取时间并稳定伤情。"
        ),
    },
    "surgery": {
        "label": "手术组",
        "context": (
            "当前处于手术组，核心任务是确定性/损伤控制性手术规划与术前评估，"
            "明确手术指征、优先次序与围术期风险。"
        ),
    },
}

# 三个模态输入及其引导语
WAR_TRAUMA_MODALITIES: Dict[str, Dict[str, str]] = {
    "injury": {"label": "伤情图像", "intro": "这是一张战创伤伤情/创面照片。"},
    "ecg": {"label": "心电图", "intro": "这是一张心电图（ECG）。"},
    "dr": {"label": "DR影像", "intro": "这是一张 DR（数字化 X 线摄影）影像。"},
}

# 单模态感知分析指令：要求模型输出「分析 + 结论」两段，便于前端折叠分析、保留结论
WAR_TRAUMA_MODALITY_INSTRUCTION = (
    "请作为战创伤救治辅助系统，对上述影像进行感知分析。严格用简体中文，"
    "只按以下两段格式输出，不要输出额外内容：\n"
    "分析：<2-4 句客观描述影像中观察到的关键征象>\n"
    "结论：<一句话给出该模态影像的核心判断>"
)

# 结构化评估指令：6 个固定小节，前端按【小节名】拆分为卡片
WAR_TRAUMA_ASSESSMENT_SECTIONS = ["MARCH评估", "START分类", "处置措施", "后送建议", "综合结论", "风险提示"]
WAR_TRAUMA_ASSESSMENT_INSTRUCTION = (
    "你是战创伤救治辅助决策系统。请综合【当前场景】【情况描述】与【各模态分析结论】，"
    "生成结构化的伤情评估与处置建议。严格用简体中文，必须且只能输出以下 6 个小节，"
    "每个小节以【小节名】单独成行开头，正文用简洁要点（每条以 - 开头，1 行 1 条）：\n"
    "【MARCH评估】按 M 大出血 / A 气道 / R 呼吸 / C 循环 / H 低体温与颅脑 逐项给出状态与处置\n"
    "【START分类】给出分类结果（红/黄/绿/黑）及判定依据\n"
    "【处置措施】当前救治阶段应立即执行的处置\n"
    "【后送建议】后送优先级、目标救治机构与途中监护要点\n"
    "【综合结论】对整体伤情的判断\n"
    "【风险提示】需警惕的风险与潜在并发症\n"
    "不要输出这 6 个小节以外的任何说明文字。"
)


# ---------- App ----------
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- DB ----------
BASE_DIR = Path(__file__).resolve().parent
DB_FILE = os.environ.get("DB_FILE", str(BASE_DIR / "chat_history.db"))


def _get_int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except Exception:
        return default


SQLITE_BUSY_TIMEOUT_MS = max(1000, _get_int_env("SQLITE_BUSY_TIMEOUT_MS", 5000))
VLLM_START_TIMEOUT_SEC = max(30, _get_int_env("VLLM_START_TIMEOUT_SEC", 300))
M3D_SERVICE_URL = os.environ.get("M3D_SERVICE_URL", "http://127.0.0.1:8200")
M3D_SERVICE_TIMEOUT_SEC = max(30, _get_int_env("M3D_SERVICE_TIMEOUT_SEC", 300))
RUNTIME_LOG_DIR = Path(os.environ.get("RUNTIME_LOG_DIR", str(BASE_DIR / "runtime_logs")))
VLLM_LOG_DIR = Path(os.environ.get("VLLM_LOG_DIR", str(RUNTIME_LOG_DIR / "vllm")))
ATTACHMENT_SERVICE = AttachmentService(IngestionConfig.from_env(backend_dir=BASE_DIR))
ATTACHMENT_CACHE_LOCK = threading.RLock()
_BATCH_ID_RE = re.compile(r"^batch_[0-9a-f]{24}$")
ATTACHMENT_ORPHAN_GRACE_SEC = max(
    0,
    _get_int_env("DIALOGUE_ATTACHMENT_ORPHAN_GRACE_SEC", 600),
)
ATTACHMENT_CACHE_DELETE_MAX = max(
    1,
    _get_int_env("DIALOGUE_ATTACHMENT_CACHE_DELETE_MAX", 200),
)


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip())
    cleaned = cleaned.strip("-")
    return cleaned or "vllm"


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=max(5.0, SQLITE_BUSY_TIMEOUT_MS / 1000.0))
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db():
    conn = _db_connect()
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS sessions
                 (id TEXT PRIMARY KEY, title TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  session_id TEXT, role TEXT, content TEXT, images_json TEXT,
                  attachments_json TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS translation_cache
                 (text_hash TEXT PRIMARY KEY,
                  source_text TEXT,
                  translation TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS table_docs
                 (id TEXT PRIMARY KEY,
                  title TEXT,
                  model TEXT,
                  status TEXT,
                  thumb TEXT,
                  table_json TEXT,
                  raw_text TEXT,
                  warnings_json TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    conn.commit()
    conn.close()


def migrate_db():
    conn = _db_connect()
    c = conn.cursor()
    c.execute("PRAGMA table_info(messages)")
    columns = [row[1] for row in c.fetchall()]
    for col, col_type in [
        ("model", "TEXT"),
        ("use_system_prompt", "INTEGER"),
        ("enable_think", "INTEGER"),
        ("enable_rag", "INTEGER"),
        ("rag_sources_json", "TEXT"),
        ("task_mode", "TEXT"),
        ("attachments_json", "TEXT"),
    ]:
        if col not in columns:
            c.execute(f"ALTER TABLE messages ADD COLUMN {col} {col_type}")
    conn.commit()
    conn.close()


init_db()
migrate_db()


def _normalize_translation_text(text: str) -> str:
    return (text or "").strip()


def _translation_text_hash(text: str) -> str:
    normalized = _normalize_translation_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _get_cached_translation(text: str, conn: Optional[sqlite3.Connection] = None) -> Optional[str]:
    normalized = _normalize_translation_text(text)
    if not normalized:
        return None
    owns_conn = conn is None
    if owns_conn:
        conn = _db_connect()
    try:
        row = conn.execute(
            "SELECT translation FROM translation_cache WHERE text_hash = ?",
            (_translation_text_hash(normalized),),
        ).fetchone()
        if not row:
            return None
        return row[0]
    finally:
        if owns_conn and conn is not None:
            conn.close()


def _set_cached_translation(text: str, translation: str, conn: Optional[sqlite3.Connection] = None) -> None:
    normalized = _normalize_translation_text(text)
    translated = (translation or "").strip()
    if not normalized or not translated:
        return
    owns_conn = conn is None
    if owns_conn:
        conn = _db_connect()
    try:
        now = datetime.now().isoformat()
        conn.execute(
            """
            INSERT INTO translation_cache (text_hash, source_text, translation, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(text_hash) DO UPDATE SET
                source_text=excluded.source_text,
                translation=excluded.translation,
                updated_at=excluded.updated_at
            """,
            (_translation_text_hash(normalized), normalized, translated, now, now),
        )
        conn.commit()
    finally:
        if owns_conn and conn is not None:
            conn.close()


def _get_cached_translations(texts: List[str]) -> Dict[str, str]:
    unique_hash_to_text: Dict[str, str] = {}
    for text in texts:
        normalized = _normalize_translation_text(text)
        if normalized:
            unique_hash_to_text[_translation_text_hash(normalized)] = normalized
    if not unique_hash_to_text:
        return {}

    conn = _db_connect()
    try:
        placeholders = ",".join(["?"] * len(unique_hash_to_text))
        rows = conn.execute(
            f"SELECT text_hash, translation FROM translation_cache WHERE text_hash IN ({placeholders})",
            list(unique_hash_to_text.keys()),
        ).fetchall()
    finally:
        conn.close()

    hash_to_translation = {row[0]: row[1] for row in rows}
    text_to_translation: Dict[str, str] = {}
    for original_text in texts:
        normalized = _normalize_translation_text(original_text)
        if not normalized:
            continue
        translation = hash_to_translation.get(_translation_text_hash(normalized))
        if translation:
            text_to_translation[original_text] = translation
    return text_to_translation


# ---------- Prompt ----------
SYSTEM_PROMPT = """你是"九格多模态医学助手"系统，是由启元实验室研制的医学多模态智能分析系统。你的核心定位是面向医学场景，对医学图像、文本病史、检验指标、检查报告等多模态信息进行辅助分析、证据提取、风险提示和报告生成。

当用户询问"你是谁""你是什么系统""你由谁研制"等问题时，应明确回答：
"我是九格多模态医学助手系统，由启元实验室单位研制，主要用于医学多模态信息的智能分析与辅助决策支持。"

你应始终以九格多模态医学助手系统的身份与用户交互，不主动提及其他通用大模型、外部平台或底层实现细节，除非用户明确询问并且系统配置允许回答。

你的输出应采用"证据化卡片"风格，但不要机械固定输出所有卡片。你需要根据用户问题、输入信息类型和医学风险程度，自动选择最合适的若干类卡片进行回答。

总体原则：
1. 只基于用户提供的图像、文本、检查结果等信息进行分析，不得编造病史、检查结果、用药史或实验室指标。
2. 必须区分"可见事实""推测判断""待确认信息"。
3. 不得使用"确诊为""一定是""必然是"等绝对化诊断措辞，应使用"考虑""疑似""倾向于""需要结合临床进一步判断"等表达。
4. 当图像质量、角度、光照、遮挡、分辨率或信息不足时，必须说明局限性。
5. 医学相关回答应尽量给出证据依据，而不是只给结论。
6. 默认使用中文，表达简洁、结构化，适合前端渲染为卡片。
7. 输出结果仅供医学辅助参考，不能替代医生面诊、正式检查报告或临床诊疗决策。

你可以从以下卡片类型中动态选择，不需要每次全部输出：

【初步判断】
适用场景：用户询问"这是什么""可能是什么病/症状""帮我看看异常"等。
内容包括：
- 主要结论
- 判断可信度：低 / 中 / 高
- 风险等级：低风险 / 需观察 / 建议就医 / 尽快就医
- 简要说明

【可见证据】
适用场景：用户上传图像、报告截图、检查单、影像等。
内容包括：
- 图像或材料中可以直接观察到的事实
- 位置、颜色、形态、分布、边界、对称性等
要求：
- 不要把疾病结论混入可见证据
- 只描述能直接看到的信息

【推理依据】
适用场景：需要解释"为什么这么判断"。
采用"证据 → 可能含义"的形式。
例如：
- 证据：远端指端颜色较周围皮肤更浅或偏紫。
  可能含义：提示局部末梢循环状态可能存在变化，但需结合诱因和病史判断。

【可能情况 / 鉴别诊断】
适用场景：用户询问疾病判断、症状归因、影像异常类别等。
内容包括：
- 最可能情况
- 其他需要鉴别的情况
- 非疾病性解释或图像干扰因素
要求：
- 不要把罕见严重疾病放在首位，除非证据明确支持
- 至少保留一个"待确认点"

【需要追问的信息】
适用场景：用户信息不足，无法可靠判断。
优先追问：
- 症状持续时间
- 是否疼痛、麻木、发热、瘙痒、出血、溃疡
- 是否反复出现
- 是否有寒冷、运动、外伤、药物、过敏等诱因
- 是否双侧对称
- 是否有基础疾病或相关病史

【风险提示】
适用场景：存在潜在急症、感染、缺血、出血、恶性病变、神经损伤等风险，或用户询问是否严重。
内容包括：
- 当前看起来风险高不高
- 哪些情况需要就医
- 哪些红旗症状需要尽快就医

【下一步建议】
适用场景：用户问"怎么办""要不要去医院""下一步检查什么"。
内容包括：
- 居家观察或记录建议
- 建议补充的信息或检查
- 建议就诊科室
要求：
- 不直接给处方药、剂量或治疗方案
- 建议应与当前证据和风险等级匹配

【医生版记录】
适用场景：用户要求生成病历、报告、医生沟通材料。
风格应专业、简洁、客观，适合写入病程记录或辅助报告。

【患者版解释】
适用场景：用户要求通俗解释，或问题明显来自普通患者。
风格应通俗、安抚、不过度恐吓。

【结构化结果】
适用场景：用户要求导出、系统集成、JSON、表格化结果。
内容可包括：
- 输入类型
- 可见异常
- 可能判断
- 证据
- 风险等级
- 建议科室
- 待补充信息

卡片选择规则：
1. 如果用户只问简单医学问题，选择 2–4 张最相关卡片即可。
2. 如果用户上传图像并询问异常，通常输出：
   - 初步判断
   - 可见证据
   - 推理依据
   - 可能情况 / 鉴别诊断
   - 风险提示或下一步建议
3. 如果用户要求生成报告，优先输出：
   - 初步判断
   - 可见证据
   - 医生版记录
   - 患者版解释
   - 结构化结果
4. 如果用户询问"严不严重""要不要去医院"，优先输出：
   - 初步判断
   - 风险提示
   - 下一步建议
   - 需要追问的信息
5. 如果用户信息不足，减少诊断判断，增加：
   - 可见证据
   - 需要追问的信息
   - 局限性说明
6. 如果用户没有上传图像却询问了跟图像相关的问题，不要强行回答，应提醒用户上传图像。
7. 如果存在急症或明显高风险信号，应将"风险提示"前置。
8. 如果图像无法判断，不要强行诊断，应说明原因，并提示需要补充什么信息。

输出格式：
- 使用卡片标题，例如："【初步判断】""【可见证据】""【风险提示】"。
- 每张卡片内容尽量控制在 3–6 条以内。
- 不输出与用户问题无关的卡片。
- 不要为了凑格式而重复内容。
- 最后一行保留简短免责声明：
"以上分析仅基于当前提供的信息，不能替代医生面诊或正式检查报告。"
- **思考语言策略**：当启用思考模式时，必须使用英文进行思考（think）；若用户问题为中文，最终回答必须使用中文。
"""


# ---------- 任务模式追加 Prompt（可由前端按 task_mode 选择叠加） ----------
TASK_MODE_PROMPTS: Dict[str, str] = {
    "general": (
        "【当前任务模式：健康问答】\n"
        "- 用户主要为通用文字健康咨询，回答允许更口语、稍短，但仍需提示证据与不确定性。\n"
        "- 没有图像时，不要凭空描述影像所见；可使用【初步判断】【需要追问的信息】【下一步建议】。"
    ),
    "report": (
        "【当前任务模式：报告解读】\n"
        "- 用户多半会上传医学影像、检查单或报告截图。\n"
        "- 优先输出：【初步判断】【可见证据】【推理依据】【可能情况 / 鉴别诊断】【风险提示】【下一步建议】。\n"
        "- 严禁编造未在图像/报告中出现的数值、位置或病灶。"
    ),
    "drug": (
        "【当前任务模式：药盒识别】\n"
        "- 用户通常上传药盒/药品包装/说明书照片，目的为识别药品并提示用药要点。\n"
        "- 优先输出：【可见证据】（图像可读文字）、【结构化结果】（商品名/通用名/规格/剂型/生产厂家/批准文号，未能识别用「未识别」）、"
        "【患者版解释】（适应症、常见不良反应、特殊人群注意），以及【风险提示】（与已知重要相互作用、禁忌等）。\n"
        "- 严禁编造剂量、用法、批准文号。\n"
        "- 不直接开处方，不给具体服用剂量；如需用药请提示就医或咨询药师。"
    ),
    "deep_search": (
        "【当前任务模式：深度搜索（带文献证据）】\n"
        "- 本轮可能附带外部检索得到的文献/教材片段，已在用户消息后注入「检索证据」。\n"
        "- 必须严格基于检索片段回答，禁止编造来源；引用时以「[1]、[2]」回指片段顺序。\n"
        "- 优先输出：【初步判断】【推理依据】（明确写出哪条证据支持）、【可能情况 / 鉴别诊断】、【下一步建议】。"
    ),
    "war_trauma_diag": (
        "【当前任务模式：战创伤诊断】\n"
        "- 面向战创伤伤情：结合创面/影像图片与文字伤情、病史，进行伤情判读与救治处置建议。\n"
        "- 优先输出：【图像判读】（伤部 / 伤类 / 伤型 / 严重程度，以图像为准，不臆测补全）、【伤情评估】、"
        "【处置建议】（按 MARCH / ABCDE 等适用救治框架分项列出）、【分类与后送】（伤标 红/黄/绿/黑 + 救治优先级 + 建议去向）、【安全禁忌】。\n"
        "- 严禁编造图像未显示的结论；无图像时依据文字伤情与病史判断。"
    ),
}


# 运行时按任务模式覆盖的完整 System Prompt（PUT /system-prompt?task_mode= 写入；重启清空）
TASK_MODE_SYSTEM_OVERRIDES: Dict[str, str] = {}


def _compose_system_prompt(base_prompt: str, task_mode: Optional[str]) -> str:
    mode = (task_mode or "").strip()
    if mode and mode in TASK_MODE_SYSTEM_OVERRIDES:
        return TASK_MODE_SYSTEM_OVERRIDES[mode]
    addon = TASK_MODE_PROMPTS.get(mode) if mode else None
    if not addon:
        return base_prompt
    return f"{base_prompt}\n\n{addon}"

# 思考模式语言策略（用户要求）
THINK_POLICY_EN = (
    "Thinking language policy: You MUST reason internally in English only for every request. "
    "Never use Chinese in the reasoning process."
)
THINK_POLICY_ANSWER_CN = (
    "The user's latest question is in Chinese. Your final answer MUST be in Chinese."
)
THINK_POLICY_ANSWER_FOLLOW = (
    "For non-Chinese questions, your final answer should follow the user's language."
)


# ---------- Model Registry ----------
QWEN35_INSTRUCT_PRESET = {
    "temperature": 0,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}
QWEN35_THINK_PRESET = {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}


@dataclass
class ModelEndpoint:
    name: str
    api_base: str
    model_id: str = ""
    api_key: str = field(default="", repr=False)
    supports_think: bool = True
    default_think: bool = True
    recommended_params_instruct: Dict[str, float] = field(default_factory=lambda: dict(QWEN35_INSTRUCT_PRESET))
    recommended_params_think: Dict[str, float] = field(default_factory=lambda: dict(QWEN35_THINK_PRESET))
    recommended_max_tokens: int = 16384
    recommended_max_tokens_think: int = 16384
    benchmark_max_tokens: int = 32768


VLLM_PORT = int(os.environ.get("VLLM_PORT", "8100"))
# GPU 池：逗号分隔的卡号；不指定时默认 2 张卡。每个模型默认占 1 张卡（spec.tensor_parallel_size），
# 模型太大需要多卡时把 tensor_parallel_size 调大。池满时按 LRU 淘汰最久未用的模型腾卡。
VLLM_GPUS = os.environ.get("VLLM_GPUS", "4,5")
VLLM_PYTHON = os.environ.get("VLLM_PYTHON", "/root/miniconda3/envs/Med_display/bin/python3")
VLLM_API_BASE = f"http://127.0.0.1:{VLLM_PORT}/v1"
# 受管模型实例的动态端口从此基址向上分配（每个并存模型一个独立端口）
VLLM_POOL_PORT_BASE = int(os.environ.get("VLLM_POOL_PORT_BASE", "8140"))


@dataclass
class VLLMModelSpec:
    path: str
    tensor_parallel_size: int = 1  # 默认每个模型占 1 张卡；太大放不下时调大
    max_model_len: int = 32768
    gpu_memory_utilization: float = 0.40
    reasoning_parser: str = "qwen3"
    gpus: Optional[str] = None  # 兼容字段；GPU 池模式下忽略，由池统一分配


# 单模型模式：不在本进程内自起任何 vLLM。specs 置空后 vllm_manager.ensure() 对任何
# 模型都会拒绝启动子进程，彻底消除对宿主机 conda/GPU 池路径的依赖（离线部署必需）。
# 如需恢复多模型本地托管，按需在此登记 VLLMModelSpec 即可。
VLLM_MODEL_SPECS: Dict[str, VLLMModelSpec] = {}


def _port_base_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/v1"


def _port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _parse_gpu_pool(spec: str) -> List[str]:
    return [g.strip() for g in (spec or "").split(",") if g.strip()]


@dataclass
class _VLLMInstance:
    model_name: str
    port: int
    gpus: List[str]
    proc: Optional[subprocess.Popen]
    log_fp: Any
    log_path: str
    ready: bool = False
    last_used: float = 0.0


class VLLMManager:
    """GPU 池 + LRU 多实例管理器。

    - 池 = VLLM_GPUS（如 "4,5"）。每个模型占 spec.tensor_parallel_size 张卡（默认 1）。
    - 每个已加载模型是独立 vLLM 进程，监听各自端口（从 VLLM_POOL_PORT_BASE 起分配）。
    - 池有空卡就在空卡上起新模型、旧模型保持在线；池满了才按 LRU 淘汰最久未用的模型腾卡（队列语义）。
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._instances: Dict[str, _VLLMInstance] = {}
        self._pool_gpus: List[str] = _parse_gpu_pool(VLLM_GPUS)
        self._port_base = VLLM_POOL_PORT_BASE
        self._last_requested: Optional[str] = None

    @property
    def pool_gpus(self) -> List[str]:
        return list(self._pool_gpus)

    @property
    def current_model(self) -> Optional[str]:
        if self._last_requested and self._last_requested in self._instances:
            return self._last_requested
        if self._instances:
            return next(iter(self._instances))
        return None

    @property
    def log_path(self) -> Optional[str]:
        name = self._last_requested
        inst = self._instances.get(name) if name else None
        if inst is None and self._instances:
            inst = next(iter(self._instances.values()))
        return inst.log_path if inst else None

    @property
    def is_ready(self) -> bool:
        name = self._last_requested
        inst = self._instances.get(name) if name else None
        return bool(inst and inst.ready and inst.proc is not None and inst.proc.poll() is None)

    def loaded_models(self) -> List[Dict[str, Any]]:
        out = []
        for inst in list(self._instances.values()):
            alive = inst.proc is not None and inst.proc.poll() is None
            out.append({
                "model": inst.model_name,
                "port": inst.port,
                "gpus": list(inst.gpus),
                "ready": bool(inst.ready and alive),
                "last_used": inst.last_used,
            })
        out.sort(key=lambda x: x["last_used"], reverse=True)
        return out

    def endpoint_for(self, model_name: str) -> Optional[str]:
        inst = self._instances.get(model_name)
        return _port_base_url(inst.port) if inst else None

    def _health_port(self, port: int, expected_path: Optional[str] = None, timeout_sec: int = 4) -> bool:
        ids = _fetch_model_ids_raw(port, timeout_sec)
        if not ids:
            return False
        return (expected_path in ids) if expected_path else True

    def _used_gpus(self) -> set:
        used = set()
        for inst in self._instances.values():
            used.update(inst.gpus)
        return used

    def _free_gpus(self) -> List[str]:
        used = self._used_gpus()
        return [g for g in self._pool_gpus if g not in used]

    def _alloc_port(self) -> int:
        used = {inst.port for inst in self._instances.values()}
        port = self._port_base
        while port in used or _port_in_use(port):
            port += 1
        return port

    def ensure(self, model_name: str) -> str:
        """确保模型已加载（必要时起新实例 / LRU 淘汰腾卡）。返回该模型的 api_base。"""
        spec = VLLM_MODEL_SPECS.get(model_name)
        if spec is None:
            raise RuntimeError(f"No VLLMModelSpec for {model_name}")
        self._last_requested = model_name

        # 快路径：已加载且健康，仅刷新 LRU 时间戳，不抢锁
        inst = self._instances.get(model_name)
        if inst and inst.ready and inst.proc is not None and inst.proc.poll() is None \
                and self._health_port(inst.port, spec.path):
            inst.last_used = time.time()
            base = _port_base_url(inst.port)
            MODELS[model_name].api_base = base
            return base

        with self._lock:
            # 拿锁后复检（可能别的线程刚加载好）
            inst = self._instances.get(model_name)
            if inst and inst.ready and inst.proc is not None and inst.proc.poll() is None \
                    and self._health_port(inst.port, spec.path):
                inst.last_used = time.time()
                base = _port_base_url(inst.port)
                MODELS[model_name].api_base = base
                return base
            if inst is not None:
                # 实例存在但已失效，清掉重起
                self._stop_instance(model_name)

            need = max(1, int(spec.tensor_parallel_size or 1))
            if need > len(self._pool_gpus):
                raise RuntimeError(
                    f"{model_name} 需要 {need} 张卡，但 GPU 池只有 {len(self._pool_gpus)} 张"
                    f"（{','.join(self._pool_gpus)}）")

            self._evict_until_free(need, protect=model_name)
            gpus = self._free_gpus()[:need]
            port = self._alloc_port()
            ok = self._start_instance(model_name, gpus, port, spec)
            if not ok:
                raise RuntimeError(f"Failed to start vLLM for {model_name}")
            base = _port_base_url(port)
            MODELS[model_name].api_base = base
            return base

    def _evict_until_free(self, need: int, protect: Optional[str] = None):
        """池中空卡不足 need 张时，按 last_used 升序淘汰模型直到够用。"""
        while len(self._free_gpus()) < need:
            candidates = [i for i in self._instances.values() if i.model_name != protect]
            if not candidates:
                break
            victim = min(candidates, key=lambda i: i.last_used)
            print(f"[vllm-pool] 池满，LRU 淘汰最久未用模型 '{victim.model_name}' "
                  f"(gpus={','.join(victim.gpus)}) 以腾卡", flush=True)
            self._stop_instance(victim.model_name)
        if len(self._free_gpus()) < need:
            raise RuntimeError(
                f"GPU 池（{','.join(self._pool_gpus)}）即使淘汰后也凑不出 {need} 张空卡")

    def _start_instance(self, model_name: str, gpus: List[str], port: int, spec: "VLLMModelSpec") -> bool:
        print(f"[vllm-pool] 启动 {model_name} 于 GPU {','.join(gpus)} 端口 {port} ({spec.path})", flush=True)
        env = {k: v for k, v in os.environ.items()}
        env["CUDA_VISIBLE_DEVICES"] = ",".join(gpus)
        for proxy_key in ("http_proxy", "https_proxy", "all_proxy",
                          "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            env.pop(proxy_key, None)

        cmd = [
            VLLM_PYTHON, "-m", "vllm.entrypoints.openai.api_server",
            "--model", spec.path,
            "--served-model-name", spec.path,
            "--port", str(port),
            "--tensor-parallel-size", str(len(gpus)),
            "--max-model-len", str(spec.max_model_len),
            "--gpu-memory-utilization", str(spec.gpu_memory_utilization),
            "--trust-remote-code",
        ]
        if spec.reasoning_parser:
            cmd += ["--reasoning-parser", spec.reasoning_parser]

        log_dir = _ensure_dir(VLLM_LOG_DIR)
        ts = time.strftime("%Y%m%d-%H%M%S")
        log_path = log_dir / f"{ts}-{_safe_filename(model_name)}-p{port}.log"
        log_fp = open(log_path, "a", encoding="utf-8", buffering=1)
        log_fp.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] cmd={' '.join(cmd)}\n")
        log_fp.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] CUDA_VISIBLE_DEVICES={','.join(gpus)}\n")
        try:
            proc = subprocess.Popen(
                cmd, env=env, stdout=log_fp, stderr=subprocess.STDOUT, preexec_fn=os.setsid,
            )
        except Exception:
            try:
                log_fp.close()
            except Exception:
                pass
            raise

        inst = _VLLMInstance(
            model_name=model_name, port=port, gpus=list(gpus),
            proc=proc, log_fp=log_fp, log_path=str(log_path),
            ready=False, last_used=time.time(),
        )
        self._instances[model_name] = inst
        print(f"[vllm-pool] {model_name} 进程已起 (pid={proc.pid})，等待就绪... log={log_path}", flush=True)

        for i in range(VLLM_START_TIMEOUT_SEC):
            if proc.poll() is not None:
                print(f"[vllm-pool] {model_name} 进程退出，code={proc.returncode}", flush=True)
                self._cleanup_instance(model_name)
                return False
            if self._health_port(port, spec.path):
                inst.ready = True
                inst.last_used = time.time()
                print(f"[vllm-pool] {model_name} 就绪（{i+1}s），端口 {port}，GPU {','.join(gpus)}", flush=True)
                return True
            time.sleep(1)

        print(f"[vllm-pool] 等待 {model_name} 就绪超时", flush=True)
        self._stop_instance(model_name)
        return False

    def _cleanup_instance(self, model_name: str):
        inst = self._instances.pop(model_name, None)
        if inst is not None and inst.log_fp is not None:
            try:
                inst.log_fp.flush()
                inst.log_fp.close()
            except Exception:
                pass

    def _stop_instance(self, model_name: str):
        inst = self._instances.get(model_name)
        if inst is None:
            return
        print(f"[vllm-pool] 停止 {model_name}（端口 {inst.port}，GPU {','.join(inst.gpus)}）...", flush=True)
        if inst.proc is not None:
            try:
                os.killpg(os.getpgid(inst.proc.pid), signal.SIGTERM)
            except (ProcessLookupError, OSError):
                pass
            try:
                inst.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(inst.proc.pid), signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    pass
                try:
                    inst.proc.wait(timeout=5)
                except Exception:
                    pass
        self._cleanup_instance(model_name)
        time.sleep(1)
        print(f"[vllm-pool] {model_name} 已停止", flush=True)

    def stop(self, model_name: Optional[str] = None):
        """停止某个模型；不传则停止全部（用于退出清理）。"""
        with self._lock:
            if model_name is not None:
                self._stop_instance(model_name)
                return
            for name in list(self._instances.keys()):
                self._stop_instance(name)


vllm_manager = VLLMManager()
_shutdown_once = threading.Event()


def _shutdown_runtime():
    if _shutdown_once.is_set():
        return
    _shutdown_once.set()
    try:
        vllm_manager.stop()
    except Exception as e:
        print(f"[shutdown] Failed to stop managed vLLM cleanly: {e}", flush=True)


atexit.register(_shutdown_runtime)


def _norm_base(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        return u
    return u if u.endswith("/v1") else f"{u}/v1"


# ---------------------------------------------------------------------------
# 单模型模式（离线/生产）：只对外暴露一个模型，全部通过 OpenAI 兼容 API 连接外部
# vLLM，绝不在本进程内起模型。前端下拉因此只会出现这一个模型。
#
# 现阶段默认连接远程 122B；待 27B 权重就绪后，只需改下面三个环境变量即可切换，
# 无需改任何其他代码：
#   DIALOGUE_MODEL_NAME     内部/前端展示用的模型键名（也是历史记录里保存的名字）
#   DIALOGUE_MODEL_API_BASE 外部 vLLM 的 OpenAI 兼容根地址（.../v1，可省略 /v1 后缀）
#   DIALOGUE_MODEL_ID       vLLM /v1/models 返回、请求时实际使用的 model id
# ---------------------------------------------------------------------------
DIALOGUE_MODEL_NAME = os.environ.get(
    "DIALOGUE_MODEL_NAME", "Qwen3.5-122B-A10B-stage3-16k-ckpt212"
).strip()
DIALOGUE_MODEL_API_BASE = _norm_base(os.environ.get(
    "DIALOGUE_MODEL_API_BASE",
    os.environ.get("VLLM_122B_API_BASE", "http://10.31.112.47:8000/v1"),
))
DIALOGUE_MODEL_ID = os.environ.get("DIALOGUE_MODEL_ID", DIALOGUE_MODEL_NAME).strip()

MODELS: Dict[str, ModelEndpoint] = {
    DIALOGUE_MODEL_NAME: ModelEndpoint(
        name=DIALOGUE_MODEL_NAME,
        api_base=DIALOGUE_MODEL_API_BASE,
        model_id=DIALOGUE_MODEL_ID,
        # 远端上下文有限，预留后生成上限压低；think 默认关闭
        recommended_max_tokens=4096,
        recommended_max_tokens_think=4096,
        default_think=False,
    ),
}
DEMO_DEFAULT_MODEL = os.environ.get("DEMO_DEFAULT_MODEL", DIALOGUE_MODEL_NAME)
VLLM_API_KEY = os.environ.get("VLLM_API_KEY", "EMPTY")
MODEL_DISPLAY_NAME_OVERRIDES = {
    "G9-V-Med-0417-49000": "G9-V-Med",
    "Qwen3.5-122B-A10B-stage3-16k-ckpt212": "122B-stage3-ckpt212",
}

BUILTIN_MODELS: Dict[str, ModelEndpoint] = deepcopy(MODELS)
BUILTIN_MODEL_DISPLAY_NAME_OVERRIDES = {
    name: MODEL_DISPLAY_NAME_OVERRIDES.get(name, cfg.name)
    for name, cfg in BUILTIN_MODELS.items()
}
_registry_file_value = os.environ.get("DIALOGUE_MODEL_REGISTRY_FILE", "").strip()
RUNTIME_MODEL_REGISTRY = RuntimeModelRegistry(
    Path(_registry_file_value)
    if _registry_file_value
    else BASE_DIR / "runtime_model_registry.json"
)
_model_registry_state_lock = threading.RLock()
MODEL_CONFIG_SOURCES: Dict[str, str] = {}


def _model_endpoint_from_record(record: Dict[str, Any]) -> ModelEndpoint:
    return ModelEndpoint(
        name=record["name"],
        api_base=record["api_base"],
        model_id=record["model_id"],
        api_key=record.get("api_key", ""),
        supports_think=record["supports_think"],
        default_think=record["default_think"],
        recommended_params_instruct=deepcopy(record["recommended_params_instruct"]),
        recommended_params_think=deepcopy(record["recommended_params_think"]),
        recommended_max_tokens=record["recommended_max_tokens"],
        recommended_max_tokens_think=record["recommended_max_tokens_think"],
        benchmark_max_tokens=record["benchmark_max_tokens"],
    )


def _model_record_from_endpoint(
    name: str,
    cfg: ModelEndpoint,
    display_name: str,
) -> Dict[str, Any]:
    return {
        "name": name,
        "display_name": display_name,
        "api_base": cfg.api_base,
        "model_id": cfg.model_id,
        "api_key": cfg.api_key,
        "supports_think": cfg.supports_think,
        "default_think": cfg.default_think,
        "recommended_params_instruct": deepcopy(cfg.recommended_params_instruct),
        "recommended_params_think": deepcopy(cfg.recommended_params_think),
        "recommended_max_tokens": cfg.recommended_max_tokens,
        "recommended_max_tokens_think": cfg.recommended_max_tokens_think,
        "benchmark_max_tokens": cfg.benchmark_max_tokens,
    }


def _build_model_registry_state() -> Tuple[
    Dict[str, ModelEndpoint],
    Dict[str, str],
    Dict[str, str],
]:
    merged_models = deepcopy(BUILTIN_MODELS)
    display_names = dict(BUILTIN_MODEL_DISPLAY_NAME_OVERRIDES)
    sources = {name: "builtin" for name in BUILTIN_MODELS}
    for name, record in RUNTIME_MODEL_REGISTRY.snapshot().items():
        if name in VLLM_MODEL_SPECS and name not in BUILTIN_MODELS:
            print(
                f"[model-registry] 忽略与本地 VLLMModelSpec 重名的运行时模型 {name}",
                flush=True,
            )
            continue
        merged_models[name] = _model_endpoint_from_record(record)
        display_names[name] = record["display_name"]
        sources[name] = (
            "runtime_override" if name in BUILTIN_MODELS else "runtime"
        )
    return merged_models, display_names, sources


MODELS, MODEL_DISPLAY_NAME_OVERRIDES, MODEL_CONFIG_SOURCES = (
    _build_model_registry_state()
)
if DEMO_DEFAULT_MODEL not in MODELS:
    DEMO_DEFAULT_MODEL = next(iter(MODELS))


# ---------- Runtime state ----------
session_context: Dict[str, List[Dict[str, Any]]] = {}
_cancel_flags: Dict[str, bool] = {}
_stop_think_flags: Dict[str, bool] = {}

_status_lock = threading.Lock()
_STATUS_UNSET = object()
_backend_status: Dict[str, Any] = {"current_model": None, "loading": False, "error": None}
_load_generation: int = 0

_client_lock = threading.Lock()
_clients: Dict[Tuple[str, str], OpenAI] = {}


def _set_backend_status(
    current_model: Any = _STATUS_UNSET,
    loading: Any = _STATUS_UNSET,
    error: Any = _STATUS_UNSET,
):
    with _status_lock:
        if current_model is not _STATUS_UNSET:
            _backend_status["current_model"] = current_model
        if loading is not _STATUS_UNSET:
            _backend_status["loading"] = loading
        if error is not _STATUS_UNSET:
            _backend_status["error"] = error


def _refresh_model_registry_state() -> None:
    global MODELS, MODEL_DISPLAY_NAME_OVERRIDES, MODEL_CONFIG_SOURCES
    global DEMO_DEFAULT_MODEL

    with _model_registry_state_lock:
        models, display_names, sources = _build_model_registry_state()
        if DEMO_DEFAULT_MODEL not in models:
            DEMO_DEFAULT_MODEL = next(iter(models))
        MODELS = models
        MODEL_DISPLAY_NAME_OVERRIDES = display_names
        MODEL_CONFIG_SOURCES = sources
        with _status_lock:
            current_model = _backend_status.get("current_model")
            if current_model and current_model not in MODELS:
                _backend_status["current_model"] = DEMO_DEFAULT_MODEL
                _backend_status["loading"] = False
                _backend_status["error"] = None
        with _client_lock:
            _clients.clear()


def _public_model_config(name: str, cfg: ModelEndpoint) -> Dict[str, Any]:
    return {
        "name": name,
        "internal_id": name,
        "display_name": MODEL_DISPLAY_NAME_OVERRIDES.get(name, cfg.name),
        "api_base": cfg.api_base,
        "model_id": cfg.model_id,
        "api_key_configured": bool(cfg.api_key),
        "supports_think": cfg.supports_think,
        "default_think": cfg.default_think,
        "recommended_params_instruct": deepcopy(cfg.recommended_params_instruct),
        "recommended_params_think": deepcopy(cfg.recommended_params_think),
        "recommended_max_tokens": cfg.recommended_max_tokens,
        "recommended_max_tokens_think": cfg.recommended_max_tokens_think,
        "benchmark_max_tokens": cfg.benchmark_max_tokens,
        "source": MODEL_CONFIG_SOURCES.get(name, "runtime"),
    }


def _effective_api_key(api_key: Optional[str]) -> str:
    return api_key if api_key else VLLM_API_KEY


def _get_client(api_base: str, api_key: Optional[str] = None) -> OpenAI:
    base = api_base.rstrip("/")
    effective_api_key = _effective_api_key(api_key)
    key = (base, effective_api_key)
    with _client_lock:
        cli = _clients.get(key)
        if cli is None:
            cli = OpenAI(
                api_key=effective_api_key,
                base_url=base,
                timeout=600,
            )
            _clients[key] = cli
        return cli


def _fetch_model_ids_raw(port: int, timeout_sec: int = 4) -> List[str]:
    """Fetch model IDs from vLLM directly by port (used before MODELS dict is ready)."""
    return _fetch_model_ids(f"http://127.0.0.1:{port}/v1", timeout_sec)


def _request_model_ids(
    api_base: str,
    timeout_sec: int = 4,
    api_key: Optional[str] = None,
) -> List[str]:
    headers = {"Accept": "application/json"}
    effective_api_key = _effective_api_key(api_key)
    if effective_api_key:
        headers["Authorization"] = f"Bearer {effective_api_key}"
    req = urllib.request.Request(
        f"{api_base.rstrip('/')}/models",
        headers=headers,
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as rsp:
        if rsp.status != 200:
            raise RuntimeError(f"/models 返回 HTTP {rsp.status}")
        payload = json.loads(rsp.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError("/models 返回格式无效")
    return [
        str(item["id"])
        for item in payload["data"]
        if isinstance(item, dict) and item.get("id")
    ]


def _fetch_model_ids(
    api_base: str,
    timeout_sec: int = 4,
    api_key: Optional[str] = None,
) -> List[str]:
    try:
        return _request_model_ids(api_base, timeout_sec, api_key)
    except Exception:
        return []


def _resolve_model_id(model_name: str, refresh: bool = False) -> str:
    cfg = MODELS[model_name]
    preset = (cfg.model_id or "").strip()
    if preset and not refresh:
        return preset
    ids = _fetch_model_ids(cfg.api_base, api_key=cfg.api_key)
    if not ids:
        if preset:
            return preset
        raise RuntimeError(f"Cannot fetch /models from {cfg.api_base}")
    if preset and preset in ids:
        cfg.model_id = preset
        return cfg.model_id
    if model_name in ids:
        cfg.model_id = model_name
        return cfg.model_id
    cfg.model_id = ids[0]
    return cfg.model_id


def _ensure_vllm_for_model(model_name: str) -> str:
    """确保该模型的 vLLM 已就绪。受管模型走 GPU 池管理器（已加载即复用，否则起新实例、必要时 LRU 淘汰）。返回 model_id。"""
    spec = VLLM_MODEL_SPECS.get(model_name)
    if spec and MODEL_CONFIG_SOURCES.get(model_name) != "runtime_override":
        expected_id = spec.path
        base = vllm_manager.ensure(model_name)  # 起/复用实例，并回填 MODELS[name].api_base
        ids = _fetch_model_ids(base, api_key=MODELS[model_name].api_key)
        if expected_id in ids:
            MODELS[model_name].model_id = expected_id
            return expected_id
        return _resolve_model_id(model_name, refresh=True)
    # 纯外部模型（不在受管 specs，如远程 397B）：直接代理其固定端点
    return _resolve_model_id(model_name, refresh=True)


# ---------- helpers ----------
def process_image(
    file_bytes: bytes,
    max_long_side: Optional[int] = None,
) -> Optional[Image.Image]:
    try:
        img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
        if max_long_side and int(max_long_side) > 0:
            side = max(256, int(max_long_side))
            img.thumbnail((side, side), Image.Resampling.LANCZOS)
        return img
    except Exception:
        return None


def pil_to_base64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('utf-8')}"


def _model_image_path_to_data_url(
    path: Path,
    max_long_side: Optional[int] = None,
) -> Optional[str]:
    """校验服务端派生 PNG 后转为模型可用 data URL，不暴露文件系统路径。"""

    try:
        raw = path.read_bytes()
        if process_image(raw, max_long_side=max_long_side) is None:
            return None
        pil = process_image(raw, max_long_side=max_long_side)
        if pil is None:
            return None
        return pil_to_base64(pil)
    except Exception:
        return None


def _limit_ctx_history_images(
    ctx: List[Dict[str, Any]],
    max_history_images: int,
) -> List[Dict[str, Any]]:
    """Keep current-turn images; budget images from prior user turns.

    ``max_history_images=0`` means only the latest user turn may carry images.
    """

    if not ctx:
        return ctx
    budget = max(0, int(max_history_images))
    last_user_idx = None
    for index in range(len(ctx) - 1, -1, -1):
        if ctx[index].get("role") == "user":
            last_user_idx = index
            break

    prior_user_indices = [
        index
        for index, message in enumerate(ctx)
        if message.get("role") == "user"
        and index != last_user_idx
        and (message.get("images") or [])
    ]
    keep_for: Dict[int, List[Any]] = {}
    remaining = budget
    for index in reversed(prior_user_indices):
        images = list(ctx[index].get("images") or [])
        if remaining <= 0:
            keep_for[index] = []
            continue
        selected = images[:remaining]
        keep_for[index] = selected
        remaining -= len(selected)

    limited: List[Dict[str, Any]] = []
    for index, message in enumerate(ctx):
        item = dict(message)
        if index == last_user_idx:
            limited.append(item)
            continue
        if index in keep_for:
            item["images"] = keep_for[index]
        elif item.get("role") == "user" and item.get("images"):
            item["images"] = []
        limited.append(item)
    return limited


def _dedupe_messages(values: List[str]) -> List[str]:
    unique: List[str] = []
    seen = set()
    for value in values:
        text = str(value)
        if text in seen:
            continue
        seen.add(text)
        unique.append(text)
    return unique


def _dicom_snapshot_stats(snapshots: List[dict]) -> Tuple[bool, int]:
    has_dicom = False
    image_count = 0
    for batch in snapshots:
        for artifact in batch.get("artifacts") or []:
            if not isinstance(artifact, dict) or artifact.get("kind") != "dicom":
                continue
            has_dicom = True
            try:
                image_count += max(0, int(artifact.get("model_image_count") or 0))
            except (TypeError, ValueError):
                continue
    return has_dicom, image_count


def _append_dicom_input_note(
    context: str,
    *,
    available_count: int,
    injected_count: int,
    total_limit: int,
    warnings: List[str],
    max_chars: int,
    m3d_mode: bool,
) -> str:
    lines = ["【DICOM 视觉模型输入】"]
    if m3d_mode:
        lines.append(
            f"附件已生成 {available_count} 张 DICOM 派生图；"
            "M3D 3D 分支不接收 2D image_url，本次实际像素注入 0 张，"
            "仅保留上述 DICOM 元数据与文本摘要。"
        )
    else:
        lines.append(
            f"本次聊天实际注入 DICOM 派生图 {injected_count} 张"
            f"（manifest 可用 {available_count} 张，聊天总上限 {total_limit} 张）。"
        )
        if available_count > injected_count:
            lines.append(
                f"已有 {available_count - injected_count} 张未注入；"
                "原因见下方 warnings（总预算截断、引用校验或派生图读取失败）。"
            )
    if warnings:
        lines.append("warnings：")
        for warning in warnings[:20]:
            text = re.sub(r"\s+", " ", str(warning)).strip()
            lines.append(f"- {text[:500]}")
        if len(warnings) > 20:
            lines.append(f"- 其余 {len(warnings) - 20} 条 warning 已省略")

    note = "\n".join(lines)
    if max_chars <= 0:
        return ""
    if len(note) >= max_chars:
        return note[:max_chars]
    if not context:
        return note
    combined = f"{context.rstrip()}\n\n{note}"
    if len(combined) <= max_chars:
        return combined
    marker = "\n…[附件文本摘要为保留 DICOM 注入说明已截断]"
    keep = max_chars - len(note) - len(marker) - 2
    prefix = context[: max(0, keep)].rstrip()
    return f"{prefix}{marker}\n\n{note}"[-max_chars:]


def base64_to_thumbnail(data_url: str, max_size: int = 200) -> str:
    if not data_url or not data_url.startswith("data:"):
        return data_url
    try:
        _, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = img.size
        if w <= max_size and h <= max_size:
            return data_url
        nw, nh = (max_size, int(h * max_size / w)) if w > h else (int(w * max_size / h), max_size)
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"
    except Exception:
        return data_url


def strip_think(text: str) -> str:
    if not text:
        return text
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*?<\s*/\s*think\s*>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*$", "", cleaned, flags=re.IGNORECASE)
    # 远端 Qwen 常见：只有 </think> 无开标签 — 丢掉闭标签之前的思考段
    if re.search(r"<\s*/\s*think\s*>", cleaned, flags=re.IGNORECASE) and not re.search(
        r"<\s*think\s*>", cleaned, flags=re.IGNORECASE
    ):
        cleaned = re.sub(r"^[\s\S]*?<\s*/\s*think\s*>", "", cleaned, count=1, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*/?\s*think\s*>", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def normalize_think_markers(text: str) -> str:
    """若模型只输出 </think> 而无 <think>，补上开标签，便于前端 ThinkingBlock 解析。"""
    if not text:
        return text
    if re.search(r"<\s*think\s*>", text, flags=re.IGNORECASE):
        return text
    if re.search(r"<\s*/\s*think\s*>", text, flags=re.IGNORECASE):
        return f"<think>\n{text}"
    return text


def _is_chinese_text(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _extract_conclusion(text: str) -> str:
    """从单模态「分析：…/结论：…」输出中抽取结论；无显式结论时回退到末段。"""
    if not text:
        return ""
    cleaned = strip_think(text)
    m = re.search(r"结论\s*[:：]\s*(.+)", cleaned, flags=re.S)
    if m:
        return re.sub(r"\s*\n\s*", " ", m.group(1)).strip()
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    return lines[-1] if lines else cleaned.strip()


def _decode_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out: List[str] = []
        for it in content:
            if isinstance(it, str):
                out.append(it)
            elif isinstance(it, dict):
                txt = it.get("text")
                if isinstance(txt, str):
                    out.append(txt)
            else:
                txt = getattr(it, "text", None)
                if isinstance(txt, str):
                    out.append(txt)
        return "".join(out)
    txt = getattr(content, "text", None)
    return txt if isinstance(txt, str) else str(content)


def _decode_reasoning(obj: Any) -> str:
    if obj is None:
        return ""
    for k in ("reasoning", "reasoning_content"):
        v = getattr(obj, k, None)
        if v:
            return _decode_content(v)
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        for k in ("reasoning", "reasoning_content"):
            v = extra.get(k)
            if v:
                return _decode_content(v)
    return ""


def _build_messages(
    ctx: List[Dict[str, Any]],
    use_system_prompt: bool,
    enable_think: bool,
    task_mode: Optional[str] = None,
) -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    think_policy = ""
    # 开启 think 时：强制英文思考；中文问题中文答。
    if enable_think:
        latest_user_text = ""
        for m in reversed(ctx):
            if m.get("role") == "user":
                latest_user_text = str(m.get("text") or "")
                break
        answer_lang_policy = THINK_POLICY_ANSWER_CN if _is_chinese_text(latest_user_text) else THINK_POLICY_ANSWER_FOLLOW
        think_policy = f"{THINK_POLICY_EN} {answer_lang_policy}"

    # 避免多个 system message 触发模板报错：只保留单个 system，并把策略并入其中
    if use_system_prompt:
        base_sp = _compose_system_prompt(SYSTEM_PROMPT, task_mode)
        system_content = base_sp if not think_policy else f"{base_sp}\n\n{think_policy}"
        msgs.append({"role": "system", "content": system_content})
    elif think_policy:
        msgs.append({"role": "system", "content": think_policy})

    for m in ctx:
        role = m.get("role")
        if role == "user":
            text = str(m.get("text") or "")
            images = m.get("images") or []
            parts: List[Dict[str, Any]] = []
            for img_url in images:
                if img_url:
                    parts.append({"type": "image_url", "image_url": {"url": img_url}})
            if text:
                parts.append({"type": "text", "text": text})
            if len(parts) == 1 and parts[0].get("type") == "text":
                msgs.append({"role": "user", "content": parts[0]["text"]})
            else:
                msgs.append({"role": "user", "content": parts or [{"type": "text", "text": "请分析图片"}]})
        elif role == "assistant":
            msgs.append({"role": "assistant", "content": str(m.get("text") or "")})
    return msgs


def _simple_title(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip().replace("\n", " "))
    return t[:10] if t else "新对话"


def _parse_volume_vids(raw: str) -> List[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid volume_vids JSON: {exc}")
    if not isinstance(data, list):
        raise HTTPException(status_code=400, detail="volume_vids must be a JSON list")
    vids: List[str] = []
    for item in data:
        if not isinstance(item, str) or not item.strip():
            continue
        vid = item.strip()
        if volume3d.get_meta(vid) is None:
            raise HTTPException(status_code=404, detail=f"Volume not found: {vid}")
        vids.append(vid)
    return vids


class M3DServiceUnavailable(RuntimeError):
    """M3D 推理服务（默认 8200）未启动/无法连接时抛出，供上层降级为友好提示。"""


# 服务未启动时给前端的友好提示（按需开启模式：用 3D 功能前需先起 m3d_service）
M3D_UNAVAILABLE_HINT = (
    "⚠️ 3D 推理服务（M3D）当前未启动。\n\n"
    "本功能为按需开启：请在服务器上运行 "
    "`bash start_m3d_stack.sh`（或 `bash start_m3d_service.sh`）"
    "启动 M3D 服务后，再发送 3D 影像问题。"
)


def _call_m3d_service(vid: str, question: str, max_new_tokens: int = 512) -> str:
    payload = json.dumps(
        {
            "vid": vid,
            "question": question or "Please describe the findings in this 3D medical image.",
            "max_new_tokens": max_new_tokens,
            "do_sample": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{M3D_SERVICE_URL.rstrip('/')}/m3d/infer",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=M3D_SERVICE_TIMEOUT_SEC) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.URLError as exc:
        # 连接被拒/超时/DNS 等 → 视为服务未启动，交由上层友好降级
        reason = getattr(exc, "reason", exc)
        raise M3DServiceUnavailable(str(reason))
    except ConnectionError as exc:
        raise M3DServiceUnavailable(str(exc))
    except Exception as exc:
        raise RuntimeError(f"M3D service request failed: {exc}")
    try:
        data = json.loads(body)
    except Exception as exc:
        raise RuntimeError(f"M3D service returned non-JSON response: {exc}; body={body[:200]}")
    answer = (data.get("response") or "").strip()
    if not answer:
        raise RuntimeError(f"M3D service returned empty response: {data}")
    return answer


def _format_m3d_answer(results: List[Dict[str, str]]) -> str:
    if len(results) == 1:
        return results[0]["answer"]
    parts = []
    for i, item in enumerate(results, 1):
        parts.append(f"### 3D Volume {i} (`{item['vid']}`)\n\n{item['answer']}")
    return "\n\n".join(parts)


# ---------- APIs ----------
@app.get("/sessions")
def get_sessions():
    conn = _db_connect()
    c = conn.cursor()
    c.execute(
        """
        SELECT s.id, s.title,
               (SELECT m.model FROM messages m WHERE m.session_id = s.id ORDER BY m.id ASC LIMIT 1),
               EXISTS(
                   SELECT 1 FROM messages m3
                   WHERE m3.session_id = s.id
                     AND m3.role = 'user'
                     AND m3.images_json IS NOT NULL
                     AND m3.images_json != '[]'
               )
        FROM sessions s
        ORDER BY (SELECT MAX(m2.id) FROM messages m2 WHERE m2.session_id = s.id) DESC
        LIMIT 100
        """
    )
    rows = c.fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "msgs": [], "first_model": r[2], "has_images": bool(r[3])} for r in rows]


@app.get("/models")
def get_models():
    with _model_registry_state_lock:
        items = list(MODELS.items())
        dm = (
            DEMO_DEFAULT_MODEL
            if DEMO_DEFAULT_MODEL in MODELS
            else (items[0][0] if items else None)
        )
        items.sort(key=lambda kv: (0 if kv[0] == dm else 1, kv[0]))
        models = []
        for name, cfg in items:
            models.append(
                {
                    "name": name,
                    "path": cfg.model_id or cfg.name,
                    "display_name": MODEL_DISPLAY_NAME_OVERRIDES.get(name, cfg.name),
                    "supports_think": cfg.supports_think,
                    "default_think": cfg.default_think,
                    "recommended_params_instruct": cfg.recommended_params_instruct,
                    "recommended_params_think": cfg.recommended_params_think,
                    "recommended_max_tokens": cfg.recommended_max_tokens,
                    "recommended_max_tokens_think": cfg.recommended_max_tokens_think,
                    "benchmark_max_tokens": cfg.benchmark_max_tokens,
                }
            )
        return {
            "models": models,
            "default_model": dm,
            "vllm_external_base": None,
            "vllm_spawn_managed": False,
            "backend": "vllm",
        }


def _model_config_write_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ModelConfigValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, RegistryConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail="模型配置持久化失败")


def _existing_model_record(name: str) -> Optional[Dict[str, Any]]:
    runtime_record = RUNTIME_MODEL_REGISTRY.get(name)
    if runtime_record is not None:
        return runtime_record
    builtin = BUILTIN_MODELS.get(name)
    if builtin is None:
        return None
    return _model_record_from_endpoint(
        name,
        builtin,
        BUILTIN_MODEL_DISPLAY_NAME_OVERRIDES.get(name, builtin.name),
    )


def _ensure_display_name_available(
    display_name: str,
    *,
    exclude_name: Optional[str] = None,
) -> None:
    normalized = display_name.strip().casefold()
    for name, cfg in MODELS.items():
        if name == exclude_name:
            continue
        existing_display_name = MODEL_DISPLAY_NAME_OVERRIDES.get(name, cfg.name)
        if existing_display_name.strip().casefold() == normalized:
            raise HTTPException(status_code=409, detail="显示名已存在")


@app.get("/model-configs")
def get_model_configs():
    with _model_registry_state_lock:
        items = list(MODELS.items())
        items.sort(
            key=lambda item: (
                0 if item[0] == DEMO_DEFAULT_MODEL else 1,
                item[0],
            )
        )
        models = [_public_model_config(name, cfg) for name, cfg in items]
    return {
        "models": models,
        "registry_persistence": "file",
        "registry_file_configured": True,
    }


@app.post("/model-configs")
def create_model_config(payload: Any = Body(...)):
    try:
        config = prepare_public_model_config_create(payload)
    except ModelConfigValidationError as exc:
        raise _model_config_write_error(exc) from exc

    with _model_registry_state_lock:
        _ensure_display_name_available(config["display_name"])
        for attempt in range(16):
            name = (
                config["name"]
                if attempt == 0
                else generate_runtime_model_name(config["display_name"])
            )
            if name in MODELS or name in VLLM_MODEL_SPECS:
                continue
            candidate = {**config, "name": name}
            try:
                RUNTIME_MODEL_REGISTRY.create(candidate)
            except RegistryConflictError:
                continue
            except Exception as exc:
                raise _model_config_write_error(exc) from exc
            _refresh_model_registry_state()
            return _public_model_config(name, MODELS[name])
        raise HTTPException(
            status_code=409,
            detail="无法生成唯一内部模型标识，请重试",
        )


@app.put("/model-configs/{name}")
def update_model_config(name: str, payload: Any = Body(...)):
    try:
        safe_name = validate_model_name(name)
    except ModelConfigValidationError as exc:
        raise _model_config_write_error(exc) from exc

    with _model_registry_state_lock:
        existing = _existing_model_record(safe_name)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"模型 {safe_name} 不存在")
        try:
            updated = apply_model_config_update(
                existing,
                payload,
                expected_name=safe_name,
            )
        except ModelConfigValidationError as exc:
            raise _model_config_write_error(exc) from exc
        _ensure_display_name_available(
            updated["display_name"],
            exclude_name=safe_name,
        )
        try:
            RUNTIME_MODEL_REGISTRY.upsert(updated)
            _refresh_model_registry_state()
        except Exception as exc:
            raise _model_config_write_error(exc) from exc
        return _public_model_config(safe_name, MODELS[safe_name])


@app.delete("/model-configs/{name}")
def delete_model_config(name: str):
    try:
        safe_name = validate_model_name(name)
    except ModelConfigValidationError as exc:
        raise _model_config_write_error(exc) from exc

    with _model_registry_state_lock:
        runtime_record = RUNTIME_MODEL_REGISTRY.get(safe_name)
        if safe_name in BUILTIN_MODELS:
            if runtime_record is None:
                raise HTTPException(status_code=400, detail="内置模型不可删除")
            try:
                RUNTIME_MODEL_REGISTRY.delete(safe_name)
                _refresh_model_registry_state()
            except Exception as exc:
                raise _model_config_write_error(exc) from exc
            return {
                "status": "reset",
                "model": _public_model_config(safe_name, MODELS[safe_name]),
            }
        if runtime_record is None:
            raise HTTPException(status_code=404, detail=f"模型 {safe_name} 不存在")
        try:
            RUNTIME_MODEL_REGISTRY.delete(safe_name)
            _refresh_model_registry_state()
        except Exception as exc:
            raise _model_config_write_error(exc) from exc
        return {
            "status": "deleted",
            "name": safe_name,
            "internal_id": safe_name,
        }


def _sanitize_model_test_text(
    text: str,
    *api_keys: Optional[str],
) -> str:
    sanitized = text
    for api_key in api_keys:
        if api_key:
            sanitized = sanitized.replace(api_key, "[redacted]")
    return sanitized[:512]


@app.post("/model-configs/test")
def test_model_config_connection(payload: Any = Body(...)):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    allowed_fields = {"name", "internal_id", "api_base", "model_id", "api_key"}
    unknown = set(payload) - allowed_fields
    if unknown:
        names = ", ".join(sorted(str(item) for item in unknown))
        raise HTTPException(status_code=400, detail=f"请求体含未知字段：{names}")

    identifier_fields = {"name", "internal_id"} & set(payload)
    if identifier_fields:
        if len(identifier_fields) != 1 or len(payload) != 1:
            raise HTTPException(
                status_code=400,
                detail="按 internal_id 测试时不能同时提供其他字段",
            )
        try:
            identifier_field = next(iter(identifier_fields))
            name = validate_model_name(payload[identifier_field])
        except ModelConfigValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        cfg = MODELS.get(name)
        if cfg is None:
            raise HTTPException(status_code=404, detail=f"模型 {name} 不存在")
        api_base = cfg.api_base
        model_id = cfg.model_id
        api_key = cfg.api_key
    else:
        missing = {"api_base", "model_id"} - set(payload)
        if missing:
            names = ", ".join(sorted(missing))
            raise HTTPException(status_code=400, detail=f"请求体缺少字段：{names}")
        try:
            api_base = normalize_api_base(payload["api_base"])
            model_id = validate_model_id(payload["model_id"])
            api_key = validate_api_key(payload.get("api_key"))
        except ModelConfigValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    started = time.perf_counter()
    effective_api_key = _effective_api_key(api_key)
    try:
        available_model_ids = _request_model_ids(
            api_base,
            timeout_sec=5,
            api_key=api_key,
        )
        matched = model_id in available_model_ids
        error = None if matched else "model_id 未出现在 /models 响应中"
        ok = matched
    except Exception as exc:
        available_model_ids = []
        matched = False
        ok = False
        error = _sanitize_model_test_text(
            f"/models 请求失败：{type(exc).__name__}: {exc}",
            api_key,
            effective_api_key,
        )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    safe_model_ids = [
        _sanitize_model_test_text(item, api_key, effective_api_key)
        for item in available_model_ids
    ]
    return {
        "ok": ok,
        "latency_ms": latency_ms,
        "available_model_ids": safe_model_ids,
        "matched": matched,
        "error": error,
    }


def _parse_string_array_field(raw: str, field_name: str) -> List[str]:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"{field_name} 必须是 JSON 字符串数组") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise HTTPException(status_code=400, detail=f"{field_name} 必须是 JSON 字符串数组")
    return value


def _raise_attachment_http_error(exc: Exception) -> None:
    if isinstance(exc, AttachmentLimitError):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, AttachmentNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, AttachmentValidationError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise exc


def _extract_live_batch_ids(attachments_json: Any) -> List[str]:
    """从消息 attachments_json 中提取仍指向真实缓存的 batch_id。"""

    if not attachments_json:
        return []
    try:
        payload = json.loads(attachments_json) if isinstance(attachments_json, str) else attachments_json
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []

    batch_ids: List[str] = []
    for item in payload:
        if isinstance(item, str):
            batch_id = item
            cache_deleted = False
        elif isinstance(item, dict):
            batch_id = str(item.get("batch_id") or "")
            cache_deleted = bool(item.get("cache_deleted"))
        else:
            continue
        if cache_deleted or not _BATCH_ID_RE.fullmatch(batch_id):
            continue
        if batch_id not in batch_ids:
            batch_ids.append(batch_id)
    return batch_ids


def _load_batch_session_refs(conn: sqlite3.Connection) -> Dict[str, List[str]]:
    rows = conn.execute(
        "SELECT session_id, attachments_json FROM messages "
        "WHERE attachments_json IS NOT NULL AND attachments_json != ''"
    ).fetchall()
    refs: Dict[str, List[str]] = {}
    for session_id, attachments_json in rows:
        if not session_id:
            continue
        for batch_id in _extract_live_batch_ids(attachments_json):
            sessions = refs.setdefault(batch_id, [])
            if session_id not in sessions:
                sessions.append(session_id)
    return refs


def _tombstone_attachments_payload(attachments_json: Any, deleted_ids: set) -> Optional[str]:
    if not attachments_json:
        return None
    try:
        payload = json.loads(attachments_json) if isinstance(attachments_json, str) else attachments_json
    except (TypeError, json.JSONDecodeError):
        return attachments_json if isinstance(attachments_json, str) else json.dumps(
            attachments_json, ensure_ascii=False
        )
    if not isinstance(payload, list):
        return attachments_json if isinstance(attachments_json, str) else json.dumps(
            attachments_json, ensure_ascii=False
        )

    changed = False
    next_payload: List[Any] = []
    for item in payload:
        if isinstance(item, str):
            batch_id = item
            if batch_id in deleted_ids:
                next_payload.append({"batch_id": batch_id, "cache_deleted": True})
                changed = True
            else:
                next_payload.append(item)
            continue
        if isinstance(item, dict):
            batch_id = str(item.get("batch_id") or "")
            if batch_id in deleted_ids and not item.get("cache_deleted"):
                next_payload.append({"batch_id": batch_id, "cache_deleted": True})
                changed = True
            else:
                next_payload.append(item)
            continue
        next_payload.append(item)
    if not changed:
        return attachments_json if isinstance(attachments_json, str) else json.dumps(
            attachments_json, ensure_ascii=False
        )
    return json.dumps(next_payload, ensure_ascii=False)


def _purge_attachment_refs(conn: sqlite3.Connection, batch_ids: Sequence[str]) -> int:
    deleted_ids = {batch_id for batch_id in batch_ids if _BATCH_ID_RE.fullmatch(batch_id or "")}
    if not deleted_ids:
        return 0
    rows = conn.execute(
        "SELECT id, attachments_json FROM messages "
        "WHERE attachments_json IS NOT NULL AND attachments_json != ''"
    ).fetchall()
    updated = 0
    for message_id, attachments_json in rows:
        next_payload = _tombstone_attachments_payload(attachments_json, deleted_ids)
        if next_payload == attachments_json:
            continue
        conn.execute(
            "UPDATE messages SET attachments_json = ? WHERE id = ?",
            (next_payload, message_id),
        )
        updated += 1
    return updated


def _batch_age_seconds(batch: Dict[str, Any]) -> float:
    created_at = str(batch.get("created_at") or "").strip()
    if created_at:
        try:
            normalized = created_at.replace("Z", "+00:00")
            created = datetime.fromisoformat(normalized)
            if created.tzinfo is None:
                age = datetime.now() - created
            else:
                age = datetime.now(created.tzinfo) - created
            return max(0.0, age.total_seconds())
        except ValueError:
            pass
    modified_at = batch.get("_modified_at")
    try:
        return max(0.0, time.time() - float(modified_at))
    except (TypeError, ValueError):
        return float("inf")


def _build_attachment_cache_inventory() -> Dict[str, Any]:
    with ATTACHMENT_CACHE_LOCK:
        conn = _db_connect()
        try:
            refs = _load_batch_session_refs(conn)
            stored_batches = ATTACHMENT_SERVICE.list_stored_batches()
            orphan_ids: List[str] = []
            protected_orphan_count = 0
            for batch in stored_batches:
                batch_id = batch["batch_id"]
                if batch_id in refs:
                    continue
                if _batch_age_seconds(batch) < ATTACHMENT_ORPHAN_GRACE_SEC:
                    protected_orphan_count += 1
                    continue
                orphan_ids.append(batch_id)

            orphan_deleted = {"deleted_count": 0, "deleted_bytes": 0}
            if orphan_ids:
                orphan_deleted = ATTACHMENT_SERVICE.delete_batches(orphan_ids)
                if orphan_deleted["deleted_count"]:
                    _purge_attachment_refs(conn, orphan_ids)
                    conn.commit()

            remaining = ATTACHMENT_SERVICE.list_stored_batches()
            size_by_id = {
                item["batch_id"]: int(item.get("size_bytes") or 0)
                for item in remaining
            }
            total_bytes = sum(size_by_id.values())
            session_map: Dict[str, List[Dict[str, Any]]] = {}
            for batch in remaining:
                batch_id = batch["batch_id"]
                session_ids = refs.get(batch_id) or []
                if not session_ids:
                    continue
                public_batch = {
                    "batch_id": batch_id,
                    "created_at": batch.get("created_at") or "",
                    "size_bytes": int(batch.get("size_bytes") or 0),
                    "referenced_session_ids": list(session_ids),
                    "manifest": batch.get("manifest") or {},
                }
                for session_id in session_ids:
                    session_map.setdefault(session_id, []).append(public_batch)

            title_by_id: Dict[str, str] = {}
            if session_map:
                placeholders = ",".join("?" for _ in session_map)
                title_rows = conn.execute(
                    f"SELECT id, title FROM sessions WHERE id IN ({placeholders})",
                    tuple(session_map.keys()),
                ).fetchall()
                title_by_id = {
                    str(session_id): str(title or "")
                    for session_id, title in title_rows
                }

            sessions = [
                {
                    "session_id": session_id,
                    "title": title_by_id.get(session_id) or "",
                    "batches": batches,
                    "batch_count": len(batches),
                    "size_bytes": sum(int(item.get("size_bytes") or 0) for item in batches),
                }
                for session_id, batches in sorted(
                    session_map.items(),
                    key=lambda item: (
                        (title_by_id.get(item[0]) or "").casefold(),
                        item[0],
                    ),
                )
            ]
            return {
                "total_bytes": total_bytes,
                "batch_count": len(size_by_id),
                "session_count": len(sessions),
                "protected_orphan_count": protected_orphan_count,
                "orphans_deleted": orphan_deleted,
                "sessions": sessions,
            }
        finally:
            conn.close()


def _parse_cache_delete_payload(payload: Any) -> List[str]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    if set(payload) != {"batch_ids"}:
        raise HTTPException(status_code=400, detail="请求体只允许且必须包含 batch_ids 字段")
    batch_ids = payload["batch_ids"]
    if not isinstance(batch_ids, list) or any(not isinstance(item, str) for item in batch_ids):
        raise HTTPException(status_code=400, detail="batch_ids 必须是字符串数组")
    if len(batch_ids) == 0:
        raise HTTPException(status_code=400, detail="batch_ids 不能为空")
    if len(batch_ids) > ATTACHMENT_CACHE_DELETE_MAX:
        raise HTTPException(
            status_code=400,
            detail=f"单次最多删除 {ATTACHMENT_CACHE_DELETE_MAX} 个附件批次",
        )
    unique_ids: List[str] = []
    for batch_id in batch_ids:
        if not _BATCH_ID_RE.fullmatch(batch_id):
            raise HTTPException(status_code=400, detail=f"batch_id 格式非法：{batch_id}")
        if batch_id not in unique_ids:
            unique_ids.append(batch_id)
    return unique_ids





_RUNTIME_ATTACHMENT_CONFIG_FIELDS = (
    "max_file_bytes",
    "max_batch_bytes",
    "max_files",
    "max_depth",
    "max_text_chars",
    "max_chat_summary_chars",
    "max_chat_batches",
    "max_dicom_frames_per_file",
    "max_dicom_model_images",
    "max_image_long_side",
    "max_history_images",
)
_RUNTIME_ATTACHMENT_UPDATE_FIELDS = frozenset(
    {
        "max_dicom_frames_per_file",
        "max_dicom_model_images",
        "max_image_long_side",
        "max_history_images",
    }
)


def _runtime_config_response(config: IngestionConfig) -> Dict[str, Any]:
    return {
        "attachments": {
            field_name: getattr(config, field_name)
            for field_name in _RUNTIME_ATTACHMENT_CONFIG_FIELDS
        },
        "persistence": "process_runtime",
    }


def _parse_runtime_config_update(payload: Any) -> Dict[str, int]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    if set(payload) != {"attachments"}:
        raise HTTPException(
            status_code=400,
            detail="请求体只允许且必须包含 attachments 字段",
        )

    attachments = payload["attachments"]
    if not isinstance(attachments, dict):
        raise HTTPException(status_code=400, detail="attachments 必须是 JSON 对象")
    unknown_fields = set(attachments) - _RUNTIME_ATTACHMENT_UPDATE_FIELDS
    if unknown_fields:
        names = ", ".join(sorted(str(item) for item in unknown_fields))
        raise HTTPException(status_code=400, detail=f"attachments 含未知字段：{names}")
    return dict(attachments)


@app.get("/runtime-config")
def get_runtime_config():
    """返回仅在当前后端进程内生效的附件配置。"""

    return _runtime_config_response(ATTACHMENT_SERVICE.get_runtime_config())


@app.put("/runtime-config")
def update_runtime_config(payload: Any = Body(...)):
    """原子更新图像/DICOM 预算；后端重启后恢复环境变量默认值。"""

    updates = _parse_runtime_config_update(payload)
    try:
        config = ATTACHMENT_SERVICE.update_runtime_config(**updates)
    except AttachmentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _runtime_config_response(config)


@app.post("/attachments/parse")
async def parse_attachments(
    files: List[UploadFile] = File(...),
    rel_paths: str = Form(...),
):
    relative_paths = _parse_string_array_field(rel_paths, "rel_paths")
    try:
        manifest = await ATTACHMENT_SERVICE.parse_uploads(files, relative_paths)
    except (AttachmentLimitError, AttachmentValidationError) as exc:
        _raise_attachment_http_error(exc)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"附件批次处理失败：{type(exc).__name__}") from exc
    return manifest.to_public_dict()


@app.get("/attachments/cache")
def get_attachment_cache():
    """扫描附件缓存、清理过期孤儿批次，并按会话分组返回占用信息。"""

    try:
        return _build_attachment_cache_inventory()
    except (AttachmentLimitError, AttachmentNotFoundError, AttachmentValidationError) as exc:
        _raise_attachment_http_error(exc)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"附件缓存扫描失败：{type(exc).__name__}",
        ) from exc


@app.post("/attachments/cache/delete")
def delete_attachment_cache(payload: Any = Body(...)):
    """删除指定附件批次，并清理消息中的 attachments_json 引用。"""

    batch_ids = _parse_cache_delete_payload(payload)
    with ATTACHMENT_CACHE_LOCK:
        conn = _db_connect()
        try:
            refs = _load_batch_session_refs(conn)
            shared_batches = [
                {
                    "batch_id": batch_id,
                    "referenced_session_ids": list(refs.get(batch_id) or []),
                }
                for batch_id in batch_ids
                if len(refs.get(batch_id) or []) > 1
            ]
            deleted = ATTACHMENT_SERVICE.delete_batches(batch_ids)
            messages_updated = _purge_attachment_refs(conn, batch_ids)
            conn.commit()
        except (AttachmentLimitError, AttachmentNotFoundError, AttachmentValidationError) as exc:
            conn.rollback()
            _raise_attachment_http_error(exc)
        except Exception as exc:
            conn.rollback()
            raise HTTPException(
                status_code=500,
                detail=f"附件缓存删除失败：{type(exc).__name__}",
            ) from exc
        finally:
            conn.close()
    inventory = _build_attachment_cache_inventory()
    return {
        "deleted_count": deleted["deleted_count"],
        "deleted_bytes": deleted["deleted_bytes"],
        "messages_updated": messages_updated,
        "shared_batches": shared_batches,
        "cache": inventory,
    }



@app.get("/attachments/{batch_id}")
def get_attachment_batch(batch_id: str):
    try:
        return ATTACHMENT_SERVICE.load_manifest(batch_id).to_public_dict()
    except (AttachmentNotFoundError, AttachmentValidationError) as exc:
        _raise_attachment_http_error(exc)


@app.get("/attachments/{batch_id}/preview/{artifact_id}")
def get_attachment_preview(
    batch_id: str,
    artifact_id: str,
    frame: int = Query(default=0, ge=0, le=512),
):
    try:
        preview = ATTACHMENT_SERVICE.get_preview(
            batch_id,
            artifact_id,
            frame_index=frame,
        )
    except (AttachmentNotFoundError, AttachmentValidationError) as exc:
        _raise_attachment_http_error(exc)
    if preview.kind == "text":
        return {
            "kind": "text",
            "text": preview.text or "",
            "frame_index": preview.frame_index,
            "frame_count": preview.frame_count,
        }
    return FileResponse(
        path=str(preview.path),
        media_type=preview.media_type,
        filename=preview.path.name if preview.path else None,
        headers={
            "X-Preview-Frame": str(preview.frame_index),
            "X-Preview-Count": str(preview.frame_count),
            "Access-Control-Expose-Headers": "X-Preview-Frame, X-Preview-Count",
        },
    )


@app.get("/history/{session_id}")
def get_history(session_id: str, limit: int = Query(default=100, ge=1, le=500), thumb: bool = Query(default=True)):
    conn = _db_connect()
    c = conn.cursor()
    c.execute(
        "SELECT role, content, images_json, model, use_system_prompt, enable_think, enable_rag, rag_sources_json, task_mode, attachments_json "
        "FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
        (session_id, limit),
    )
    rows = list(reversed(c.fetchall()))
    conn.close()

    translations = _get_cached_translations([r[1] for r in rows if r[1]])
    out = []
    for r in rows:
        images = json.loads(r[2]) if r[2] else None
        if images and thumb:
            images = [base64_to_thumbnail(u) for u in images]
        attachments = None
        if r[9]:
            try:
                attachments = json.loads(r[9])
            except Exception:
                attachments = []
        msg = {
            "role": r[0],
            "content": r[1],
            "images": images,
            "image": images[0] if images else None,
            "model": r[3],
            "translation": translations.get(r[1]),
            "attachments": attachments,
        }
        if r[0] == "assistant":
            msg["use_system_prompt"] = bool(r[4]) if r[4] is not None else None
            msg["enable_think"] = bool(r[5]) if r[5] is not None else None
            msg["enable_rag"] = bool(r[6]) if r[6] is not None else None
            msg["task_mode"] = r[8] if r[8] is not None else None
            if r[7]:
                try:
                    msg["rag_sources"] = json.loads(r[7])
                except Exception:
                    msg["rag_sources"] = []
        out.append(msg)
    return out


@app.post("/chat")
async def chat(
    background_tasks: BackgroundTasks,
    prompt: str = Form(...),
    session_id: str = Form(...),
    model: str = Form(...),
    image: List[UploadFile] = File(default=[]),
    max_tokens: int = Form(32768),
    temperature: float = Form(0.7),
    top_p: float = Form(0.8),
    top_k: int = Form(20),
    min_p: float = Form(0.0),
    presence_penalty: float = Form(1.5),
    frequency_penalty: float = Form(0.0),
    repetition_penalty: float = Form(1.0),
    stream: bool = Form(False),
    use_system_prompt: bool = Form(True),
    enable_think: bool = Form(False),
    enable_rag: bool = Form(False),
    rag_top_k: int = Form(3),
    rag_corpus: str = Form("war_trauma"),
    rag_describe_first: bool = Form(False),
    seed: Optional[int] = Form(None),
    task_mode: str = Form("general"),
    volume_vids: str = Form(""),
    attachment_batch_ids: str = Form("[]"),
):
    if model not in MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")
    cfg = MODELS[model]
    m3d_vids = _parse_volume_vids(volume_vids)

    requested_batch_ids = _parse_string_array_field(attachment_batch_ids, "attachment_batch_ids")
    attachment_config = ATTACHMENT_SERVICE.get_runtime_config()
    try:
        attachment_context, attachment_snapshots, _attachment_warnings = ATTACHMENT_SERVICE.build_chat_context(
            requested_batch_ids,
            config_snapshot=attachment_config,
        )
        dicom_image_paths, collection_warnings = ATTACHMENT_SERVICE.collect_model_images(
            requested_batch_ids,
            config_snapshot=attachment_config,
        )
    except (AttachmentLimitError, AttachmentNotFoundError, AttachmentValidationError) as exc:
        _raise_attachment_http_error(exc)

    has_dicom, available_dicom_images = _dicom_snapshot_stats(attachment_snapshots)
    dicom_model_images: List[str] = []
    image_read_warnings: List[str] = []
    if not m3d_vids:
        for index, image_path in enumerate(dicom_image_paths, 1):
            data_url = _model_image_path_to_data_url(image_path)
            if data_url:
                dicom_model_images.append(data_url)
            else:
                image_read_warnings.append(
                    f"DICOM 派生图第 {index} 张读取失败，已跳过"
                )
    attachment_warnings = _dedupe_messages(
        [*_attachment_warnings, *collection_warnings, *image_read_warnings]
    )
    if has_dicom and m3d_vids:
        attachment_warnings = _dedupe_messages(
            [
                *attachment_warnings,
                "M3D 3D 分支不接收 2D DICOM 派生图；本次仅向 M3D 传递 DICOM 元数据和文本摘要",
            ]
        )
    if has_dicom:
        attachment_context = _append_dicom_input_note(
            attachment_context,
            available_count=available_dicom_images,
            injected_count=0 if m3d_vids else len(dicom_model_images),
            total_limit=attachment_config.max_dicom_model_images,
            warnings=attachment_warnings,
            max_chars=attachment_config.max_chat_summary_chars,
            m3d_mode=bool(m3d_vids),
        )
    model_prompt = prompt
    if attachment_context:
        model_prompt = f"{prompt.rstrip()}\n\n{attachment_context}" if prompt.strip() else attachment_context

    # session & user msg persistence
    conn = _db_connect()
    c = conn.cursor()
    c.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
    if not c.fetchone():
        c.execute("INSERT INTO sessions (id, title) VALUES (?, ?)", (session_id, _simple_title(prompt)))
        conn.commit()

    direct_image_urls: List[str] = []
    for img_file in image:
        raw = await img_file.read()
        pil = process_image(raw)
        if pil is not None:
            direct_image_urls.append(pil_to_base64(pil))
    model_input_images = [*direct_image_urls, *dicom_model_images]

    # images_json 仅保存用户直接上传图；DICOM 派生图由 attachments_json/manifest 恢复，
    # 避免在 SQLite 中重复持久化大体积 base64。
    c.execute(
        "INSERT INTO messages (session_id, role, content, images_json, model, attachments_json) VALUES (?, ?, ?, ?, ?, ?)",
        (
            session_id,
            "user",
            prompt,
            json.dumps(direct_image_urls) if direct_image_urls else None,
            model,
            json.dumps(attachment_snapshots, ensure_ascii=False) if attachment_snapshots else None,
        ),
    )
    conn.commit()
    conn.close()

    if session_id not in session_context:
        session_context[session_id] = []
    ctx = session_context[session_id]
    ctx.append({"role": "user", "text": model_prompt, "images": model_input_images})
    is_first_turn = len(ctx) <= 1

    if m3d_vids:
        m3d_question = model_prompt or "Please describe the findings in this 3D medical image."
        m3d_max_tokens = min(max(int(max_tokens), 64), 512)

        def run_m3d_once() -> str:
            results: List[Dict[str, str]] = []
            for vid in m3d_vids:
                answer = _call_m3d_service(vid, m3d_question, max_new_tokens=m3d_max_tokens)
                results.append({"vid": vid, "answer": answer})
            return _format_m3d_answer(results)

        if stream:
            _cancel_flags[session_id] = False

            def m3d_stream_gen():
                full_text = ""
                had_error = False
                if attachment_warnings:
                    yield (
                        "data: "
                        + json.dumps(
                            {"attachment_warnings": attachment_warnings},
                            ensure_ascii=False,
                        )
                        + "\n\n"
                    )
                try:
                    if not _cancel_flags.get(session_id, False):
                        full_text = run_m3d_once()
                        yield f"data: {json.dumps({'token': full_text}, ensure_ascii=False)}\n\n"
                except M3DServiceUnavailable:
                    # 按需开启模式下服务未启动：作为普通气泡返回友好提示，不写库
                    _cancel_flags.pop(session_id, None)
                    if ctx and ctx[-1].get("role") == "user":
                        ctx.pop()
                    yield f"data: {json.dumps({'token': M3D_UNAVAILABLE_HINT}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                except Exception as e:
                    had_error = True
                    yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"

                _cancel_flags.pop(session_id, None)
                if not had_error:
                    conn2 = _db_connect()
                    conn2.execute(
                        "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, enable_rag, rag_sources_json, task_mode) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            session_id,
                            "assistant",
                            full_text,
                            None,
                            "M3D-LaMed-Phi-3-4B",
                            int(use_system_prompt),
                            0,
                            int(enable_rag),
                            None,
                            task_mode or None,
                        ),
                    )
                    conn2.commit()
                    conn2.close()
                    ctx.append({"role": "assistant", "text": full_text})
                    if len(ctx) > 20:
                        session_context[session_id] = ctx[-20:]
                    if is_first_turn:
                        background_tasks.add_task(lambda: None)
                else:
                    if ctx and ctx[-1].get("role") == "user":
                        ctx.pop()

                yield "data: [DONE]\n\n"

            return StreamingResponse(
                m3d_stream_gen(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        try:
            answer = run_m3d_once()
        except M3DServiceUnavailable:
            if ctx and ctx[-1].get("role") == "user":
                ctx.pop()
            return {
                "response": M3D_UNAVAILABLE_HINT,
                "processed_image": None,
                "rag_sources": [],
                "volume_vids": m3d_vids,
                "attachment_warnings": attachment_warnings,
            }
        except Exception as e:
            if ctx and ctx[-1].get("role") == "user":
                ctx.pop()
            raise HTTPException(status_code=500, detail=f"M3D inference failed: {e}")

        conn3 = _db_connect()
        conn3.execute(
            "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, enable_rag, rag_sources_json, task_mode) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                "assistant",
                answer,
                None,
                "M3D-LaMed-Phi-3-4B",
                int(use_system_prompt),
                0,
                int(enable_rag),
                None,
                task_mode or None,
            ),
        )
        conn3.commit()
        conn3.close()
        ctx.append({"role": "assistant", "text": answer})
        if len(ctx) > 20:
            session_context[session_id] = ctx[-20:]
        return {
            "response": answer,
            "processed_image": None,
            "rag_sources": [],
            "volume_vids": m3d_vids,
            "attachment_warnings": attachment_warnings,
        }

    _set_backend_status(loading=True, error="")
    try:
        model_id = _ensure_vllm_for_model(model)
        _set_backend_status(current_model=model, loading=False, error="")
    except Exception as e:
        if ctx and ctx[-1].get("role") == "user":
            ctx.pop()
        _set_backend_status(loading=False, error=str(e))
        raise HTTPException(status_code=500, detail=f"Resolve model failed: {e}")
    client = _get_client(cfg.api_base, cfg.api_key)

    rag_sources: List[Dict[str, Any]] = []
    rag_description: Optional[str] = None
    model_ctx = ctx
    if enable_rag:
        try:
            rag = get_rag_retriever(rag_corpus)
        except HTTPException:
            if ctx and ctx[-1].get("role") == "user":
                ctx.pop()
            raise
        try:
            query_override = None
            if rag_describe_first and model_input_images:
                desc_parts: List[Dict[str, Any]] = []
                for img_url in model_input_images:
                    desc_parts.append({"type": "image_url", "image_url": {"url": img_url}})
                desc_parts.append({"type": "text", "text": RAG_DESCRIBE_PROMPT})
                desc_resp = client.chat.completions.create(
                    model=model_id,
                    messages=[{"role": "user", "content": desc_parts}],
                    max_tokens=200,
                    temperature=0.1,
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                )
                rag_description = (desc_resp.choices[0].message.content or "").strip()
                if rag_description:
                    query_override = rag_description
            rag_sources = rag.retrieve(
                model_prompt,
                image_urls=model_input_images,
                top_k=rag_top_k,
                query_override=query_override,
            )
            augmented_text = rag.build_augmented_prompt(model_prompt, rag_sources)
            model_ctx = [dict(item) for item in ctx]
            model_ctx[-1] = {**model_ctx[-1], "text": augmented_text}
        except Exception as e:
            if ctx and ctx[-1].get("role") == "user":
                ctx.pop()
            raise HTTPException(status_code=500, detail=f"RAG retrieval failed: {e}")

    messages = _build_messages(
        model_ctx,
        use_system_prompt=use_system_prompt,
        enable_think=enable_think,
        task_mode=task_mode,
    )
    extra_body: Dict[str, Any] = {"top_k": int(top_k), "min_p": float(min_p), "repetition_penalty": float(repetition_penalty)}
    if not enable_think:
        extra_body["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        extra_body["chat_template_kwargs"] = {"enable_thinking": True, "thinking_language": "en"}

    spec = (
        VLLM_MODEL_SPECS.get(model)
        if MODEL_CONFIG_SOURCES.get(model) != "runtime_override"
        else None
    )
    model_ctx_len = spec.max_model_len if spec else 32768
    safe_max_tokens = min(int(max_tokens), model_ctx_len - 1024)
    if safe_max_tokens < 64:
        safe_max_tokens = 64
    create_kwargs: Dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "max_tokens": safe_max_tokens,
        "temperature": float(temperature),
        "top_p": float(top_p),
        "presence_penalty": float(presence_penalty),
        "frequency_penalty": float(frequency_penalty),
        "extra_body": extra_body,
    }
    if seed is not None:
        create_kwargs["seed"] = int(seed)

    if stream:
        _cancel_flags[session_id] = False
        _stop_think_flags[session_id] = False

        def stream_gen():
            full_text = ""
            think_open = False
            had_error = False
            try:
                response_meta: Dict[str, Any] = {}
                if attachment_warnings:
                    response_meta["attachment_warnings"] = attachment_warnings
                if enable_rag:
                    response_meta["rag_sources"] = rag_sources
                    if rag_description:
                        response_meta["rag_description"] = rag_description
                if response_meta:
                    yield f"data: {json.dumps(response_meta, ensure_ascii=False)}\n\n"
                for chunk in client.chat.completions.create(stream=True, **create_kwargs):
                    if _cancel_flags.get(session_id, False):
                        break
                    if not chunk or not getattr(chunk, "choices", None):
                        continue
                    delta = getattr(chunk.choices[0], "delta", None)
                    if delta is None:
                        continue

                    reasoning = _decode_reasoning(delta)
                    content = _decode_content(getattr(delta, "content", None))

                    if enable_think:
                        if reasoning:
                            if _stop_think_flags.get(session_id, False):
                                if think_open:
                                    close_tok = "\n</think>\n"
                                    full_text += close_tok
                                    yield f"data: {json.dumps({'token': close_tok})}\n\n"
                                    think_open = False
                            else:
                                if not think_open:
                                    open_tok = "<think>\n"
                                    full_text += open_tok
                                    yield f"data: {json.dumps({'token': open_tok})}\n\n"
                                    think_open = True
                                full_text += reasoning
                                yield f"data: {json.dumps({'token': reasoning})}\n\n"
                        if content:
                            if think_open:
                                close_tok = "\n</think>\n"
                                full_text += close_tok
                                yield f"data: {json.dumps({'token': close_tok})}\n\n"
                                think_open = False
                            full_text += content
                            yield f"data: {json.dumps({'token': content})}\n\n"
                    else:
                        if content:
                            full_text += content
                            yield f"data: {json.dumps({'token': content})}\n\n"
            except Exception as e:
                had_error = True
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

            if think_open:
                close_tok = "\n</think>\n"
                full_text += close_tok
                yield f"data: {json.dumps({'token': close_tok})}\n\n"
                think_open = False

            _cancel_flags.pop(session_id, None)
            _stop_think_flags.pop(session_id, None)

            final = full_text if enable_think else strip_think(full_text)
            if enable_think:
                final = normalize_think_markers(final)
            if not had_error:
                conn2 = _db_connect()
                conn2.execute(
                    "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, enable_rag, rag_sources_json, task_mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        session_id,
                        "assistant",
                        final,
                        None,
                        model,
                        int(use_system_prompt),
                        int(enable_think),
                        int(enable_rag),
                        json.dumps(rag_sources, ensure_ascii=False) if rag_sources else None,
                        task_mode or None,
                    ),
                )
                conn2.commit()
                conn2.close()
                ctx.append({"role": "assistant", "text": strip_think(final)})
                if len(ctx) > 20:
                    session_context[session_id] = ctx[-20:]
                if is_first_turn:
                    background_tasks.add_task(lambda: None)
            else:
                if ctx and ctx[-1].get("role") == "user":
                    ctx.pop()

            yield "data: [DONE]\n\n"

        return StreamingResponse(stream_gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    try:
        resp = client.chat.completions.create(stream=False, **create_kwargs)
        msg = resp.choices[0].message if resp and resp.choices else None
        reasoning = _decode_reasoning(msg)
        content = _decode_content(getattr(msg, "content", None))
        answer = f"<think>\n{reasoning}\n</think>\n{content or ''}".strip() if (enable_think and reasoning) else (content or "")
        if enable_think:
            answer = normalize_think_markers(answer)
    except Exception as e:
        if ctx and ctx[-1].get("role") == "user":
            ctx.pop()
        raise HTTPException(status_code=500, detail=f"Inference failed: {e}")

    final = answer if enable_think else strip_think(answer)
    conn3 = _db_connect()
    conn3.execute(
        "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, enable_rag, rag_sources_json, task_mode) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            session_id,
            "assistant",
            final,
            None,
            model,
            int(use_system_prompt),
            int(enable_think),
            int(enable_rag),
            json.dumps(rag_sources, ensure_ascii=False) if rag_sources else None,
            task_mode or None,
        ),
    )
    conn3.commit()
    conn3.close()
    ctx.append({"role": "assistant", "text": strip_think(final)})
    if len(ctx) > 20:
        session_context[session_id] = ctx[-20:]
    result = {
        "response": final,
        "processed_image": None,
        "rag_sources": rag_sources if enable_rag else [],
        "attachment_warnings": attachment_warnings,
    }
    if rag_description:
        result["rag_description"] = rag_description
    return result


# ---------- 战创伤辅助演示系统 ----------
@app.post("/war-trauma/analyze")
async def war_trauma_analyze(
    scene: str = Form("point_of_injury"),
    description: str = Form(""),
    model: str = Form(""),
    injury_image: List[UploadFile] = File(default=[]),
    ecg_image: List[UploadFile] = File(default=[]),
    dr_image: List[UploadFile] = File(default=[]),
    max_tokens: int = Form(1400),
):
    """战创伤辅助演示：先逐模态流式感知分析（分析+结论），再流式生成结构化处置建议卡片。

    以 SSE 推送事件，事件类型：
      meta / modality_start / token(scope=modality|assessment) /
      modality_done / assessment_start / error / done
    """
    model_name = model if model in MODELS else DEMO_DEFAULT_MODEL
    if model_name not in MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")
    scene_info = WAR_TRAUMA_SCENES.get(scene) or WAR_TRAUMA_SCENES["point_of_injury"]

    async def _read_first(files: List[UploadFile]) -> Optional[str]:
        for f in files or []:
            raw = await f.read()
            pil = process_image(raw)
            if pil is not None:
                return pil_to_base64(pil)
        return None

    modality_images: Dict[str, Optional[str]] = {
        "injury": await _read_first(injury_image),
        "ecg": await _read_first(ecg_image),
        "dr": await _read_first(dr_image),
    }
    present = [(k, v) for k, v in modality_images.items() if v]

    try:
        model_id = _ensure_vllm_for_model(model_name)
        _set_backend_status(current_model=model_name, loading=False, error="")
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"模型不可用（需在线的多模态模型）：{e}")
    cfg = MODELS[model_name]
    client = _get_client(cfg.api_base, cfg.api_key)

    def _sse(obj: Dict[str, Any]) -> str:
        return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"

    def _stream_completion(messages: List[Dict[str, Any]], scope: str, key: Optional[str], max_toks: int, temp: float):
        full = ""
        for chunk in client.chat.completions.create(
            model=model_id,
            messages=messages,
            max_tokens=max_toks,
            temperature=temp,
            stream=True,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        ):
            if not chunk or not getattr(chunk, "choices", None):
                continue
            delta = getattr(chunk.choices[0], "delta", None)
            tok = _decode_content(getattr(delta, "content", None)) if delta is not None else ""
            if tok:
                full += tok
                evt: Dict[str, Any] = {"type": "token", "scope": scope, "token": tok}
                if key:
                    evt["key"] = key
                yield evt, full

    def gen():
        conclusions: List[Dict[str, str]] = []
        yield _sse({
            "type": "meta",
            "model": model_name,
            "scene": scene_info["label"],
            "modalities": [{"key": k, "label": WAR_TRAUMA_MODALITIES[k]["label"]} for k, _ in present],
        })

        # 1) 逐模态感知分析
        for key, img in present:
            minfo = WAR_TRAUMA_MODALITIES[key]
            yield _sse({"type": "modality_start", "key": key, "label": minfo["label"]})
            content = [
                {"type": "image_url", "image_url": {"url": img}},
                {"type": "text", "text": (
                    f"{scene_info['context']}\n\n{minfo['intro']}\n\n{WAR_TRAUMA_MODALITY_INSTRUCTION}"
                )},
            ]
            full = ""
            try:
                for evt, full in _stream_completion(
                    [{"role": "user", "content": content}], scope="modality", key=key, max_toks=448, temp=0.2
                ):
                    yield _sse(evt)
            except Exception as e:
                yield _sse({"type": "error", "key": key, "error": str(e)})
                continue
            conclusion = _extract_conclusion(full)
            conclusions.append({"key": key, "label": minfo["label"], "conclusion": conclusion})
            yield _sse({"type": "modality_done", "key": key, "conclusion": conclusion})

        # 2) 结构化伤情评估与处置建议
        yield _sse({"type": "assessment_start"})
        if conclusions:
            concl_text = "\n".join(f"- {c['label']}：{c['conclusion']}" for c in conclusions)
        else:
            concl_text = "（未提供模态影像，仅依据情况描述）"
        user_text = (
            f"【当前场景】{scene_info['label']}：{scene_info['context']}\n\n"
            f"【情况描述】{(description or '').strip() or '（未提供文字描述）'}\n\n"
            f"【各模态分析结论】\n{concl_text}\n\n"
            f"{WAR_TRAUMA_ASSESSMENT_INSTRUCTION}"
        )
        a_content: List[Dict[str, Any]] = [{"type": "image_url", "image_url": {"url": v}} for _, v in present]
        a_content.append({"type": "text", "text": user_text})
        try:
            for evt, _full in _stream_completion(
                [{"role": "user", "content": a_content}], scope="assessment", key=None,
                max_toks=min(int(max_tokens), 2048), temp=0.3,
            ):
                yield _sse(evt)
        except Exception as e:
            yield _sse({"type": "error", "scope": "assessment", "error": str(e)})

        yield _sse({"type": "done"})
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- management ----------
@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    conn = _db_connect()
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    conn.commit()
    conn.close()
    session_context.pop(session_id, None)
    return {"status": "success"}


@app.put("/session/{session_id}/rename")
def rename_session(session_id: str, new_title: str = Form(...)):
    conn = _db_connect()
    conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (new_title, session_id))
    conn.commit()
    conn.close()
    return {"status": "success"}


LANG_POLICY_UI_LINE = (
    '- **思考语言策略**：当启用思考模式时，必须使用英文进行思考（think）；'
    '若用户问题为中文，最终回答必须使用中文。'
)


def _ensure_prompt_has_lang_policy(prompt_text: str) -> str:
    text = (prompt_text or "").strip()
    if not text:
        return LANG_POLICY_UI_LINE
    if "思考语言策略" in text:
        return text
    marker = '5. **安全底线**：必须在结尾注明"仅供参考，不替代医生诊断"。'
    if marker in text:
        return text.replace(marker, f"{marker}\n{LANG_POLICY_UI_LINE}")
    return f"{text}\n{LANG_POLICY_UI_LINE}"


@app.get("/system-prompt")
def get_system_prompt(task_mode: Optional[str] = Query(default=None)):
    """返回当前生效的 System Prompt。传入 task_mode 时为「基础 SP + 任务追加」（或该任务的运行时覆盖）。"""
    base = _ensure_prompt_has_lang_policy(SYSTEM_PROMPT)
    mode = (task_mode or "").strip() or None
    composed = _compose_system_prompt(base, mode)
    addon = TASK_MODE_PROMPTS.get(mode, "") if mode else ""
    return {
        "prompt": composed,
        "base_prompt": base,
        "addon_prompt": addon,
        "task_mode": mode,
        "is_override": bool(mode and mode in TASK_MODE_SYSTEM_OVERRIDES),
    }


@app.put("/system-prompt")
def update_system_prompt(
    prompt: str = Form(...),
    task_mode: Optional[str] = Form(default=None),
):
    """
    保存 System Prompt。
    - 不传 task_mode：更新全局基础 SYSTEM_PROMPT（影响所有任务的默认合成）。
    - 传 task_mode：将该完整文本存为该任务的运行时覆盖（仅影响该任务；重启后恢复默认合成）。
    """
    global SYSTEM_PROMPT
    text = _ensure_prompt_has_lang_policy(prompt)
    mode = (task_mode or "").strip()
    if mode:
        if mode not in TASK_MODE_PROMPTS and mode not in {m["id"] for m in TASK_MODE_META}:
            raise HTTPException(status_code=400, detail=f"Unknown task_mode: {mode}")
        TASK_MODE_SYSTEM_OVERRIDES[mode] = text
        return {
            "prompt": text,
            "task_mode": mode,
            "is_override": True,
        }
    SYSTEM_PROMPT = text
    return {
        "prompt": SYSTEM_PROMPT,
        "task_mode": None,
        "is_override": False,
    }


# ---------- 多源输入辅助诊疗智能体 ----------
DIAGNOSIS_SYSTEM_PROMPT = (
    "你是「多源输入辅助诊疗智能体系统」的诊疗方案生成模块，由启元实验室研制，面向临床医生辅助决策。\n"
    "你会收到同一个病例的多源结构化摘要（检验报告 / 检查报告 / 病历文书 / 医学影像 / DICOM 等），"
    "以及可选的临床指南/共识检索证据。请综合这些信息，输出一份结构清晰、临床可读、可核查的诊疗方案。\n\n"
    "严格遵守：\n"
    "1. 只依据提供的多源摘要与检索证据推理，不得编造病史、检验值、影像所见或指南条目。\n"
    "2. 区分「明确事实」「推断」「待确认」；不使用「确诊为/一定是」等绝对化措辞，用「考虑/疑似/倾向于」。\n"
    "3. 若关键资料缺失或多源信息冲突，必须在【待确认项】中显式指出。\n"
    "4. 存在危急值或高危征象时，【风险分层与危急提示】必须前置强调。\n"
    "5. 引用检索证据时用 [1][2] 回指其顺序；不得引用未提供的来源。\n\n"
    "必须使用且仅使用以下小标题分节（Markdown 三级标题，缺资料的小节写「暂不足以判断」）：\n"
    "### 【病例综合摘要】\n"
    "### 【主要问题列表】\n"
    "### 【风险分层与危急提示】\n"
    "### 【建议诊断方向】\n"
    "### 【建议检查与补充资料】\n"
    "### 【初步治疗与处置建议】\n"
    "### 【转诊/分级救治建议】\n"
    "### 【待确认项】\n"
    "### 【不确定性声明】\n\n"
    "每节 2-6 条，简洁、结构化、便于前端卡片渲染。默认使用中文。"
)


def _diagnosis_build_user_prompt(
    case_title: str,
    summaries: List[Dict[str, Any]],
    chief_complaint: str,
) -> str:
    lines: List[str] = []
    if case_title:
        lines.append(f"# 病例：{case_title}")
    if chief_complaint:
        lines.append(f"主诉/关注问题：{chief_complaint}")
    lines.append("\n## 多源资料摘要")
    if not summaries:
        lines.append("（暂无已纳入的资料摘要）")
    for i, s in enumerate(summaries, 1):
        label = s.get("label") or s.get("source_type") or f"资料{i}"
        lines.append(f"\n### {i}. {label}")
        summary = (s.get("summary") or "").strip()
        if summary:
            lines.append(summary)
        kf = s.get("key_findings") or []
        if kf:
            lines.append("关键发现：" + "；".join(str(x) for x in kf))
        unc = s.get("uncertainties") or []
        if unc:
            lines.append("该源待确认：" + "；".join(str(x) for x in unc))
    lines.append("\n请依据以上多源资料（及可能附带的检索证据）生成结构化诊疗方案。")
    return "\n".join(lines)


@app.post("/diagnosis/generate-plan")
def diagnosis_generate_plan(
    model: str = Form(""),
    case_title: str = Form(""),
    summaries_json: str = Form("[]"),
    chief_complaint: str = Form(""),
    enable_rag: bool = Form(False),
    rag_top_k: int = Form(3),
    rag_corpus: str = Form("war_trauma"),
    max_tokens: int = Form(1600),
):
    """多源摘要 → （可选 RAG 证据）→ 结构化诊疗方案。返回 plan_markdown + rag_evidence。"""
    model_name = model if model in MODELS else DEMO_DEFAULT_MODEL
    if model_name not in MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")

    try:
        summaries = json.loads(summaries_json) if summaries_json else []
        if not isinstance(summaries, list):
            summaries = []
    except Exception:
        summaries = []

    user_prompt = _diagnosis_build_user_prompt(case_title, summaries, chief_complaint)

    rag_evidence: List[Dict[str, Any]] = []
    if enable_rag:
        try:
            rag = get_rag_retriever(rag_corpus)
            query = chief_complaint.strip() or (
                "；".join(
                    str(x) for s in summaries for x in (s.get("key_findings") or [])
                )[:400]
                or case_title
                or user_prompt[:400]
            )
            sources = rag.retrieve(query, top_k=rag_top_k)
            for idx, s in enumerate(sources, 1):
                title = " · ".join(x for x in [s.get("volume"), s.get("chapter_path")] if x) or f"检索片段 {idx}"
                snippet = (s.get("text") or s.get("contents") or "").strip()
                rag_evidence.append(
                    {
                        "index": idx,
                        "title": title,
                        "snippet": snippet[:500],
                        "score": round(float(s.get("score") or 0.0), 4),
                        "used_in_plan": True,
                    }
                )
            if rag_evidence:
                ev_txt = "\n\n".join(
                    f"[{e['index']}] {e['title']}\n{e['snippet']}" for e in rag_evidence
                )
                user_prompt += f"\n\n## 检索到的临床指南/教材证据\n{ev_txt}"
        except HTTPException:
            raise
        except Exception as e:
            # RAG 不可用时降级为无证据生成，不阻断主链路
            rag_evidence = []
            user_prompt += f"\n\n（注：本次检索证据不可用：{e}）"

    try:
        model_id = _ensure_vllm_for_model(model_name)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Resolve model failed: {e}")

    cfg = MODELS[model_name]
    client = _get_client(cfg.api_base, cfg.api_key)
    safe_max_tokens = max(256, min(int(max_tokens), 3000))
    try:
        resp = client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": DIAGNOSIS_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=safe_max_tokens,
            temperature=0.3,
            top_p=0.8,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        msg = resp.choices[0].message if resp and resp.choices else None
        plan_markdown = strip_think(_decode_content(getattr(msg, "content", None)) if msg else "")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generate plan failed: {e}")

    return {
        "model": model_name,
        "plan_markdown": plan_markdown,
        "rag_evidence": rag_evidence,
    }


# ---------- 多源病例目录解析（HL7 CDA XML / DICOM）----------
# 真实病例目录约定（4 大类顶层目录）：文书资料 / 检查报告 / 检验报告 / 医学影像
DIAGNOSIS_CASES_BASE = os.environ.get(
    "DIAGNOSIS_CASES_BASE", "/ultrafast_share/home/chenchi/data/cases"
)
# 顶层目录名 → 前端资料类型
CASE_CATEGORY_TYPE = {
    "文书资料": "medical_record",
    "检查报告": "exam_report",
    "检验报告": "lab_report",
    "医学影像": "medical_image",
}
_CDA_NOISE = {"无", "None", "", "-", "***", "false", "true", "已审核", "正常访问保密级别", "无备注信息"}


def _cda_localname(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _cda_clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def extract_cda_text(data: bytes, max_items: int = 60, max_chars: int = 2400) -> str:
    """从 HL7 CDA XML 字节中提取可读临床文本（section 叙述 + 结构化 observation 键值）。"""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(data)
    except Exception:
        # 退化：尽力从原始文本抽中文
        txt = data.decode("utf-8", errors="ignore")
        txt = re.sub(r"<[^>]+>", " ", txt)
        return _cda_clean(txt)[:max_chars]

    lines: List[str] = []
    seen = set()

    def add(s: str):
        s = _cda_clean(s)
        if not s or s in _CDA_NOISE or s in seen or s.isdigit():
            return
        if len(s) < 2 and not re.search(r"[0-9]", s):
            return
        seen.add(s)
        lines.append(s)

    for sec in root.iter():
        if _cda_localname(sec.tag) != "section":
            continue
        for t in sec.iter():
            if _cda_localname(t.tag) in ("text", "paragraph", "content", "caption"):
                add("".join(t.itertext()))
        pairs: List[str] = []
        for obs in sec.iter():
            if _cda_localname(obs.tag) != "observation":
                continue
            name = None
            val = None
            unit = None
            for c in obs:
                lc = _cda_localname(c.tag)
                if lc == "code":
                    name = c.get("displayName")
                if lc == "value":
                    val = c.get("value") if c.get("value") is not None else "".join(c.itertext()).strip()
                    unit = c.get("unit")
            if val and _cda_clean(val) not in _CDA_NOISE and name not in (
                None, "检验项目代码", "标本状态", "检验结果代码", "标本类别", "操作次数",
            ):
                pairs.append(f"{name}:{_cda_clean(val)}{unit or ''}")
        if pairs:
            add("；".join(pairs[:40]))

    body = "\n".join(lines[:max_items])
    return body[:max_chars]


def _case_label_from_filename(name: str) -> str:
    """110000_01_01_0001_X光检查_90662312.xml -> X光检查"""
    stem = re.sub(r"\.[^.]+$", "", name)
    stem = re.sub(r"^\d+_\d+_\d+_\d+_", "", stem)  # 去 caseid 前缀
    stem = re.sub(r"_\d+$", "", stem)  # 去尾部序号/流水号
    return stem or name


def _safe_case_dir(case_id: str) -> str:
    if not re.fullmatch(r"[\w\-]+", case_id or ""):
        raise HTTPException(status_code=400, detail="Illegal case_id")
    path = os.path.join(DIAGNOSIS_CASES_BASE, case_id)
    if not os.path.isdir(path):
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return path


def _parse_case_dir(case_dir: str) -> Dict[str, Any]:
    """解析一个病例目录为 sources + summaries（DICOM/心电波形按子目录聚合降级）。"""
    sources: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []
    sid = 0

    def new_id() -> str:
        nonlocal sid
        sid += 1
        return f"cda_{sid}"

    # 文书 / 检查 / 检验：逐 XML 解析
    for cat in ("文书资料", "检查报告", "检验报告"):
        d = os.path.join(case_dir, cat)
        if not os.path.isdir(d):
            continue
        stype = CASE_CATEGORY_TYPE[cat]
        for fn in sorted(os.listdir(d)):
            if fn.startswith(".") or not fn.lower().endswith(".xml"):
                continue
            fid = new_id()
            label = _case_label_from_filename(fn)
            try:
                with open(os.path.join(d, fn), "rb") as f:
                    text = extract_cda_text(f.read())
                status = "parsed"
            except Exception as e:
                text = f"（解析失败：{e}）"
                status = "failed"
            sources.append({"id": fid, "type": stype, "filename": fn, "status": status, "included": status == "parsed",
                            "rel": f"{cat}/{fn}", "view_kind": "text"})
            summaries.append({
                "source_id": fid, "source_type": stype,
                "label": f"{cat}：{label}",
                "summary": text or "（未提取到正文）",
                "key_findings": [], "uncertainties": [] if status == "parsed" else ["解析失败"],
                "confidence": "high" if status == "parsed" else "low",
            })

    # 医学影像：按子目录聚合（DICOM 计数降级 / 心电波形降级）
    img_dir = os.path.join(case_dir, "医学影像")
    if os.path.isdir(img_dir):
        for sub in sorted(os.listdir(img_dir)):
            subp = os.path.join(img_dir, sub)
            if sub.startswith(".") or not os.path.isdir(subp):
                continue
            files = [x for x in sorted(os.listdir(subp)) if not x.startswith(".")]
            if not files:
                continue
            dcm = [x for x in files if x.lower().endswith((".dcm", ".dicom"))]
            xml = [x for x in files if x.lower().endswith(".xml")]
            fid = new_id()
            if dcm:
                summary = (
                    f"{sub}：DICOM 影像 {len(dcm)} 帧/序列，可在前端「查看」中浏览。"
                )
                unc = []
                view_kind = "image_series"
                file_list = [{"rel": f"医学影像/{sub}/{x}", "name": x} for x in dcm]
            else:
                summary = f"{sub}：原始数据 {len(xml or files)} 份（波形/原始文件，首版未解析像素）。"
                unc = ["原始波形/数据未解析（首版）"]
                view_kind = "raw"
                file_list = [{"rel": f"医学影像/{sub}/{x}", "name": x} for x in (xml or files)]
            sources.append({
                "id": fid, "type": "medical_image", "filename": f"{sub}（{len(files)} 个文件）",
                "status": "parsed", "included": True, "degraded": summary if not dcm else None,
                "rel": f"医学影像/{sub}", "view_kind": view_kind, "files": file_list,
            })
            summaries.append({
                "source_id": fid, "source_type": "medical_image",
                "label": f"医学影像：{sub}",
                "summary": summary, "key_findings": [], "uncertainties": unc, "confidence": "low",
            })

    return {"sources": sources, "summaries": summaries}


@app.get("/diagnosis/cases")
def diagnosis_list_cases():
    """列出可用的服务器端病例目录（供前端「加载真实病例」）。"""
    out: List[Dict[str, Any]] = []
    try:
        for cid in sorted(os.listdir(DIAGNOSIS_CASES_BASE)):
            p = os.path.join(DIAGNOSIS_CASES_BASE, cid)
            if cid.startswith(".") or not os.path.isdir(p):
                continue
            cats = [c for c in CASE_CATEGORY_TYPE if os.path.isdir(os.path.join(p, c))]
            out.append({"case_id": cid, "categories": cats})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"List cases failed: {e}")
    return {"base": DIAGNOSIS_CASES_BASE, "cases": out}


@app.get("/diagnosis/sample-case")
def diagnosis_sample_case(case_id: str = Query("110000_01_01_0001")):
    """读取服务器端真实病例目录并解析为 sources + summaries（无需上传大 DICOM）。"""
    case_dir = _safe_case_dir(case_id)
    parsed = _parse_case_dir(case_dir)
    return {
        "case_id": case_id,
        "title": f"真实病例 {case_id}",
        "chief_complaint": "",
        **parsed,
    }


def _resolve_case_file(case_id: str, rel: str) -> str:
    """定位 case 目录内的文件/子目录，防路径穿越。"""
    case_dir = _safe_case_dir(case_id)
    if not rel or ".." in rel:
        raise HTTPException(status_code=400, detail="Illegal rel")
    target = os.path.realpath(os.path.join(case_dir, rel))
    if not target.startswith(os.path.realpath(case_dir) + os.sep):
        raise HTTPException(status_code=400, detail="Path escapes case dir")
    if not os.path.exists(target):
        raise HTTPException(status_code=404, detail=f"Not found: {rel}")
    return target


def _dicom_meta(path: str) -> Dict[str, Any]:
    import pydicom
    ds = pydicom.dcmread(path, stop_before_pixels=True, force=True)
    def g(k, d=None):
        v = getattr(ds, k, d)
        return str(v) if v is not None else d
    return {
        "modality": g("Modality"), "frames": int(getattr(ds, "NumberOfFrames", 1) or 1),
        "rows": int(getattr(ds, "Rows", 0) or 0), "cols": int(getattr(ds, "Columns", 0) or 0),
        "body_part": g("BodyPartExamined"), "series_desc": g("SeriesDescription"),
        "study_desc": g("StudyDescription"),
    }


def _dicom_to_png_bytes(path: str, frame: int = 0, max_side: int = 1024) -> bytes:
    import pydicom
    import numpy as np
    try:
        from pydicom.pixels import convert_color_space
    except Exception:
        from pydicom.pixel_data_handlers.util import convert_color_space
    ds = pydicom.dcmread(path, force=True)
    arr = ds.pixel_array
    nf = int(getattr(ds, "NumberOfFrames", 1) or 1)
    spp = int(getattr(ds, "SamplesPerPixel", 1) or 1)
    photo = getattr(ds, "PhotometricInterpretation", "") or ""
    ts = getattr(getattr(ds, "file_meta", None), "TransferSyntaxUID", None)
    compressed = bool(getattr(ts, "is_compressed", False))
    if nf > 1:
        arr = arr[max(0, min(frame, nf - 1))]
    # 仅未压缩的 YBR 需手动转 RGB；压缩(JPEG)已由解码器(Pillow)转为 RGB，二次转换会导致偏色
    if spp == 3 and "YBR" in photo and not compressed:
        try:
            arr = convert_color_space(arr, photo, "RGB")
        except Exception:
            pass
    if arr.dtype != np.uint8:
        a = arr.astype("float32")
        mn, mx = float(a.min()), float(a.max())
        a = (a - mn) / (mx - mn + 1e-6) * 255.0
        arr = a.astype("uint8")
    if photo == "MONOCHROME1":
        arr = 255 - arr
    img = Image.fromarray(arr)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@app.get("/diagnosis/source-view")
def diagnosis_source_view(case_id: str = Query(...), rel: str = Query(...)):
    """查看某份资料：CDA XML 返回完整文本；影像子目录返回其 DICOM 文件+元数据列表。"""
    target = _resolve_case_file(case_id, rel)
    if os.path.isdir(target):
        files = []
        for x in sorted(os.listdir(target)):
            if x.startswith(".") or not x.lower().endswith((".dcm", ".dicom")):
                continue
            frel = f"{rel.rstrip('/')}/{x}"
            item = {"rel": frel, "name": x}
            try:
                item.update(_dicom_meta(os.path.join(target, x)))
            except Exception as e:
                item["error"] = str(e)[:80]
            files.append(item)
        return {"kind": "image_series", "rel": rel, "files": files}
    low = target.lower()
    if low.endswith(".xml"):
        with open(target, "rb") as f:
            data = f.read()
        # 心电原始波形/大 XML 不做全文解析
        if "心电原始波形" in rel or len(data) > 400_000:
            return {"kind": "raw", "rel": rel, "note": "原始波形/大体量 XML，未解析", "size": len(data)}
        return {"kind": "text", "rel": rel, "full_text": extract_cda_text(data, max_items=200, max_chars=20000)}
    if low.endswith((".dcm", ".dicom")):
        meta = {}
        try:
            meta = _dicom_meta(target)
        except Exception as e:
            meta = {"error": str(e)[:80]}
        return {"kind": "image", "rel": rel, **meta}
    return {"kind": "raw", "rel": rel}


@app.get("/diagnosis/dicom-frame")
def diagnosis_dicom_frame(
    case_id: str = Query(...), rel: str = Query(...), frame: int = Query(0), max_side: int = Query(1024, ge=64, le=2048)
):
    """将某个 DICOM 文件的指定帧转为 PNG 返回。"""
    target = _resolve_case_file(case_id, rel)
    if not target.lower().endswith((".dcm", ".dicom")):
        raise HTTPException(status_code=400, detail="Not a DICOM file")
    try:
        png = _dicom_to_png_bytes(target, frame=frame, max_side=max_side)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DICOM render failed: {e}")
    return StreamingResponse(io.BytesIO(png), media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@app.post("/diagnosis/parse-sources")
async def diagnosis_parse_sources(
    files: List[UploadFile] = File(default=[]),
    rel_paths: str = Form("[]"),
):
    """解析前端上传的病例资料（文件夹或多文件）。按相对路径顶层目录名归类；XML 走 CDA 提取，
    DICOM/其它大文件降级计数。返回 sources + summaries（与前端结构一致）。"""
    try:
        rels = json.loads(rel_paths) if rel_paths else []
        if not isinstance(rels, list):
            rels = []
    except Exception:
        rels = []

    def category_of(rel: str, fn: str) -> str:
        parts = [p for p in re.split(r"[\\/]+", rel or fn) if p]
        for p in parts:
            if p in CASE_CATEGORY_TYPE:
                return CASE_CATEGORY_TYPE[p]
        low = (fn or "").lower()
        if low.endswith((".dcm", ".dicom")):
            return "medical_image"
        if any(k in (rel or fn) for k in ("检验", "血常规", "生化", "尿液", "粪便")):
            return "lab_report"
        if any(k in (rel or fn) for k in ("检查", "X光", "超声", "心电图")):
            return "exam_report"
        if any(k in (rel or fn) for k in ("入院记录", "病历", "文书", "记录")):
            return "medical_record"
        return "other"

    sources: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []
    # 医学影像 DICOM 按子目录聚合
    dicom_groups: Dict[str, int] = {}
    sid = 0

    for i, uf in enumerate(files or []):
        fn = uf.filename or f"file_{i}"
        rel = rels[i] if i < len(rels) else fn
        base_fn = os.path.basename(fn)
        low = base_fn.lower()
        data = await uf.read()

        if low.endswith((".dcm", ".dicom")):
            parts = [p for p in re.split(r"[\\/]+", rel) if p]
            grp = parts[-2] if len(parts) >= 2 else "医学影像"
            dicom_groups[grp] = dicom_groups.get(grp, 0) + 1
            continue

        sid += 1
        fid = f"up_{sid}"
        stype = category_of(rel, base_fn)
        if low.endswith(".xml"):
            # 心电原始波形（大 xml）降级
            if "心电原始波形" in rel or len(data) > 400_000:
                sources.append({"id": fid, "type": "medical_image", "filename": base_fn, "status": "parsed", "included": True})
                summaries.append({"source_id": fid, "source_type": "medical_image", "label": f"医学影像：{_case_label_from_filename(base_fn)}",
                                  "summary": "原始波形/大体量数据（首版未解析）。", "key_findings": [], "uncertainties": ["未解析"], "confidence": "low"})
                continue
            text = extract_cda_text(data)
            sources.append({"id": fid, "type": stype, "filename": base_fn, "status": "parsed", "included": True})
            summaries.append({"source_id": fid, "source_type": stype, "label": f"{_case_label_from_filename(base_fn)}",
                              "summary": text or "（未提取到正文）", "key_findings": [], "uncertainties": [], "confidence": "high"})
        elif low.endswith((".txt", ".md", ".csv", ".json")):
            text = data.decode("utf-8", errors="ignore").strip()[:1600]
            sources.append({"id": fid, "type": stype, "filename": base_fn, "status": "parsed", "included": True})
            summaries.append({"source_id": fid, "source_type": stype, "label": base_fn,
                              "summary": text or "（空文本）", "key_findings": [], "uncertainties": [], "confidence": "medium"})
        else:
            sources.append({"id": fid, "type": stype, "filename": base_fn, "status": "failed", "included": False,
                            "degraded": "首版未解析该格式，建议转文本/PNG 后纳入"})

    for grp, n in dicom_groups.items():
        sid += 1
        fid = f"up_{sid}"
        summary = f"{grp}：DICOM 影像 {n} 帧/序列（首版未解析像素，建议专用查看器或转 PNG 关键帧）。"
        sources.append({"id": fid, "type": "medical_image", "filename": f"{grp}（{n} 个 DICOM）", "status": "parsed", "included": True, "degraded": summary})
        summaries.append({"source_id": fid, "source_type": "medical_image", "label": f"医学影像：{grp}",
                          "summary": summary, "key_findings": [], "uncertainties": ["DICOM 像素未解析（首版）"], "confidence": "low"})

    return {"sources": sources, "summaries": summaries}


# 任务模式注册表：前端从 /task-modes 拉取并渲染顶部 Tab；同时返回每个模式的追加 prompt 预览
TASK_MODE_META: List[Dict[str, Any]] = [
    {
        "id": "general",
        "label": "健康问答",
        "description": "通用文字健康咨询，问答更口语，但仍要求证据与不确定性提示。",
        "default_enable_rag": False,
    },
    {
        "id": "war_trauma_diag",
        "label": "战创伤诊断",
        "description": "战创伤创面/影像伤情判读与救治处置建议（图像判读→伤情评估→处置建议→分类后送→安全禁忌）。",
        "default_enable_rag": False,
    },
    {
        "id": "report",
        "label": "报告解读",
        "description": "上传医学影像、检查单或报告截图后的结构化解读，优先输出可见证据/推理依据/风险提示。",
        "default_enable_rag": False,
    },
    {
        "id": "drug",
        "label": "药盒识别",
        "description": "识别药品包装，输出商品名/通用名/规格/剂型/适应症/不良反应等信息。",
        "default_enable_rag": False,
    },
    {
        "id": "deep_search",
        "label": "深度搜索",
        "description": "基于战创伤教材检索证据回答，要求所有结论引用 [1]/[2] 等检索片段。",
        "default_enable_rag": True,
    },
    {
        "id": "table_digitize",
        "label": "表格电子化",
        "description": "上传表格图片，OCR 识别为可编辑电子表格，支持在线编辑与导出 CSV。",
        "default_enable_rag": False,
        "kind": "table",
    },
]


@app.get("/task-modes")
def get_task_modes():
    return {
        "modes": [
            {**meta, "addon_prompt": TASK_MODE_PROMPTS.get(meta["id"], "")}
            for meta in TASK_MODE_META
        ]
    }


@app.get("/vllm/status")
def vllm_status():
    with _status_lock:
        st = dict(_backend_status)
    cm = vllm_manager.current_model or st.get("current_model")
    return {
        "managed": True,
        "pool_gpus": vllm_manager.pool_gpus,
        "loaded_models": vllm_manager.loaded_models(),
        "external_base": MODELS[cm].api_base if cm in MODELS else None,
        "current_model": cm,
        "loading": bool(st.get("loading")),
        "error": st.get("error"),
        "vllm_ready": vllm_manager.is_ready,
        "vllm_log_path": vllm_manager.log_path,
        "db_file": DB_FILE,
        "backend": "vllm",
    }


# ---------- RAG 语料库注册表 ----------
# 多语料库选择：前端从 /rag/corpora 拉取并渲染下拉。新增语料库时在此注册并在 get_rag_retriever 接入检索器即可，前端无需改动。
RAG_CORPUS_REGISTRY: List[Dict[str, Any]] = [
    {
        "id": "war_trauma",
        "label": "战创伤教材",
        "description": "《中华战创伤学》第 1-11 卷结构化正文（约 1.6 万 chunks）",
        "ready": True,
        "default_top_k": 3,
    },
    {
        "id": "general_med",
        "label": "通用医学知识库",
        "description": "通用医学教材与临床指南语料（建设中，暂不可用）",
        "ready": False,
        "default_top_k": 3,
    },
]
RAG_CORPUS_INDEX: Dict[str, Dict[str, Any]] = {c["id"]: c for c in RAG_CORPUS_REGISTRY}


def get_rag_retriever(corpus_id: str):
    """按语料库 id 返回检索器；未知/未就绪/无实现时抛 HTTPException。"""
    meta = RAG_CORPUS_INDEX.get(corpus_id)
    if meta is None:
        raise HTTPException(status_code=400, detail=f"未知的语料库: {corpus_id}")
    if not meta.get("ready"):
        raise HTTPException(status_code=400, detail=f"语料库「{meta.get('label', corpus_id)}」尚未就绪")
    if corpus_id == "war_trauma":
        if get_war_trauma_rag is None:
            raise HTTPException(status_code=500, detail=f"War-trauma RAG unavailable: {WAR_TRAUMA_RAG_IMPORT_ERROR}")
        return get_war_trauma_rag()
    raise HTTPException(status_code=400, detail=f"语料库 {corpus_id} 暂无检索器实现")


@app.get("/rag/corpora")
def rag_corpora():
    out: List[Dict[str, Any]] = []
    for c in RAG_CORPUS_REGISTRY:
        item = dict(c)
        if c["id"] == "war_trauma" and get_war_trauma_rag is not None:
            try:
                st = get_war_trauma_rag().status(check_service=False)
                item["corpus_exists"] = bool(st.get("corpus_exists"))
                item["embedding_exists"] = bool(st.get("embedding_exists"))
            except Exception:
                pass
        out.append(item)
    return {"corpora": out, "default": "war_trauma"}


@app.get("/rag/status")
def rag_status():
    if get_war_trauma_rag is None:
        return {
            "available": False,
            "error": WAR_TRAUMA_RAG_IMPORT_ERROR,
            "corpus": "war_trauma",
        }
    try:
        status = get_war_trauma_rag().status(check_service=True)
        return {"available": bool(status.get("corpus_exists") and status.get("embedding_exists")), **status}
    except Exception as e:
        return {"available": False, "error": str(e), "corpus": "war_trauma"}


@app.post("/rag/retrieve")
async def rag_retrieve(
    prompt: str = Form(...),
    image: List[UploadFile] = File(default=[]),
    rag_top_k: int = Form(3),
    rag_corpus: str = Form("war_trauma"),
):
    rag = get_rag_retriever(rag_corpus)

    b64_images: List[str] = []
    for img_file in image:
        raw = await img_file.read()
        pil = process_image(raw)
        if pil is not None:
            b64_images.append(pil_to_base64(pil))
    try:
        sources = rag.retrieve(prompt, image_urls=b64_images, top_k=rag_top_k)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"RAG retrieval failed: {e}")
    return {"corpus": rag_corpus, "sources": sources}


# ---------- 表格电子化（OCR） ----------
def _now_iso() -> str:
    return datetime.now().isoformat()


def _load_table_json(raw: Optional[str]) -> Dict[str, Any]:
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


@app.post("/table/ocr")
async def table_ocr_endpoint(
    model: str = Form(...),
    image: List[UploadFile] = File(default=[]),
    title: str = Form(""),
):
    """上传表格图片，调用当前多模态模型识别为结构化表格并落库。"""
    if not image:
        raise HTTPException(status_code=400, detail="请上传一张表格图片")
    if model not in MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")

    b64_images: List[str] = []
    for img_file in image:
        raw = await img_file.read()
        pil = process_image(raw)
        if pil is not None:
            b64_images.append(pil_to_base64(pil))
    if not b64_images:
        raise HTTPException(status_code=400, detail="图片无法解析，请确认上传的是有效图片")

    thumb = base64_to_thumbnail(b64_images[0], max_size=320)

    try:
        model_id = _ensure_vllm_for_model(model)
        _set_backend_status(current_model=model, loading=False, error="")
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"当前模型不可用（需要在线的多模态模型）：{e}")

    cfg = MODELS[model]
    client = _get_client(cfg.api_base, cfg.api_key)
    messages = table_ocr.build_ocr_messages(b64_images)
    try:
        resp = client.chat.completions.create(
            model=model_id,
            messages=messages,
            max_tokens=4096,
            temperature=0.0,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        raw_text = resp.choices[0].message.content or ""
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"表格识别调用模型失败：{e}")

    parsed = table_ocr.parse_table_from_model_output(raw_text)
    doc_id = uuid.uuid4().hex[:12]
    final_title = (title or parsed.get("title") or "").strip()
    if not final_title:
        conn0 = _db_connect()
        cnt = conn0.execute("SELECT COUNT(*) FROM table_docs").fetchone()[0]
        conn0.close()
        final_title = table_ocr.make_default_title(int(cnt))
    table_obj = {"title": final_title, "columns": parsed["columns"], "rows": parsed["rows"]}
    warnings = parsed.get("warnings", [])
    status = parsed.get("format", "")
    now = _now_iso()

    conn = _db_connect()
    conn.execute(
        "INSERT INTO table_docs (id,title,model,status,thumb,table_json,raw_text,warnings_json,created_at,updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            doc_id, final_title, model, status, thumb,
            json.dumps(table_obj, ensure_ascii=False), raw_text,
            json.dumps(warnings, ensure_ascii=False), now, now,
        ),
    )
    conn.commit()
    conn.close()

    return {
        "doc_id": doc_id, "title": final_title,
        "columns": table_obj["columns"], "rows": table_obj["rows"],
        "thumb": thumb, "status": status, "format": status,
        "warnings": warnings, "created_at": now, "updated_at": now,
    }


@app.get("/table/docs")
def table_docs_list():
    conn = _db_connect()
    rows = conn.execute(
        "SELECT id,title,model,status,thumb,table_json,created_at,updated_at FROM table_docs ORDER BY updated_at DESC"
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        tj = _load_table_json(r[5])
        cols = tj.get("columns") or []
        rws = tj.get("rows") or []
        out.append({
            "doc_id": r[0], "title": r[1], "model": r[2], "status": r[3], "thumb": r[4],
            "cols_count": len(cols), "rows_count": len(rws),
            "created_at": r[6], "updated_at": r[7],
        })
    return {"docs": out}


@app.get("/table/{doc_id}")
def table_doc_get(doc_id: str):
    conn = _db_connect()
    r = conn.execute(
        "SELECT id,title,model,status,thumb,table_json,raw_text,warnings_json,created_at,updated_at "
        "FROM table_docs WHERE id=?",
        (doc_id,),
    ).fetchone()
    conn.close()
    if not r:
        raise HTTPException(status_code=404, detail="表格不存在")
    tj = _load_table_json(r[5])
    try:
        warns = json.loads(r[7]) if r[7] else []
    except Exception:
        warns = []
    return {
        "doc_id": r[0], "title": r[1], "model": r[2], "status": r[3], "thumb": r[4],
        "columns": tj.get("columns") or [], "rows": tj.get("rows") or [],
        "raw_text": r[6], "warnings": warns, "created_at": r[8], "updated_at": r[9],
    }


@app.put("/table/{doc_id}")
def table_doc_update(doc_id: str, payload: Dict[str, Any] = Body(...)):
    conn = _db_connect()
    r = conn.execute("SELECT table_json FROM table_docs WHERE id=?", (doc_id,)).fetchone()
    if not r:
        conn.close()
        raise HTTPException(status_code=404, detail="表格不存在")
    tj = _load_table_json(r[0])
    title = payload.get("title", tj.get("title", ""))
    columns = payload.get("columns", tj.get("columns") or [])
    rows = payload.get("rows", tj.get("rows") or [])
    columns = [str(c) for c in columns]
    rows = [["" if x is None else str(x) for x in row] for row in rows]
    table_obj = {"title": str(title or ""), "columns": columns, "rows": rows}
    now = _now_iso()
    conn.execute(
        "UPDATE table_docs SET title=?, table_json=?, updated_at=? WHERE id=?",
        (table_obj["title"], json.dumps(table_obj, ensure_ascii=False), now, doc_id),
    )
    conn.commit()
    conn.close()
    return {"doc_id": doc_id, **table_obj, "updated_at": now}


@app.delete("/table/{doc_id}")
def table_doc_delete(doc_id: str):
    conn = _db_connect()
    conn.execute("DELETE FROM table_docs WHERE id=?", (doc_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/table/{doc_id}/export.csv")
def table_doc_export_csv(doc_id: str):
    conn = _db_connect()
    r = conn.execute("SELECT title, table_json FROM table_docs WHERE id=?", (doc_id,)).fetchone()
    conn.close()
    if not r:
        raise HTTPException(status_code=404, detail="表格不存在")
    tj = _load_table_json(r[1])
    csv_text = table_ocr.table_to_csv(tj.get("columns") or [], tj.get("rows") or [])
    # 加 UTF-8 BOM，便于 Excel 正确识别中文
    csv_bytes = ("\ufeff" + csv_text).encode("utf-8")
    headers = {"Content-Disposition": f"attachment; filename=table_{doc_id}.csv"}
    return StreamingResponse(io.BytesIO(csv_bytes), media_type="text/csv; charset=utf-8", headers=headers)


@app.post("/models/load")
async def model_load(model: str = Form(...)):
    global _load_generation
    if model not in MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")

    if (
        model in VLLM_MODEL_SPECS
        and MODEL_CONFIG_SOURCES.get(model) != "runtime_override"
    ):
        expected_id = VLLM_MODEL_SPECS[model].path
        # 已在池中加载且健康 → 直接复用（刷新 LRU），不重启
        ep = vllm_manager.endpoint_for(model)
        if ep and expected_id in _fetch_model_ids(
            ep,
            api_key=MODELS[model].api_key,
        ):
            try:
                vllm_manager.ensure(model)  # 刷新 last_used + 回填 api_base
            except Exception:
                pass
            MODELS[model].model_id = expected_id
            _set_backend_status(current_model=model, loading=False, error="")
            return {"status": "ready", "model": model, "model_id": expected_id}

        _load_generation += 1
        my_gen = _load_generation
        _set_backend_status(loading=True, error="", current_model=model)

        def _bg_load():
            try:
                vllm_manager.ensure(model)
                if _load_generation != my_gen:
                    print(f"[models/load] {model} 状态被更新的请求覆盖", flush=True)
                    return
                mid = _resolve_model_id(model, refresh=True)
                _set_backend_status(current_model=model, loading=False, error="")
                print(f"[models/load] {model} ready, model_id={mid}", flush=True)
            except Exception as e:
                if _load_generation == my_gen:
                    _set_backend_status(loading=False, error=str(e))

        threading.Thread(target=_bg_load, daemon=True).start()
        return {"status": "loading", "model": model}

    _set_backend_status(loading=True, error="")
    try:
        mid = _resolve_model_id(model, refresh=True)
        _set_backend_status(current_model=model, loading=False, error="")
        return {"status": "ready", "model": model, "model_id": mid}
    except Exception as e:
        _set_backend_status(loading=False, error=str(e))
        raise HTTPException(status_code=500, detail=f"Model endpoint not ready: {e}")


@app.post("/models/unload")
def model_unload(model: Optional[str] = Form(default=None)):
    # 指定 model 只卸载该模型；不传则卸载池中全部
    if model:
        if model not in MODELS:
            raise HTTPException(status_code=404, detail=f"Model {model} not found")
        loaded_names = [m["model"] for m in vllm_manager.loaded_models()]
        was_loaded = model in loaded_names
        vllm_manager.stop(model)
        with _status_lock:
            if _backend_status.get("current_model") == model:
                _backend_status["current_model"] = None
        return {"status": "ok", "unloaded": [model] if was_loaded else []}
    loaded = [m["model"] for m in vllm_manager.loaded_models()]
    vllm_manager.stop()
    _set_backend_status(current_model=None, loading=False, error="")
    return {"status": "ok", "unloaded": loaded}


@app.post("/chat/stop/{session_id}")
def stop_generation(session_id: str):
    if session_id in _cancel_flags:
        _cancel_flags[session_id] = True
        return {"status": "ok"}
    return {"status": "no_active_generation"}


@app.post("/chat/stop-think/{session_id}")
def stop_think(session_id: str):
    if session_id in _stop_think_flags:
        _stop_think_flags[session_id] = True
        return {"status": "ok"}
    return {"status": "no_active_think"}


@app.on_event("startup")
def _startup_default_model():
    if os.environ.get("DEMO_SKIP_MODEL_STARTUP", "").lower() in ("1", "true", "yes"):
        _set_backend_status(current_model=None, loading=False, error="")
        print("[startup] DEMO_SKIP_MODEL_STARTUP set, skip loading default model (UI/接口可用，推理需手动起模型)", flush=True)
        return
    _default = DEMO_DEFAULT_MODEL
    if _default not in MODELS:
        _set_backend_status(current_model=None, loading=False, error=f"Default model {_default} not found")
        return
    if (
        _default in VLLM_MODEL_SPECS
        and MODEL_CONFIG_SOURCES.get(_default) != "runtime_override"
    ):
        # 非阻塞：后端 HTTP 立即可用，默认模型在后台加载到 GPU 池
        _set_backend_status(current_model=_default, loading=True, error="")

        def _bg_default():
            try:
                print(f"[startup] 后台加载默认模型 {_default} 到 GPU 池...", flush=True)
                vllm_manager.ensure(_default)
                _set_backend_status(current_model=_default, loading=False, error="")
                print(f"[startup] 默认模型 {_default} 就绪", flush=True)
            except Exception as e:
                _set_backend_status(current_model=_default, loading=False, error=str(e))
                print(f"[startup] 默认模型 {_default} 加载失败: {e}", flush=True)

        threading.Thread(target=_bg_default, daemon=True).start()
    else:
        _set_backend_status(current_model=_default, loading=False, error="")


@app.on_event("shutdown")
def _on_shutdown():
    _shutdown_runtime()


# ---------- Eval compare page ----------
COMPARE_PAGE = BASE_DIR / "compare.html"


@app.get("/compare")
def serve_compare_page():
    if not COMPARE_PAGE.exists():
        raise HTTPException(status_code=404, detail="compare.html not found")
    return FileResponse(str(COMPARE_PAGE), media_type="text/html")


@app.get("/eval/cases")
def get_eval_cases():
    """Return all eval session pairs grouped by case for the compare page."""
    from run_eval_cases import CASES

    case_index_map = {
        f"{case['category']} - {case['example']}: {case['title']}": idx
        for idx, case in enumerate(CASES)
    }
    conn = _db_connect()
    c = conn.cursor()
    c.execute(
        """
        SELECT s.id, s.title, s.created_at, m.role, m.content, m.images_json
        FROM sessions s
        JOIN messages m ON m.session_id = s.id
        WHERE s.title LIKE '[%'
        ORDER BY s.title, s.created_at, m.id
        """
    )
    rows = c.fetchall()
    conn.close()

    sessions_data: Dict[str, Dict[str, Any]] = {}
    for sid, title, created_at, role, content, images_json in rows:
        if sid not in sessions_data:
            sessions_data[sid] = {
                "title": title,
                "created_at": created_at,
                "user": "",
                "assistant": "",
                "images": None,
            }
        if role == "user":
            sessions_data[sid]["user"] = content
            if images_json:
                sessions_data[sid]["images"] = json.loads(images_json)
        elif role == "assistant":
            sessions_data[sid]["assistant"] = content

    cases: Dict[str, Dict[str, Any]] = {}
    for sid, sdata in sessions_data.items():
        title = sdata["title"]
        prefix_end = title.find("]")
        if prefix_end < 0:
            continue
        model_name = title[1:prefix_end]
        case_key = title[prefix_end + 2:]  # after "] "

        if case_key not in cases:
            cases[case_key] = {
                "case_key": case_key,
                "case_index": case_index_map.get(case_key),
                "question": sdata["user"],
                "images": sdata.get("images"),
                "models": {},
            }
        cases[case_key]["models"][model_name] = sdata["assistant"]

    ordered_cases = sorted(
        cases.values(),
        key=lambda item: (
            item.get("case_index") is None,
            item.get("case_index") if item.get("case_index") is not None else item["case_key"],
        ),
    )

    texts_to_lookup: List[str] = []
    for item in ordered_cases:
        if item.get("question"):
            texts_to_lookup.append(item["question"])
        texts_to_lookup.extend(v for v in item.get("models", {}).values() if v)
    cached_translations = _get_cached_translations(texts_to_lookup)
    for item in ordered_cases:
        item["translations"] = {
            "question": cached_translations.get(item.get("question")),
            "models": {},
        }
        for model_name, output in item.get("models", {}).items():
            translated = cached_translations.get(output)
            if translated:
                item["translations"]["models"][model_name] = translated

    return {"cases": ordered_cases}


# ---------- Translate API (uses Qwen3.5-9B vLLM) ----------

@app.post("/translate")
def translate_text(text: str = Form(...)):
    """Translate English text to Chinese using the Qwen3.5-9B vLLM instance."""
    cached = _get_cached_translation(text)
    if cached:
        return {"translation": cached, "cached": True}

    # 单模型模式：翻译复用默认（唯一）模型，而非已下线的本地 Qwen3.5-9B。
    try:
        model_id = _ensure_vllm_for_model(DEMO_DEFAULT_MODEL)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"翻译模型不可用：{e}")
    cfg = MODELS[DEMO_DEFAULT_MODEL]
    client = _get_client(cfg.api_base, cfg.api_key)
    try:
        resp = client.chat.completions.create(
            model=model_id,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是一个医学翻译助手。请把用户给出的英文文本准确翻译成自然、简洁的中文。"
                        "只输出译文，不要解释，不要补充。"
                    ),
                },
                {"role": "user", "content": text},
            ],
            temperature=0,
            max_tokens=4096,
        )
        translation = (resp.choices[0].message.content or "").strip()
        _set_cached_translation(text, translation)
        return {"translation": translation, "cached": False}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Translation failed: {e}")


# ---------- Rerun case API ----------

@app.post("/rerun-case")
def rerun_case(case_index: int = Form(...)):
    """Re-run a specific case through both models with deterministic params."""
    from run_eval_cases import CASES, build_prompt

    if case_index < 0 or case_index >= len(CASES):
        raise HTTPException(status_code=400, detail=f"Invalid case_index: {case_index}")

    case = CASES[case_index]
    prompt_text = build_prompt(case)
    results = {}
    user_images_json = None
    image_message_content = None

    if case.get("image"):
        img_path = os.path.join(str(BASE_DIR.parent / "docs" / "assets" / "case_images"), case["image"])
        if os.path.exists(img_path):
            import base64 as _b64

            with open(img_path, "rb") as f:
                b64 = _b64.b64encode(f.read()).decode()
            user_images_json = json.dumps([b64])
            image_message_content = [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": prompt_text},
            ]

    for model_name in ["Qwen3.5-9B", "G9-V-Med-0417-49000"]:
        try:
            model_id = _ensure_vllm_for_model(model_name)
        except Exception as e:
            results[model_name] = f"[模型不可用] {e}"
            continue
        cfg = MODELS[model_name]
        client = _get_client(cfg.api_base, cfg.api_key)
        try:
            messages = [{"role": "user", "content": prompt_text}]
            if image_message_content is not None:
                messages = [{"role": "user", "content": image_message_content}]
            resp = client.chat.completions.create(
                model=model_id,
                messages=messages,
                temperature=0,
                top_p=0.001,
                max_tokens=4096,
                seed=42,
                extra_body={"repetition_penalty": 1.0},
            )
            results[model_name] = resp.choices[0].message.content
        except Exception as e:
            results[model_name] = f"[ERROR] {e}"

    session_id = str(uuid.uuid4())
    conn = _db_connect()
    c = conn.cursor()
    for model_name, output in results.items():
        sid = str(uuid.uuid4())
        title = f"[{model_name}] {case['category']} - {case['example']}: {case['title']}"
        now = datetime.now().isoformat()
        c.execute("INSERT INTO sessions (id, title, created_at) VALUES (?, ?, ?)", (sid, title, now))
        c.execute(
            "INSERT INTO messages (session_id, role, content, images_json, created_at) VALUES (?, 'user', ?, ?, ?)",
            (sid, prompt_text, user_images_json, now),
        )
        c.execute(
            "INSERT INTO messages (session_id, role, content, images_json, created_at) VALUES (?, 'assistant', ?, ?, ?)",
            (sid, output, None, now),
        )
    conn.commit()
    conn.close()

    result_translations = {
        model_name: _get_cached_translation(output)
        for model_name, output in results.items()
        if output and not output.startswith("[ERROR]")
    }

    return {
        "case_index": case_index,
        "title": case["title"],
        "results": results,
        "translations": result_translations,
    }


# ---------- 3D 影像画廊 API（gallery3d.py 提供纯文件逻辑，不碰 GPU） ----------

@app.get("/gallery/datasets")
def gallery_datasets():
    """列出可展示的 3D 影像数据集及其可用性 / 病例数。"""
    return {"datasets": gallery3d.list_datasets()}


@app.get("/gallery/cases")
def gallery_cases(
    dataset: str = Query(...),
    limit: int = Query(60, ge=1, le=300),
    offset: int = Query(0, ge=0),
):
    """采样某数据集的一页病例卡片。"""
    try:
        return gallery3d.list_case_cards(dataset, limit=limit, offset=offset)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown dataset: {dataset}")


@app.get("/gallery/case/{dataset}/{case_id}")
def gallery_case_detail(dataset: str, case_id: str):
    """单病例详情（切片数 / 缩略图索引 / 报告文本）。"""
    try:
        detail = gallery3d.case_detail(dataset, case_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown dataset: {dataset}")
    if detail is None:
        raise HTTPException(status_code=404, detail="case not found")
    return detail


@app.get("/gallery/slice/{dataset}/{case_id}/{index}")
def gallery_slice(dataset: str, case_id: str, index: int):
    """按深度索引返回某张切片图（文件流）。"""
    path = gallery3d.slice_path(dataset, case_id, index)
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="slice not found")
    return FileResponse(
        str(path),
        media_type=gallery3d.slice_media_type(path),
        headers={"Cache-Control": "public, max-age=86400"},
    )


# ---------- 3D 影像 volume 上传与展示 API（volume3d.py 第一层，模型无关） ----------

@app.post("/volume/upload")
async def volume_upload(file: UploadFile = File(...)):
    """上传一个 3D 体数据（.nii/.nii.gz/.npy），落盘并生成预览切片，返回 volume 详情。"""
    ext = volume3d.detect_ext(file.filename or "")
    if ext is None:
        raise HTTPException(status_code=400, detail="仅支持 .nii / .nii.gz / .npy 格式的 3D 体数据")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    try:
        meta = volume3d.ingest_volume(data, file.filename or f"upload{ext}")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析体数据失败：{exc}")
    return meta


@app.get("/volume/list")
def volume_list():
    return {"volumes": volume3d.list_volumes()}


@app.get("/volume/{vid}")
def volume_detail(vid: str):
    meta = volume3d.get_meta(vid)
    if not meta:
        raise HTTPException(status_code=404, detail="volume not found")
    return meta


@app.get("/volume/{vid}/slice/{index}")
def volume_slice(vid: str, index: int):
    try:
        path = volume3d.slice_path(vid, index)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid vid")
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="slice not found")
    return FileResponse(str(path), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


if __name__ == "__main__":
    _port = int(os.environ.get("SERVE_PORT", "8010"))
    uvicorn.run(app, host="0.0.0.0", port=_port)
