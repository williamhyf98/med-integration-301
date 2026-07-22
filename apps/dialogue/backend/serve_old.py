import sqlite3
import json
import uuid
from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from typing import List, Dict, Optional, Any
from transformers import AutoTokenizer, AutoModel, Qwen3VLForConditionalGeneration, AutoProcessor
import torch
from PIL import Image
import io
import uvicorn
from fastapi.middleware.cors import CORSMiddleware
import base64

from model_config import AVAILABLE_MODELS, ModelConfig

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- 数据库初始化 ---
DB_FILE = "chat_history.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    # 1. 会话表 (存储左侧列表)
    c.execute('''CREATE TABLE IF NOT EXISTS sessions
                 (id TEXT PRIMARY KEY, title TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # 2. 消息表 (存储右侧对话)
    # content_json 存储文本内容或图片路径，images_json 存储图片 Base64 或路径
    c.execute('''CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, 
                  session_id TEXT, 
                  role TEXT, 
                  content TEXT, 
                  images_json TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.commit()
    conn.close()

init_db()

# --- 模型加载 (保持不变) ---
model_cache: Dict[str, Dict] = {}
# 这里的 session_context 依然用于内存中的推理上下文，但数据源头来自 DB
session_context: Dict[str, List[Dict[str, Any]]] = {} 

def process_image(file_bytes: bytes) -> Image.Image:
    try:
        return Image.open(io.BytesIO(file_bytes)).convert("RGB")
    except Exception:
        return None

def load_model(model_name: str):
    if model_name in model_cache: 
        return model_cache[model_name]
    
    config = AVAILABLE_MODELS[model_name]
    print(f"Loading {model_name}...")
    
    if model_name == "Qwen3VL":
        # Qwen3VL 加载方式
        model = Qwen3VLForConditionalGeneration.from_pretrained(
            config.path, 
            trust_remote_code=True, 
            dtype=config.dtype,  # 改为 dtype
            device_map="auto"     # 使用 accelerate 自动分配
        ).eval()
        processor = AutoProcessor.from_pretrained(config.path, trust_remote_code=True)
        model_cache[model_name] = {"model": model, "processor": processor}
    else:
        # 9G4B-V-Med 加载方式
        tokenizer = AutoTokenizer.from_pretrained(config.path, trust_remote_code=True)
        model = AutoModel.from_pretrained(
            config.path, 
            trust_remote_code=True, 
            torch_dtype=config.dtype
        ).to(config.device).eval()
        model_cache[model_name] = {"tokenizer": tokenizer, "model": model}
    
    return model_cache[model_name]

# --- 新增接口：获取所有会话 ---
@app.get("/sessions")
def get_sessions():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    # 按时间倒序排列
    c.execute("SELECT id, title FROM sessions ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    
    sessions = []
    for r in rows:
        sessions.append({"id": r[0], "title": r[1], "msgs": []}) # msgs 先给空，点击时再加载，或者你也可以一次性加载
    return sessions

# --- 新增接口：获取所有可用模型列表 ---
@app.get("/models")
def get_available_models():
    """返回所有可用的模型列表"""
    models = []
    for model_name, config in AVAILABLE_MODELS.items():
        models.append({
            "name": model_name,
            "path": config.path,
            "display_name": model_name  # 前端显示用
        })
    return {"models": models}

# --- 新增接口：获取指定会话的历史消息 ---
@app.get("/history/{session_id}")
def get_history(session_id: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT role, content, images_json FROM messages WHERE session_id = ? ORDER BY id ASC", (session_id,))
    rows = c.fetchall()
    conn.close()
    
    msgs = []
    for r in rows:
        images = json.loads(r[2]) if r[2] else None
        # 如果 images 是空的，但这是 user 消息，可能是纯文本；如果是 assistant，images 可能是 None
        msgs.append({
            "role": r[0],
            "content": r[1],
            "images": images,
            # 前端兼容性处理：如果是单图逻辑
            "image": images[0] if images and len(images) > 0 else None 
        })
    return msgs

# --- 核心 Chat 接口 (包含写入 DB) ---
@app.post("/chat")
async def chat(
    prompt: str = Form(...),
    session_id: str = Form(...),
    model: str = Form(...),
    image: List[UploadFile] = File(default=[]), 
    max_tokens: int = Form(1024),
    temperature: float = Form(0.7)
):
    # 1. 数据库：检查 Session 是否存在，不存在则创建
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
    if not c.fetchone():
        # 新会话，取前10个字做标题
        title = prompt[:10] if prompt else "新对话"
        c.execute("INSERT INTO sessions (id, title) VALUES (?, ?)", (session_id, title))
        conn.commit()
    
    # 2. 处理图片 -> 转 PIL (用于推理) & 转 Base64 (用于存库返回)
    loaded = load_model(model)
    model_inst = loaded["model"]

    pil_images = []
    base64_images = []

    for img_file in image:
        content = await img_file.read()
        pil_img = process_image(content)
        if pil_img:
            pil_images.append(pil_img)
            # 转 Base64 存库 (注意：生产环境建议存文件路径，不要存 Base64 进 DB，这里为了 Demo 方便)
            encoded = base64.b64encode(content).decode('utf-8')
            base64_images.append(f"data:image/jpeg;base64,{encoded}")

    # 3. 数据库：保存 User 消息
    c.execute("INSERT INTO messages (session_id, role, content, images_json) VALUES (?, ?, ?, ?)",
              (session_id, "user", prompt, json.dumps(base64_images) if base64_images else None))
    conn.commit()

    # 4. 模型推理
    try:
        # Qwen3VL 和 Qwen3VL-Medical 使用相同的 generate() 接口
        if model in ["Qwen3VL", "Qwen3VL-Medical"]:
            # ============ Qwen3VL/Qwen3VL-Medical 推理流程 ============
            processor = loaded["processor"]
            
            # 构造消息格式
            messages = [
                {
                    "role": "user",
                    "content": [
                        # 如果有图片，添加图片内容
                        *[{"type": "image", "image": img} for img in pil_images],
                        # 添加文本内容
                        {"type": "text", "text": prompt}
                    ]
                }
            ]
            
            # 使用 processor 处理消息
            inputs = processor.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=True,
                return_tensors="pt"
            )
            inputs = inputs.to(model_inst.device)
            
            # 生成
            generated_ids = model_inst.generate(
                **inputs,
                max_new_tokens=max_tokens,
                temperature=temperature
            )
            
            # 提取新生成的 token
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            
            # 解码输出
            output_text = processor.batch_decode(
                generated_ids_trimmed, 
                skip_special_tokens=True, 
                clean_up_tokenization_spaces=False
            )
            answer = output_text[0] if output_text else ""
            
        else:
            # ============ 9G4B-V-Med 推理流程 ============
            tokenizer = loaded["tokenizer"]
            
            # 4. 推理上下文维护 (内存)
            if session_id not in session_context:
                session_context[session_id] = []
            
            msgs = session_context[session_id]
            user_content = []
            for img in pil_images:
                user_content.append(img)
            user_content.append(prompt)
            msgs.append({"role": "user", "content": user_content})

            # 推理
            res = model_inst.chat(
                msgs=msgs,
                image=None,
                tokenizer=tokenizer,
                max_new_tokens=max_tokens,
                temperature=temperature
            )
            answer = res
            
            # 更新内存历史
            msgs.append({"role": "assistant", "content": [answer]})
            if len(msgs) > 20: 
                session_context[session_id] = msgs[-20:]
                
    except Exception as e:
        conn.close()
        print(f"推理错误: {str(e)}")
        raise HTTPException(status_code=500, detail=f"推理失败: {str(e)}")

    # 5. 数据库：保存 Assistant 消息
    c.execute("INSERT INTO messages (session_id, role, content, images_json) VALUES (?, ?, ?, ?)",
              (session_id, "assistant", answer, None))
    conn.commit()
    conn.close()

    return {
        "response": answer,
        "processed_image": None 
    }

# --- 新增：删除会话接口 ---
@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    c.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    conn.commit()
    conn.close()
    
    # 清理内存
    if session_id in session_context:
        del session_context[session_id]
    return {"status": "success"}

# --- 新增：重命名会话接口 ---
@app.put("/session/{session_id}/rename")
def rename_session(session_id: str, new_title: str = Form(...)):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE sessions SET title = ? WHERE id = ?", (new_title, session_id))
    conn.commit()
    conn.close()
    return {"status": "success"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)