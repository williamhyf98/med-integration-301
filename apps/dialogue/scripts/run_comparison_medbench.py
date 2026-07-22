"""
Run Qwen3.5-9B vs G9-V-Med-0320 on MedBench_VLM tasks.
Pick diverse tasks, send images, compare outputs.
"""
import json, os, sys, time, requests, glob

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

API = "http://127.0.0.1:8000"
MODELS = ["Qwen3.5-9B", "G9-V-Med-0320"]
IMG_BASE = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/images"
QA_DIR = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/MedBench_VLM_QA"

TASKS = [
    "MedClass",    # 影像分类诊断
    "MedVQA",      # 视觉问答
    "MedDiffDx",   # 鉴别诊断
    "MedGen",      # 报告生成
    "MedTherapy",  # 治疗方案
    "MedCourse",   # 病程评估
    "MedDetect",   # 病灶检测
    "MedSeqIm",    # 序列影像
]

PICK_PER_TASK = 2

def load_cases(task, n):
    path = os.path.join(QA_DIR, f"{task}.jsonl")
    cases = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            img_paths = d.get("img_path", [])
            resolved = []
            for ip in img_paths:
                full = os.path.join(IMG_BASE, ip)
                if os.path.isfile(full):
                    resolved.append(full)
            if not resolved and img_paths and img_paths[0] != "none":
                continue
            cases.append({
                "task": task,
                "question": d["question"],
                "images": resolved,
                "id": d.get("other", {}).get("id", ""),
                "answer": d.get("answer", ""),
            })
            if len(cases) >= n:
                break
    return cases

def call_model(model, question, image_paths, timeout=120):
    sid = f"cmp-{model}-{int(time.time()*1000)}"
    data = {
        "prompt": question,
        "session_id": sid,
        "model": model,
        "stream": "false",
        "max_tokens": "2048",
        "enable_think": "false",
        "use_system_prompt": "true",
        "temperature": "0.3",
        "top_p": "0.8",
    }
    files = []
    for ip in image_paths:
        files.append(("image", (os.path.basename(ip), open(ip, "rb"), "image/png")))
    try:
        resp = requests.post(f"{API}/chat", data=data, files=files, timeout=timeout)
        resp.raise_for_status()
        answer = resp.json().get("response", "")
    except Exception as e:
        answer = f"[ERROR] {e}"
    finally:
        for _, fobj in files:
            fobj[1].close()
    # cleanup
    try:
        import sqlite3
        conn = sqlite3.connect("/local_data/huojianfan/med-integration-301/apps/dialogue/backend/chat_history.db")
        conn.execute("DELETE FROM messages WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
        conn.commit()
        conn.close()
    except:
        pass
    return answer

all_cases = []
for task in TASKS:
    cases = load_cases(task, PICK_PER_TASK)
    all_cases.extend(cases)
    print(f"Loaded {len(cases)} from {task}")

print(f"\nTotal cases: {len(all_cases)}")
print(f"Models: {MODELS}")
print("="*80)

results = []
for i, case in enumerate(all_cases):
    print(f"\n[{i+1}/{len(all_cases)}] Task={case['task']} id={case['id']} imgs={len(case['images'])}")
    q_preview = case["question"][:120].replace("\n", " ")
    print(f"  Q: {q_preview}...")

    responses = {}
    for model in MODELS:
        print(f"  Running {model}...", end=" ", flush=True)
        t0 = time.time()
        resp = call_model(model, case["question"], case["images"])
        dt = time.time() - t0
        responses[model] = resp
        preview = resp[:100].replace("\n", " ")
        print(f"({dt:.1f}s) => {preview}...")

    results.append({
        "index": i,
        "task": case["task"],
        "id": case["id"],
        "question": case["question"],
        "images": case["images"],
        "answer_ref": case["answer"],
        "responses": responses,
    })

out_file = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_comparison.json"
with open(out_file, "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)

print("\n" + "="*80)
print(f"Done! Results saved to {out_file}")
print(f"Total: {len(results)} cases across {len(set(r['task'] for r in results))} task types")
