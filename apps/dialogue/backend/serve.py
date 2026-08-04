# serve.py  —  HuggingFace 本地推理后端（备用入口）
#
# 前置要求（示例）：
#   pip install fastapi uvicorn python-multipart pillow torch transformers
#
# 说明：
# - 所有模型统一走 HuggingFace（不依赖 vLLM/OpenAI API）。
# - 仍保留 /vllm/status 和 /models/load 路由，兼容前端现有轮询逻辑。
# - 默认使用 model_config.py 中注册的模型路径和 model_type 分流加载。

import sqlite3
import json
import uuid
import io
import base64
import copy
import os
import gc
import re
import threading
import uvicorn
import torch

from threading import Thread
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Query, BackgroundTasks
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Dict, Optional, Any
from PIL import Image
from transformers import (
    AutoTokenizer,
    AutoModel,
    AutoModelForImageTextToText,
    AutoProcessor,
    AutoModelForCausalLM,
    TextIteratorStreamer,
    LogitsProcessor,
    LogitsProcessorList,
    StoppingCriteria,
    StoppingCriteriaList,
)

try:
    from qwen_vl_utils import process_vision_info

    HAS_QWEN_UTILS = True
except Exception:
    HAS_QWEN_UTILS = False

from model_config import AVAILABLE_MODELS

# ---------- App ----------
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

# ---------- 1. 数据库 ----------
DB_FILE = "chat_history.db"


def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS sessions
                 (id TEXT PRIMARY KEY, title TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  session_id TEXT, role TEXT, content TEXT, images_json TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.commit()
    conn.close()


def migrate_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("PRAGMA table_info(messages)")
    columns = [row[1] for row in c.fetchall()]
    for col, col_type in [("model", "TEXT"), ("use_system_prompt", "INTEGER"), ("enable_think", "INTEGER")]:
        if col not in columns:
            c.execute(f"ALTER TABLE messages ADD COLUMN {col} {col_type}")
    conn.commit()
    conn.close()


init_db()
migrate_db()

# ---------- 2. System Prompt ----------
SYSTEM_PROMPT = """# Role
你是一名资深医学影像专家。你的任务是根据用户的图像或描述提供专业的辅助诊断建议。

# Critical Rules
1. **智能响应**：用户问具体问题（如"是骨折吗？"），请直接先回答结论，再解释原因；用户求全图解读，则按解剖部位系统描述。
2. **严禁废话**：不要机械地套用"1.2.3.4."模板。使用自然的专业分段。
3. **排版美观**：对关键医学术语（如**骨折线**、**磨玻璃结节**）或核心数值进行加粗。
4. **视觉原则**：有图时只描述肉眼可见特征；无图时解析医学原理。
5. **安全底线**：必须在结尾注明"仅供参考，不替代医生诊断"。

# Response Structure (必须包含以下要素，但标题可根据问题调整)

### [核心结论/影像所见]
- 开门见山。概括主要异常或直接回答用户疑问。

### [详细分析与鉴别]
- 解释为什么得出上述结论。
- 描述形态、密度、位置等特征作为证据。
- 列出需要鉴别的其他可能性（如：不仅要考虑肿瘤，也要排除炎症）。

### [建议与下一步]
- 明确建议（如：建议加做增强CT、MRI或建议呼吸科就诊）。
"""

# ---------- 3. 运行时状态 ----------
session_context: Dict[str, List[Dict[str, Any]]] = {}
_cancel_flags: Dict[str, bool] = {}

# HF 模型缓存（同一时刻默认只保留一个模型，避免爆显存）
model_cache: Dict[str, Dict[str, Any]] = {}
AUTO_EVICT_MODELS_ON_LOAD = os.environ.get("AUTO_EVICT_MODELS_ON_LOAD", "1") == "1"
DEMO_DEFAULT_MODEL = os.environ.get("DEMO_DEFAULT_MODEL", "G9-V-Med_260320")

_model_lock = threading.Lock()
_status_lock = threading.Lock()
_STATUS_UNSET = object()
_backend_status: Dict[str, Any] = {
    "current_model": None,
    "loading": False,
    "error": None,
}


def _set_backend_status(
    *,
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


def _detect_model_type(model_name: str, cfg: Any) -> str:
    mt = getattr(cfg, "model_type", None)
    if mt:
        return mt
    lname = f"{model_name} {getattr(cfg, 'path', '')}".lower()
    if "hulu" in lname:
        return "hulumed"
    if model_name == "9G4B-V-Med":
        return "legacy"
    return "qwen"


def _resolve_dtype(cfg: Any):
    dt = getattr(cfg, "dtype", torch.bfloat16)
    if isinstance(dt, str):
        mapping = {
            "bfloat16": torch.bfloat16,
            "float16": torch.float16,
            "fp16": torch.float16,
            "float32": torch.float32,
            "fp32": torch.float32,
        }
        return mapping.get(dt.lower(), torch.bfloat16)
    return dt


def _clear_model_cache_entry(name: str, cached: Dict[str, Any]):
    try:
        if "model" in cached:
            del cached["model"]
        if "processor" in cached:
            del cached["processor"]
        if "tokenizer" in cached:
            del cached["tokenizer"]
    except Exception as e:
        print(f"[model] Failed clearing {name}: {e}", flush=True)


def _evict_other_models(target_model: str):
    if not AUTO_EVICT_MODELS_ON_LOAD:
        return
    for cached_name in list(model_cache.keys()):
        if cached_name == target_model:
            continue
        cached = model_cache.pop(cached_name, None)
        if cached:
            _clear_model_cache_entry(cached_name, cached)
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def unload_cached_models(model_name: Optional[str] = None) -> List[str]:
    targets: List[str]
    if model_name:
        targets = [model_name] if model_name in model_cache else []
    else:
        targets = list(model_cache.keys())

    unloaded: List[str] = []
    for name in targets:
        cached = model_cache.pop(name, None)
        if cached:
            _clear_model_cache_entry(name, cached)
            unloaded.append(name)

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    if not model_cache:
        _set_backend_status(current_model=None, error="")
    return unloaded


def process_image(file_bytes: bytes) -> Optional[Image.Image]:
    try:
        return Image.open(io.BytesIO(file_bytes)).convert("RGB")
    except Exception:
        return None


def pil_to_base64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('utf-8')}"


class _GenStopper(StoppingCriteria):
    def __init__(self, session_id: str):
        self.session_id = session_id

    def __call__(self, input_ids: torch.LongTensor, scores: torch.FloatTensor, **kwargs) -> bool:
        return bool(_cancel_flags.get(self.session_id, False))


class PresencePenaltyLogitsProcessor(LogitsProcessor):
    """近似 OpenAI presence_penalty：已出现过的 token 统一减分。"""

    def __init__(self, penalty: float):
        self.penalty = float(penalty)

    def __call__(self, input_ids: torch.LongTensor, scores: torch.FloatTensor) -> torch.FloatTensor:
        if self.penalty == 0.0:
            return scores
        for i in range(scores.shape[0]):
            unique_tokens = torch.unique(input_ids[i])
            scores[i, unique_tokens] -= self.penalty
        return scores


class FrequencyPenaltyLogitsProcessor(LogitsProcessor):
    """近似 OpenAI frequency_penalty：按 token 出现次数线性减分。"""

    def __init__(self, penalty: float):
        self.penalty = float(penalty)

    def __call__(self, input_ids: torch.LongTensor, scores: torch.FloatTensor) -> torch.FloatTensor:
        if self.penalty == 0.0:
            return scores
        for i in range(scores.shape[0]):
            token_ids, counts = torch.unique(input_ids[i], return_counts=True)
            scores[i, token_ids] -= self.penalty * counts.to(scores.dtype)
        return scores


def _build_logits_processors(presence_penalty: float, frequency_penalty: float):
    processors = LogitsProcessorList()
    if presence_penalty and float(presence_penalty) != 0.0:
        processors.append(PresencePenaltyLogitsProcessor(float(presence_penalty)))
    if frequency_penalty and float(frequency_penalty) != 0.0:
        processors.append(FrequencyPenaltyLogitsProcessor(float(frequency_penalty)))
    return processors if len(processors) > 0 else None


def _build_generation_kwargs(
    *,
    max_tokens: int,
    temperature: float,
    top_p: float,
    top_k: int,
    min_p: float,
    repetition_penalty: float,
    presence_penalty: float,
    frequency_penalty: float,
    session_id: Optional[str] = None,
    streamer: Optional[TextIteratorStreamer] = None,
    pad_token_id: Optional[int] = None,
) -> Dict[str, Any]:
    do_sample = float(temperature) > 0.0
    # 默认开启 n-gram 防重复，可通过环境变量 NO_REPEAT_NGRAM_SIZE 覆盖
    try:
        no_repeat_ngram_size = int(os.environ.get("NO_REPEAT_NGRAM_SIZE", "6"))
    except Exception:
        no_repeat_ngram_size = 6
    kwargs: Dict[str, Any] = {
        "max_new_tokens": int(max_tokens),
        "do_sample": do_sample,
        "temperature": float(temperature) if do_sample else 1.0,
        "top_p": float(top_p),
        "top_k": int(top_k),
        "repetition_penalty": float(repetition_penalty),
    }
    if no_repeat_ngram_size > 0 and int(max_tokens) >= 32:
        kwargs["no_repeat_ngram_size"] = no_repeat_ngram_size
    if min_p and float(min_p) > 0.0:
        kwargs["min_p"] = float(min_p)
    logits_processors = _build_logits_processors(presence_penalty, frequency_penalty)
    if logits_processors is not None:
        kwargs["logits_processor"] = logits_processors
    if session_id is not None:
        kwargs["stopping_criteria"] = StoppingCriteriaList([_GenStopper(session_id)])
    if streamer is not None:
        kwargs["streamer"] = streamer
    if pad_token_id is not None:
        kwargs["pad_token_id"] = pad_token_id
    return kwargs


def load_model(model_name: str):
    if model_name in model_cache:
        return model_cache[model_name]
    if model_name not in AVAILABLE_MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model_name} not found in config")

    _evict_other_models(model_name)
    cfg = AVAILABLE_MODELS[model_name]
    model_type = _detect_model_type(model_name, cfg)
    dtype = _resolve_dtype(cfg)
    print(f"[model] Loading {model_name} ({model_type}) from {cfg.path}", flush=True)

    if model_type == "qwen":
        model_inst = AutoModelForImageTextToText.from_pretrained(
            cfg.path,
            trust_remote_code=True,
            torch_dtype=dtype,
            device_map="auto",
        ).eval()
        processor = AutoProcessor.from_pretrained(cfg.path, trust_remote_code=True)
        model_cache[model_name] = {"model": model_inst, "processor": processor, "type": "qwen"}
    elif model_type == "hulumed":
        model_inst = AutoModelForCausalLM.from_pretrained(
            cfg.path,
            trust_remote_code=True,
            torch_dtype=dtype,
            device_map="auto",
        ).eval()
        processor = AutoProcessor.from_pretrained(cfg.path, trust_remote_code=True)
        tokenizer = getattr(processor, "tokenizer", None)
        if tokenizer is None:
            tokenizer = AutoTokenizer.from_pretrained(cfg.path, trust_remote_code=True)
        model_cache[model_name] = {
            "model": model_inst,
            "processor": processor,
            "tokenizer": tokenizer,
            "type": "hulumed",
        }
    else:
        tokenizer = AutoTokenizer.from_pretrained(cfg.path, trust_remote_code=True)
        model_inst = AutoModel.from_pretrained(
            cfg.path,
            trust_remote_code=True,
            torch_dtype=dtype,
        ).to(getattr(cfg, "device", "cuda")).eval()
        model_cache[model_name] = {"model": model_inst, "tokenizer": tokenizer, "type": "legacy"}
    return model_cache[model_name]


def ensure_model_loaded(model_name: str):
    with _model_lock:
        _set_backend_status(loading=True, error="")
        try:
            loaded = load_model(model_name)
            _set_backend_status(current_model=model_name, loading=False, error="")
            return loaded
        except Exception as e:
            _set_backend_status(loading=False, error=str(e))
            raise


def strip_think(text: str) -> str:
    if not text:
        return text
    # 先删除完整的 think 区块，再兜底删除残留的开闭标签
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*?<\s*/\s*think\s*>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*/?\s*think\s*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _norm_for_dedupe(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _dedupe_repeated_content(text: str) -> str:
    if not text:
        return ""
    cleaned = text.strip()

    # 1) 先按段落去重（常见于整段重复）
    paras = [p.strip() for p in re.split(r"(?:\r?\n){2,}", cleaned) if p.strip()]
    if len(paras) > 1:
        out = []
        prev = ""
        for p in paras:
            norm = _norm_for_dedupe(p)
            if norm and norm == prev:
                continue
            out.append(p)
            prev = norm
        cleaned = "\n\n".join(out)

    # 2) 再按句子去重（常见于句级重复）
    para_list = [p.strip() for p in re.split(r"(?:\r?\n){2,}", cleaned) if p.strip()]
    deduped_paras = []
    for p in para_list if para_list else [cleaned]:
        parts = re.split(r"(?<=[。！？!?])", p)
        out_parts = []
        prev = ""
        for part in parts:
            part = part.strip()
            if not part:
                continue
            norm = _norm_for_dedupe(part)
            if norm and norm == prev:
                continue
            out_parts.append(part)
            prev = norm
        deduped_paras.append("".join(out_parts).strip())

    cleaned = "\n\n".join([p for p in deduped_paras if p])
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _looks_like_repetition_loop(text: str) -> bool:
    visible = _norm_for_dedupe(strip_think(text))
    if len(visible) < 240:
        return False
    for n in (24, 32, 48, 64, 96):
        if len(visible) >= n * 3:
            tail = visible[-n:]
            if tail and visible.endswith(tail * 3):
                return True
    return False


G9V_0320_SAFETY_NOTE = "仅供参考，不替代医生诊断。"


def _has_safety_note(text: str) -> bool:
    if not text:
        return False
    return (
        "仅供参考，不替代医生诊断" in text
        or "仅供参考，不能替代医生诊断" in text
        or bool(re.search(r"(仅供参考|不能替代医生诊断|不替代医生诊断)", text))
    )


def _ensure_safety_note(text: str) -> str:
    if _has_safety_note(text):
        return text
    if not text:
        return G9V_0320_SAFETY_NOTE
    return f"{text.rstrip()}\n\n{G9V_0320_SAFETY_NOTE}"


def _extract_visible_answer(text: str) -> str:
    if not text:
        return ""
    cleaned = strip_think(text)
    cleaned = re.sub(r"<answer>([\s\S]*?)</answer>", r"\1", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _needs_0320_retry(answer_text: str) -> bool:
    visible = _extract_visible_answer(answer_text)
    if not visible:
        return True
    if "请严格遵循系统指令结构输出" in visible:
        return True
    if len(visible) < 120:
        return True

    has_diag = bool(re.search(r"(诊断|考虑|倾向|最可能|提示|符合|可能为)", visible))
    has_evidence = bool(re.search(r"(依据|证据|影像|心电图|CT|MRI|病理|表现|可见|征象)", visible))
    has_plan = bool(re.search(r"(建议|下一步|复查|随访|检查|治疗|处置|转诊)", visible))
    return (int(has_diag) + int(has_evidence) + int(has_plan)) < 2


def _build_0320_retry_messages(qwen_messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    retry_messages = copy.deepcopy(qwen_messages)
    retry_suffix = (
        "请补充并修正上一版回答，必须包含：\n"
        "1) 核心结论（明确最可能诊断）；\n"
        "2) 关键依据/证据；\n"
        "3) 鉴别诊断（至少2项）；\n"
        "4) 建议与下一步检查或处置。\n"
        "要求：使用中文、避免重复、不要输出空泛内容。"
    )

    for msg in reversed(retry_messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content") or []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = str(item.get("text", "")).rstrip()
                item["text"] = f"{text}\n\n{retry_suffix}" if text else retry_suffix
                return retry_messages
        content.append({"type": "text", "text": retry_suffix})
        msg["content"] = content
        return retry_messages

    retry_messages.append({"role": "user", "content": [{"type": "text", "text": retry_suffix}]})
    return retry_messages


def base64_to_thumbnail(data_url: str, max_size: int = 200) -> str:
    if not data_url or not data_url.startswith("data:"):
        return data_url
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = img.size
        if w <= max_size and h <= max_size:
            return data_url
        if w > h:
            nw, nh = max_size, int(h * max_size / w)
        else:
            nw, nh = int(w * max_size / h), max_size
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"
    except Exception:
        return data_url


def generate_title_background(session_id: str, model_name: str, user_prompt: str, assistant_response: str):
    try:
        if model_name not in model_cache:
            return
        loaded = model_cache[model_name]
        model_inst = loaded["model"]
        model_type = loaded.get("type", "qwen")

        summary_prompt = (
            f"请根据以下对话生成一个非常简短的医学咨询标题（10个字以内）。\n"
            f"用户：{user_prompt[:200]}\n医生：{assistant_response[:200]}\n"
            "要求：直接输出标题，不要包含标点符号。"
        )
        title = ""

        if model_type == "qwen":
            processor = loaded["processor"]
            messages = [
                {"role": "system", "content": [{"type": "text", "text": "你是一个助手，负责为对话生成简短标题。"}]},
                {"role": "user", "content": [{"type": "text", "text": summary_prompt}]},
            ]
            try:
                text = processor.apply_chat_template(
                    messages,
                    tokenize=False,
                    add_generation_prompt=True,
                    chat_template_kwargs={"enable_thinking": False},
                )
            except TypeError:
                try:
                    text = processor.apply_chat_template(
                        messages,
                        tokenize=False,
                        add_generation_prompt=True,
                        enable_thinking=False,
                    )
                except TypeError:
                    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            inputs = processor(text=[text], padding=True, return_tensors="pt").to(model_inst.device)
            gen_kwargs = _build_generation_kwargs(
                max_tokens=20,
                temperature=0.3,
                top_p=0.95,
                top_k=20,
                min_p=0.0,
                repetition_penalty=1.0,
                presence_penalty=0.0,
                frequency_penalty=0.0,
            )
            generated_ids = model_inst.generate(**inputs, **gen_kwargs)
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            output_text = processor.batch_decode(generated_ids_trimmed, skip_special_tokens=True)
            title = strip_think(output_text[0] if output_text else "").strip()
        elif model_type == "hulumed":
            processor = loaded["processor"]
            tokenizer = loaded["tokenizer"]
            conversation = [{"role": "user", "content": [{"type": "text", "text": summary_prompt}]}]
            inputs = processor(conversation=conversation, add_generation_prompt=True, return_tensors="pt")
            for k, v in list(inputs.items()):
                if isinstance(v, torch.Tensor):
                    inputs[k] = v.to(model_inst.device)
            gen_kwargs = _build_generation_kwargs(
                max_tokens=20,
                temperature=0.3,
                top_p=0.95,
                top_k=20,
                min_p=0.0,
                repetition_penalty=1.0,
                presence_penalty=0.0,
                frequency_penalty=0.0,
                pad_token_id=tokenizer.eos_token_id,
            )
            output_ids = model_inst.generate(**inputs, **gen_kwargs)
            decoded = processor.batch_decode(output_ids, skip_special_tokens=True)
            title = strip_think(decoded[0] if decoded else "").strip()
        else:
            tokenizer = loaded["tokenizer"]
            title = strip_think(
                model_inst.chat(
                    msgs=[{"role": "user", "content": summary_prompt}],
                    image=None,
                    tokenizer=tokenizer,
                    max_new_tokens=20,
                )
            ).strip()

        title = title.replace('"', '').replace('\u201c', '').replace('\u201d', '').replace('\u3002', '')
        if len(title) > 20:
            title = title[:20]
        if title:
            conn = sqlite3.connect(DB_FILE)
            conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))
            conn.commit()
            conn.close()
            print(f"[/title] {title}", flush=True)
    except Exception as e:
        print(f"[/title] Failed: {e}", flush=True)


# ---------- 5. 基础查询接口 ----------

@app.get("/sessions")
def get_sessions():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("PRAGMA table_info(messages)")
    has_model = "model" in [row[1] for row in c.fetchall()]
    if has_model:
        query = """
            SELECT s.id, s.title,
                   (SELECT m.model FROM messages m WHERE m.session_id = s.id ORDER BY m.id ASC LIMIT 1)
            FROM sessions s ORDER BY (SELECT MAX(m2.id) FROM messages m2 WHERE m2.session_id = s.id) DESC LIMIT 50
        """
    else:
        query = """
            SELECT s.id, s.title, NULL FROM sessions s
            ORDER BY (SELECT MAX(m2.id) FROM messages m2 WHERE m2.session_id = s.id) DESC LIMIT 50
        """
    try:
        c.execute(query)
        rows = c.fetchall()
    except Exception:
        rows = []
    conn.close()
    return [{"id": r[0], "title": r[1], "msgs": [], "first_model": r[2]} for r in rows]


@app.get("/models")
def get_available_models():
    items = list(AVAILABLE_MODELS.items())

    def _sort_key(kv):
        name, _ = kv
        if name == DEMO_DEFAULT_MODEL:
            return (0, name)
        return (1, name)

    items.sort(key=_sort_key)
    models = []
    for name, cfg in items:
        models.append({
            "name": name,
            "path": cfg.path,
            "display_name": name,
            "supports_think": cfg.supports_think,
            "default_think": cfg.default_think,
            "recommended_params_instruct": getattr(cfg, "recommended_params_instruct", {}),
            "recommended_params_think": getattr(cfg, "recommended_params_think", {}),
            "recommended_max_tokens": getattr(cfg, "recommended_max_tokens", 32768),
            "recommended_max_tokens_think": getattr(cfg, "recommended_max_tokens_think", 8192),
            "benchmark_max_tokens": getattr(cfg, "benchmark_max_tokens", 81920),
        })
    default_name = DEMO_DEFAULT_MODEL if DEMO_DEFAULT_MODEL in AVAILABLE_MODELS else (models[0]["name"] if models else None)
    return {
        "models": models,
        "default_model": default_name,
        "vllm_external_base": None,
        "vllm_spawn_managed": False,
        "backend": "hf",
    }


@app.get("/history/{session_id}")
def get_history(
    session_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    thumb: bool = Query(default=True),
):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT role, content, images_json, model, use_system_prompt, enable_think "
        "FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
        (session_id, limit),
    )
    rows = list(reversed(c.fetchall()))
    conn.close()
    msgs = []
    for r in rows:
        images = json.loads(r[2]) if r[2] else None
        if images and thumb:
            images = [base64_to_thumbnail(u) for u in images]
        msg = {"role": r[0], "content": r[1], "images": images,
               "image": images[0] if images else None, "model": r[3] if len(r) > 3 else None}
        if r[0] == "assistant" and len(r) > 5:
            msg["use_system_prompt"] = bool(r[4]) if r[4] is not None else None
            msg["enable_think"] = bool(r[5]) if r[5] is not None else None
        msgs.append(msg)
    return msgs


# ---------- 6. 核心对话接口 ----------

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
):
    print(f"[/chat] model={model} think={enable_think} stream={stream}", flush=True)
    print(
        f"[/chat] params temp={temperature} top_p={top_p} top_k={top_k} min_p={min_p} "
        f"presence={presence_penalty} frequency={frequency_penalty} "
        f"repetition={repetition_penalty} max_tokens={max_tokens}",
        flush=True,
    )

    # A. 确保 session 存在
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
    if not c.fetchone():
        c.execute("INSERT INTO sessions (id, title) VALUES (?, ?)", (session_id, prompt[:10] or "新对话"))
        conn.commit()

    # B. 确保模型已加载
    try:
        loaded = ensure_model_loaded(model)
    except Exception as e:
        conn.close()
        raise HTTPException(status_code=500, detail=f"Load model failed: {e}")
    model_inst = loaded["model"]
    model_type = loaded.get("type", "qwen")
    default_think = getattr(AVAILABLE_MODELS.get(model), "default_think", False)
    model_cfg = AVAILABLE_MODELS.get(model)

    # 兼容旧前端：若开启 think 但仍传入旧的非 think 默认值，则自动切换到模型推荐 think 参数
    if model_cfg:
        recommended_params = (
            getattr(model_cfg, "recommended_params_think", {})
            if enable_think
            else getattr(model_cfg, "recommended_params_instruct", {})
        ) or {}
        recommended_max_tokens = (
            getattr(model_cfg, "recommended_max_tokens_think", max_tokens)
            if enable_think
            else getattr(model_cfg, "recommended_max_tokens", max_tokens)
        )
        using_legacy_defaults = (
            abs(float(temperature) - 0.7) < 1e-6
            and abs(float(top_p) - 0.8) < 1e-6
            and int(top_k) == 20
            and abs(float(min_p) - 0.0) < 1e-6
            and abs(float(presence_penalty) - 1.5) < 1e-6
            and abs(float(frequency_penalty) - 0.0) < 1e-6
            and abs(float(repetition_penalty) - 1.0) < 1e-6
        )
        if using_legacy_defaults:
            temperature = float(recommended_params.get("temperature", temperature))
            top_p = float(recommended_params.get("top_p", top_p))
            top_k = int(recommended_params.get("top_k", top_k))
            min_p = float(recommended_params.get("min_p", min_p))
            presence_penalty = float(recommended_params.get("presence_penalty", presence_penalty))
            frequency_penalty = float(recommended_params.get("frequency_penalty", frequency_penalty))
            repetition_penalty = float(recommended_params.get("repetition_penalty", repetition_penalty))
            if int(max_tokens) == 32768:
                max_tokens = int(recommended_max_tokens)

    # 0320 的 think 在超大 max_tokens 下容易出现长输出重复，自动做软上限保护
    if model == "G9-V-Med_260320" and enable_think and model_cfg:
        safe_think_cap = int(getattr(model_cfg, "recommended_max_tokens_think", 1024))
        if int(max_tokens) > max(1800, safe_think_cap):
            print(
                f"[/chat] 0320 think max_tokens soft-cap: {max_tokens} -> {safe_think_cap}",
                flush=True,
            )
            max_tokens = safe_think_cap

    print(
        f"[/chat] effective temp={temperature} top_p={top_p} top_k={top_k} min_p={min_p} "
        f"presence={presence_penalty} frequency={frequency_penalty} "
        f"repetition={repetition_penalty} max_tokens={max_tokens}",
        flush=True,
    )

    # C. 处理图片
    pil_images: List[Image.Image] = []
    base64_images: List[str] = []
    for img_file in image:
        raw = await img_file.read()
        pil = process_image(raw)
        if pil is None:
            continue
        pil_images.append(pil)
        base64_images.append(f"data:image/jpeg;base64,{base64.b64encode(raw).decode()}")

    # D. 存 user 消息到 DB
    c.execute(
        "INSERT INTO messages (session_id, role, content, images_json, model) VALUES (?, ?, ?, ?, ?)",
        (session_id, "user", prompt, json.dumps(base64_images) if base64_images else None, model),
    )
    conn.commit()

    # E. 维护内存上下文（PIL + 文本）
    if session_id not in session_context:
        session_context[session_id] = []
    msgs = session_context[session_id]
    user_content_pkg: List[Any] = []
    user_content_pkg.extend(pil_images)
    user_content_pkg.append(prompt)
    msgs.append({"role": "user", "content": user_content_pkg})
    is_first_turn = len(msgs) <= 1

    answer = ""
    try:
        # ---------------- qwen 系列 ----------------
        if model_type == "qwen":
            processor = loaded["processor"]
            qwen_messages = []
            if use_system_prompt:
                qwen_messages.append(
                    {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]}
                )

            for idx, m in enumerate(msgs):
                if m["role"] == "user":
                    content_list = []
                    is_current_turn = idx == len(msgs) - 1
                    for item in m["content"]:
                        if isinstance(item, str):
                            text = item
                            if is_current_turn and use_system_prompt:
                                text = "请严格遵循系统指令结构输出。\n\n" + text
                            content_list.append({"type": "text", "text": text})
                        elif isinstance(item, Image.Image):
                            content_list.append({"type": "image", "image": pil_to_base64(item)})
                    if content_list:
                        qwen_messages.append({"role": "user", "content": content_list})
                else:
                    txt = m["content"][0] if isinstance(m["content"], list) else m["content"]
                    qwen_messages.append(
                        {"role": "assistant", "content": [{"type": "text", "text": str(txt)}]}
                    )

            chat_tpl_kwargs = {"tokenize": False, "add_generation_prompt": True}
            if not enable_think:
                try:
                    text = processor.apply_chat_template(
                        qwen_messages,
                        **chat_tpl_kwargs,
                        chat_template_kwargs={"enable_thinking": False},
                    )
                except TypeError:
                    try:
                        text = processor.apply_chat_template(
                            qwen_messages,
                            **chat_tpl_kwargs,
                            enable_thinking=False,
                        )
                    except TypeError:
                        text = processor.apply_chat_template(qwen_messages, **chat_tpl_kwargs)
            else:
                text = processor.apply_chat_template(qwen_messages, **chat_tpl_kwargs)
                if not default_think:
                    text += "<think>\n"

            if HAS_QWEN_UTILS:
                image_inputs, video_inputs = process_vision_info(qwen_messages)
                inputs = processor(
                    text=[text],
                    images=image_inputs,
                    videos=video_inputs,
                    padding=True,
                    return_tensors="pt",
                )
            else:
                inputs = processor(
                    text=[text],
                    images=pil_images if pil_images else None,
                    padding=True,
                    return_tensors="pt",
                )

            for k, v in list(inputs.items()):
                if isinstance(v, torch.Tensor):
                    inputs[k] = v.to(model_inst.device)

            # qwen 支持真正流式
            if stream:
                conn.close()
                _session_id = session_id
                _prompt = prompt
                _model_name = model
                _msgs = msgs
                _enable_think = enable_think

                def qwen_stream_generator():
                    _cancel_flags[_session_id] = False
                    full_text = ""
                    streamer = TextIteratorStreamer(
                        processor.tokenizer,
                        skip_prompt=True,
                        skip_special_tokens=True,
                        clean_up_tokenization_spaces=False,
                    )
                    gen_kwargs = _build_generation_kwargs(
                        max_tokens=max_tokens,
                        temperature=temperature,
                        top_p=top_p,
                        top_k=top_k,
                        min_p=min_p,
                        repetition_penalty=repetition_penalty,
                        presence_penalty=presence_penalty,
                        frequency_penalty=frequency_penalty,
                        session_id=_session_id,
                        streamer=streamer,
                    )
                    th = Thread(target=model_inst.generate, kwargs={**inputs, **gen_kwargs}, daemon=True)
                    th.start()

                    try:
                        for chunk in streamer:
                            full_text += chunk
                            yield f"data: {json.dumps({'token': chunk})}\n\n"
                            # 运行中检测到明显循环时主动中止，避免前端被重复文本刷屏
                            if _looks_like_repetition_loop(full_text):
                                print("[/chat] repetitive loop detected in stream, stopping early", flush=True)
                                _cancel_flags[_session_id] = True
                                break
                        th.join(timeout=2)
                    except Exception as e:
                        import traceback

                        print(f"[stream] Error: {e}", flush=True)
                        print(traceback.format_exc(), flush=True)
                        yield f"data: {json.dumps({'error': str(e)})}\n\n"
                    finally:
                        _cancel_flags.pop(_session_id, None)

                    if _model_name == "G9-V-Med_260320" and not _has_safety_note(full_text):
                        note_chunk = f"\n\n{G9V_0320_SAFETY_NOTE}"
                        full_text += note_chunk
                        yield f"data: {json.dumps({'token': note_chunk})}\n\n"

                    db_text = full_text if _enable_think else strip_think(full_text)
                    db_text = _dedupe_repeated_content(db_text)
                    if _model_name == "G9-V-Med_260320":
                        db_text = _ensure_safety_note(db_text)
                    conn2 = sqlite3.connect(DB_FILE)
                    conn2.execute(
                        "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (_session_id, "assistant", db_text, None, _model_name, int(use_system_prompt), int(_enable_think)),
                    )
                    conn2.commit()
                    conn2.close()

                    ctx_text = strip_think(db_text)
                    _msgs.append({"role": "assistant", "content": [ctx_text]})
                    if len(_msgs) > 20:
                        session_context[_session_id] = _msgs[-20:]

                    if is_first_turn:
                        generate_title_background(_session_id, _model_name, _prompt, full_text)

                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    qwen_stream_generator(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )

            gen_kwargs = _build_generation_kwargs(
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                min_p=min_p,
                repetition_penalty=repetition_penalty,
                presence_penalty=presence_penalty,
                frequency_penalty=frequency_penalty,
            )
            generated_ids = model_inst.generate(**inputs, **gen_kwargs)
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            output_text = processor.batch_decode(
                generated_ids_trimmed,
                skip_special_tokens=True,
                clean_up_tokenization_spaces=False,
            )
            answer = output_text[0] if output_text else ""

            # 0320 偶发短答/空泛答复时自动重试一次（非流式）
            if model == "G9-V-Med_260320" and _needs_0320_retry(answer):
                print("[/chat] 0320 answer weak/short detected, retry once with conservative params", flush=True)
                try:
                    retry_messages = _build_0320_retry_messages(qwen_messages)
                    retry_tpl_kwargs = {"tokenize": False, "add_generation_prompt": True}
                    if not enable_think:
                        try:
                            retry_text = processor.apply_chat_template(
                                retry_messages,
                                **retry_tpl_kwargs,
                                chat_template_kwargs={"enable_thinking": False},
                            )
                        except TypeError:
                            try:
                                retry_text = processor.apply_chat_template(
                                    retry_messages,
                                    **retry_tpl_kwargs,
                                    enable_thinking=False,
                                )
                            except TypeError:
                                retry_text = processor.apply_chat_template(retry_messages, **retry_tpl_kwargs)
                    else:
                        retry_text = processor.apply_chat_template(retry_messages, **retry_tpl_kwargs)
                        if not default_think:
                            retry_text += "<think>\n"

                    if HAS_QWEN_UTILS:
                        retry_image_inputs, retry_video_inputs = process_vision_info(retry_messages)
                        retry_inputs = processor(
                            text=[retry_text],
                            images=retry_image_inputs,
                            videos=retry_video_inputs,
                            padding=True,
                            return_tensors="pt",
                        )
                    else:
                        retry_inputs = processor(
                            text=[retry_text],
                            images=pil_images if pil_images else None,
                            padding=True,
                            return_tensors="pt",
                        )

                    for k, v in list(retry_inputs.items()):
                        if isinstance(v, torch.Tensor):
                            retry_inputs[k] = v.to(model_inst.device)

                    if enable_think:
                        retry_max_tokens = min(
                            max(int(max_tokens), 768),
                            int(getattr(model_cfg, "recommended_max_tokens_think", 1024)),
                        )
                    else:
                        retry_max_tokens = min(max(int(max_tokens), 384), 1024)

                    retry_kwargs = _build_generation_kwargs(
                        max_tokens=retry_max_tokens,
                        temperature=0.5 if enable_think else min(float(temperature), 0.6),
                        top_p=0.88 if enable_think else min(float(top_p), 0.9),
                        top_k=min(int(top_k), 20),
                        min_p=max(float(min_p), 0.05) if enable_think else float(min_p),
                        repetition_penalty=max(float(repetition_penalty), 1.1 if enable_think else 1.05),
                        presence_penalty=0.0 if enable_think else float(presence_penalty),
                        frequency_penalty=float(frequency_penalty),
                    )
                    retry_generated_ids = model_inst.generate(**retry_inputs, **retry_kwargs)
                    retry_generated_ids_trimmed = [
                        out_ids[len(in_ids):] for in_ids, out_ids in zip(retry_inputs.input_ids, retry_generated_ids)
                    ]
                    retry_output_text = processor.batch_decode(
                        retry_generated_ids_trimmed,
                        skip_special_tokens=True,
                        clean_up_tokenization_spaces=False,
                    )
                    retry_answer = retry_output_text[0] if retry_output_text else ""
                    if retry_answer.strip():
                        answer = retry_answer
                        print("[/chat] 0320 retry succeeded", flush=True)
                except Exception as retry_err:
                    print(f"[/chat] 0320 retry failed: {retry_err}", flush=True)

        # ---------------- Hulu-Med ----------------
        elif model_type == "hulumed":
            processor = loaded["processor"]
            tokenizer = loaded["tokenizer"]
            tmp_dir = "tmp_hulumed_images"
            os.makedirs(tmp_dir, exist_ok=True)

            conversation = []
            for idx_msg, m in enumerate(msgs):
                role = m.get("role", "user")
                conv_content = []
                for idx_item, item in enumerate(m.get("content", [])):
                    if isinstance(item, str):
                        if item.strip():
                            conv_content.append({"type": "text", "text": item})
                    elif isinstance(item, Image.Image):
                        img_filename = f"{session_id}_{idx_msg}_{idx_item}_{uuid.uuid4().hex}.jpg"
                        img_path = os.path.join(tmp_dir, img_filename)
                        item.save(img_path, format="JPEG")
                        conv_content.append({"type": "image", "image": {"image_path": img_path}})
                if conv_content:
                    conversation.append({"role": role, "content": conv_content})

            if use_system_prompt:
                conversation.insert(0, {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]})
            if not conversation:
                conversation = [{"role": "user", "content": [{"type": "text", "text": prompt or "请回答"}]}]

            inputs = processor(conversation=conversation, add_generation_prompt=True, return_tensors="pt")
            if enable_think:
                think_ids = tokenizer.encode("<think>\n", add_special_tokens=False, return_tensors="pt")
                inputs["input_ids"] = torch.cat([inputs["input_ids"], think_ids], dim=-1)
                if "attention_mask" in inputs:
                    inputs["attention_mask"] = torch.cat(
                        [inputs["attention_mask"], torch.ones_like(think_ids)], dim=-1
                    )
            for k, v in list(inputs.items()):
                if isinstance(v, torch.Tensor):
                    inputs[k] = v.to(model_inst.device)
            if "pixel_values" in inputs and isinstance(inputs["pixel_values"], torch.Tensor):
                inputs["pixel_values"] = inputs["pixel_values"].to(model_inst.dtype)

            gen_kwargs = _build_generation_kwargs(
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                min_p=min_p,
                repetition_penalty=repetition_penalty,
                presence_penalty=presence_penalty,
                frequency_penalty=frequency_penalty,
                pad_token_id=tokenizer.eos_token_id,
            )
            output_ids = model_inst.generate(**inputs, **gen_kwargs)
            decoded = processor.batch_decode(output_ids, skip_special_tokens=True)
            answer = decoded[0].strip() if decoded else ""

        # ---------------- legacy ----------------
        else:
            tokenizer = loaded["tokenizer"]
            if enable_think:
                print(f"[/chat] Warning: legacy model '{model}' does not support think prompt injection", flush=True)

            chat_msgs = []
            system_prepended = False
            for m in list(msgs):
                if m["role"] == "user" and not system_prepended:
                    new_content = []
                    for item in m["content"]:
                        if isinstance(item, str):
                            new_content.append((SYSTEM_PROMPT + "\n\n---\n\n" + item) if use_system_prompt else item)
                            system_prepended = True
                        else:
                            new_content.append(item)
                    chat_msgs.append({"role": "user", "content": new_content})
                else:
                    chat_msgs.append(m)
            answer = model_inst.chat(
                msgs=chat_msgs,
                image=None,
                tokenizer=tokenizer,
                max_new_tokens=max_tokens,
                temperature=temperature,
            )

    except Exception as e:
        if msgs and msgs[-1]["role"] == "user":
            msgs.pop()
        conn.close()
        raise HTTPException(status_code=500, detail=f"Inference failed: {e}")

    # 输出后处理：关闭 think 时强制剔除标签，同时去掉重复段落/句子
    if not enable_think:
        answer = strip_think(answer)
    answer = _dedupe_repeated_content(answer)
    if model == "G9-V-Med_260320":
        answer = _ensure_safety_note(answer)

    c.execute(
        "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session_id, "assistant", answer, None, model, int(use_system_prompt), int(enable_think)),
    )
    conn.commit()
    conn.close()

    ctx_answer = strip_think(answer) if (enable_think or default_think) else answer
    msgs.append({"role": "assistant", "content": [ctx_answer]})
    if len(msgs) > 20:
        session_context[session_id] = msgs[-20:]

    if is_first_turn:
        background_tasks.add_task(generate_title_background, session_id, model, prompt, answer)

    # 非 qwen 的 stream 暂时降级为“单包 SSE”
    if stream:
        def fallback_stream():
            yield f"data: {json.dumps({'token': answer})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            fallback_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return {"response": answer, "processed_image": None}


# ---------- 7. 管理接口 ----------

@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    conn = sqlite3.connect(DB_FILE)
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    conn.commit()
    conn.close()
    session_context.pop(session_id, None)
    return {"status": "success"}


@app.put("/session/{session_id}/rename")
def rename_session(session_id: str, new_title: str = Form(...)):
    conn = sqlite3.connect(DB_FILE)
    conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (new_title, session_id))
    conn.commit()
    conn.close()
    return {"status": "success"}


# ---------- 8. System Prompt ----------

@app.get("/system-prompt")
def get_system_prompt():
    return {"prompt": SYSTEM_PROMPT}


@app.put("/system-prompt")
def update_system_prompt(prompt: str = Form(...)):
    global SYSTEM_PROMPT
    SYSTEM_PROMPT = prompt
    return {"prompt": SYSTEM_PROMPT}


# ---------- 9. 模型预加载接口（为兼容前端，保留原路由名） ----------

@app.get("/vllm/status")
def vllm_status():
    with _status_lock:
        st = dict(_backend_status)
    return {
        "managed": True,
        "external_base": None,
        "current_model": st.get("current_model"),
        "loading": bool(st.get("loading")),
        "error": st.get("error"),
        "backend": "hf",
    }


@app.post("/models/load")
async def preload_model(model: str = Form(...)):
    """前端选模型时调用，后台预加载 HF 模型（不阻塞 UI）"""
    if model not in AVAILABLE_MODELS:
        raise HTTPException(status_code=404, detail=f"Model {model} not found")
    if model in model_cache:
        _set_backend_status(current_model=model, loading=False, error="")
        return {"status": "ready", "model": model}
    with _status_lock:
        if _backend_status.get("loading"):
            return {"status": "loading", "model": model}

    _set_backend_status(loading=True, error="")

    def _bg():
        try:
            ensure_model_loaded(model)
        except Exception as e:
            print(f"[model] Preload failed: {e}", flush=True)
            _set_backend_status(loading=False, error=str(e))

    threading.Thread(target=_bg, daemon=True).start()
    return {"status": "loading", "model": model}


@app.post("/models/unload")
def unload_model(model: Optional[str] = Form(default=None)):
    unloaded = unload_cached_models(model)
    if model and not unloaded:
        return {"status": "ok", "unloaded": [], "message": f"{model} not in cache"}
    if not unloaded:
        return {"status": "ok", "unloaded": []}
    return {"status": "ok", "unloaded": unloaded}


# ---------- 10. 终止接口 ----------

@app.post("/chat/stop/{session_id}")
def stop_generation(session_id: str):
    if session_id in _cancel_flags:
        _cancel_flags[session_id] = True
        return {"status": "ok"}
    return {"status": "no_active_generation"}


@app.post("/chat/stop-think/{session_id}")
def stop_think(session_id: str):
    if session_id in _cancel_flags:
        _cancel_flags[session_id] = True
        return {"status": "ok"}
    return {"status": "no_active_think"}


# ---------- 启动 ----------
if __name__ == "__main__":
    _port = int(os.environ.get("SERVE_PORT", "8110"))
    uvicorn.run(app, host="0.0.0.0", port=_port)
