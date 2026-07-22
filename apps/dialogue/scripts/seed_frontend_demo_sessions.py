#!/usr/bin/env python3
"""
Seed 10 demo sessions into chat_history.db by directly writing SQLite.
No HTTP calls — fast and reliable.

5 text cases: run G9-V-Med via vLLM OpenAI-compatible endpoint.
5 multimodal cases: copy images from source DB, run G9-V-Med.
"""
import base64
import hashlib
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime

from openai import OpenAI

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_SCRIPT_DIR, "..", "backend"))
sys.path.insert(0, _SCRIPT_DIR)
sys.path.insert(0, _BACKEND_DIR)
from run_eval_cases import CASES, build_prompt

DB_FILE = os.path.join(_BACKEND_DIR, "chat_history.db")
BACKUP_DB = "/local_data/medical/models/chat_history.db.bak"
DEMO_PREFIX = "[DEMO]"
CHAT_PREFIX = "[CHAT]"

VLLM_49000_BASE = "http://127.0.0.1:8102/v1"
VLLM_49000_MODEL_ID = "/local_data/work/MedEvalKit/Med_model/0417-49000"
MODEL_NAME = "G9-V-Med-0417-49000"

client = OpenAI(api_key="EMPTY", base_url=VLLM_49000_BASE, timeout=600)

TEXT_INDICES = [0, 2, 3, 7, 8]
TEXT_TITLES = {
    0: "外胚间充质来源辨析",
    2: "统计显著性证据解读",
    3: "导管术后胆固醇栓塞综合征",
    7: "胎粪污染后的产科急诊处置",
    8: "II型呼吸衰竭机制辨析",
}

MM_CASES = [
    {
        "title": "胸片实变判断",
        "source_db": DB_FILE,
        "source_sid": "ea065257-d73f-4516-aa32-e6a9bd62c666",
        "display_prompt": None,
    },
    {
        "title": "牙根尖周病变判断",
        "source_db": BACKUP_DB,
        "source_sid": "589ea374-f0f1-4b6c-98b8-af31953e4067",
        "display_prompt": "我的牙是什么情况呢？请告诉我诊断依据、诊断结论和建议。",
    },
    {
        "title": "舌部恶性病变识别",
        "source_db": BACKUP_DB,
        "source_sid": "e6b8eac5-0c22-4072-b255-f20586bcec67",
        "display_prompt": "我的舌头可能是什么情况？请按照观察、医学解读和诊断结论来回答。",
    },
    {
        "title": "阻生牙拔除评估",
        "source_db": BACKUP_DB,
        "source_sid": "0d8e9e93-43f2-4c6c-82d4-a52cd02c4043",
        "display_prompt": "请分析这两张图像的内容，并判断我是否需要拔牙，同时说明诊断依据、诊断结论和建议。",
    },
    {
        "title": "口腔扁平苔藓判断",
        "source_db": BACKUP_DB,
        "source_sid": "c35f7e66-9d71-4fea-abc7-ca8186a34856",
        "display_prompt": "这是什么问题？请告诉我诊断依据、诊断结论以及建议。",
    },
]


def db_connect(path=DB_FILE):
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def delete_old_demos():
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT id FROM sessions WHERE title LIKE ?", (f"{DEMO_PREFIX}%",))
    sids = [r[0] for r in cur.fetchall()]
    for sid in sids:
        cur.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
        cur.execute("DELETE FROM sessions WHERE id = ?", (sid,))
    conn.commit()
    conn.close()
    print(f"Deleted {len(sids)} old demo sessions")


def insert_session(conn, sid, title):
    now = datetime.now().isoformat()
    conn.execute("INSERT INTO sessions (id, title, created_at) VALUES (?, ?, ?)", (sid, title, now))


def insert_message(conn, sid, role, content, model, images_json=None):
    now = datetime.now().isoformat()
    conn.execute(
        "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, created_at) "
        "VALUES (?, ?, ?, ?, ?, 0, 0, ?)",
        (sid, role, content, images_json, model, now),
    )


def cache_translation(conn, text, translation):
    if not text or not translation:
        return
    text = text.strip()
    translation = translation.strip()
    if not text or not translation:
        return
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    now = datetime.now().isoformat()
    conn.execute(
        """INSERT INTO translation_cache (text_hash, source_text, translation, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(text_hash) DO UPDATE SET
             source_text=excluded.source_text, translation=excluded.translation, updated_at=excluded.updated_at""",
        (text_hash, text, translation, now, now),
    )


def run_inference(prompt, images_b64=None):
    messages = [{"role": "user", "content": prompt}]
    if images_b64:
        content_parts = []
        for b64 in images_b64:
            if b64.startswith("data:"):
                url = b64
            else:
                url = f"data:image/jpeg;base64,{b64}"
            content_parts.append({"type": "image_url", "image_url": {"url": url}})
        content_parts.append({"type": "text", "text": prompt})
        messages = [{"role": "user", "content": content_parts}]

    resp = client.chat.completions.create(
        model=VLLM_49000_MODEL_ID,
        messages=messages,
        temperature=0,
        top_p=0.001,
        max_tokens=4096,
        seed=42,
        extra_body={"repetition_penalty": 1.0, "chat_template_kwargs": {"enable_thinking": False}},
    )
    return resp.choices[0].message.content or ""


def fetch_source_images(source_db, source_sid):
    conn = sqlite3.connect(source_db)
    cur = conn.cursor()
    cur.execute(
        "SELECT content, images_json FROM messages WHERE session_id = ? AND role = 'user' ORDER BY id ASC LIMIT 1",
        (source_sid,),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return "", []
    original_prompt = row[0] or ""
    images = json.loads(row[1]) if row[1] else []
    return original_prompt, images


def seed_text_cases(conn):
    for idx in TEXT_INDICES:
        case = CASES[idx]
        title = TEXT_TITLES[idx]
        prompt = build_prompt(case)
        print(f"[TEXT] {title} ... ", end="", flush=True)

        response = run_inference(prompt)

        sid = str(uuid.uuid4())
        session_title = f"{DEMO_PREFIX} [文本] {title}"
        insert_session(conn, sid, session_title)
        insert_message(conn, sid, "user", prompt, MODEL_NAME)
        insert_message(conn, sid, "assistant", response, MODEL_NAME)
        conn.commit()
        print(f"{len(response)} chars")


def seed_mm_cases(conn):
    for item in MM_CASES:
        title = item["title"]
        original_prompt, images = fetch_source_images(item["source_db"], item["source_sid"])
        display_prompt = item.get("display_prompt") or original_prompt

        print(f"[MM] {title} ({len(images)} imgs) ... ", end="", flush=True)

        response = run_inference(original_prompt, images_b64=images)

        sid = str(uuid.uuid4())
        session_title = f"{DEMO_PREFIX} [多模态] {title}"
        insert_session(conn, sid, session_title)
        images_json = json.dumps(images) if images else None
        insert_message(conn, sid, "user", display_prompt, MODEL_NAME, images_json=images_json)
        insert_message(conn, sid, "assistant", response, MODEL_NAME)
        conn.commit()
        print(f"{len(response)} chars")


def main():
    delete_old_demos()

    conn = db_connect()
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS translation_cache
                     (text_hash TEXT PRIMARY KEY,
                      source_text TEXT,
                      translation TEXT,
                      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                      updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
        )
        conn.commit()

        seed_text_cases(conn)
        seed_mm_cases(conn)
    finally:
        conn.close()

    print("\nDone. Seeded 10 frontend demo sessions.")


if __name__ == "__main__":
    main()
