"""
Final comparison: run original benchmark questions through the demo backend
and output results to comparison_final.json + comparison_final.txt
"""
import base64
import json
import os
import time
import requests

for k in ["http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"]:
    os.environ.pop(k, None)

BACKEND = "http://127.0.0.1:8000"
IMG_ROOT = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/images"
EVAL_DIR = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/eval_results"
OUT_JSON = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/comparison_final.json"
OUT_TXT = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/comparison_final.txt"

base_dir = f"{EVAL_DIR}/round0_format_qwen35_9b_base_20260327_162059"
with open(f"{base_dir}/raw_results.json") as f:
    base_raw = json.load(f)
with open(f"{base_dir}/details.json") as f:
    base_det = json.load(f)

import ast
def parse_scores(s):
    if isinstance(s, dict): return s
    try: return ast.literal_eval(str(s))
    except: return {}

stage2_dir = f"{EVAL_DIR}/round0_format_stage2_nothink_20260328_043508"
with open(f"{stage2_dir}/details.json") as f:
    s2_det = json.load(f)

target_ids = {(159, 'MedClass'), (196, 'MedClass'), (67, 'MedClass'), (80, 'MedClass'), (15, 'MedGen')}

CASES = []
for idx, d in enumerate(base_det):
    key = (d['id'], d['task'])
    if key in target_ids:
        raw = base_raw[idx]
        b_sc = parse_scores(d['scores'])
        s2_sc = parse_scores(s2_det[idx]['scores'])
        imgs = raw.get('_img_paths', [])
        if not imgs:
            continue
        CASES.append({
            "name": f"{d['task']}/{d['id']}",
            "question": raw['question'],
            "images": imgs,
            "offline_base_acc": b_sc.get('medical_accuracy', 0),
            "offline_stage2_acc": s2_sc.get('medical_accuracy', 0),
        })

MODELS = ["Qwen3.5-9B", "Qwen3.5-9B-stage2-20000"]

def load_model(model_name):
    r = requests.post(f"{BACKEND}/models/load", data={"model": model_name}, timeout=30)
    r.raise_for_status()

def run_chat(session_id, question, image_paths, model):
    files = []
    for img_rel in image_paths:
        full_path = os.path.join(IMG_ROOT, img_rel)
        mime = "image/jpeg" if full_path.lower().endswith((".jpg", ".jpeg")) else "image/png"
        files.append(("image", (os.path.basename(full_path), open(full_path, "rb"), mime)))

    data = {
        "session_id": session_id,
        "prompt": question,
        "model": model,
        "use_system_prompt": "false",
        "enable_think": "false",
        "stream": "true",
        "temperature": "0.7",
        "top_p": "0.8",
        "top_k": "20",
        "presence_penalty": "1.5",
        "max_tokens": "2048",
    }

    resp = requests.post(f"{BACKEND}/chat", data=data, files=files, stream=True, timeout=120)
    resp.raise_for_status()

    full_text = ""
    for line in resp.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data: "):
            continue
        payload = line[6:]
        if payload == "[DONE]":
            break
        try:
            d = json.loads(payload)
            token = d.get("token", "")
            full_text += token
        except json.JSONDecodeError:
            pass

    for f_tuple in files:
        f_tuple[1][1].close()

    return full_text.strip()


log_lines = []
def log(msg):
    print(msg)
    log_lines.append(msg)

results = []
for case_idx, case in enumerate(CASES):
    log(f"\n{'='*60}")
    log(f"Case {case_idx+1}: {case['name']}")
    log(f"  Offline: base_acc={case['offline_base_acc']}, stage2_acc={case['offline_stage2_acc']}")
    log(f"  Images: {case['images']}")
    log(f"  Question: {case['question'][:100]}...")

    case_results = {
        "case": case["name"],
        "question": case["question"],
        "images": case["images"],
        "offline_base_acc": case["offline_base_acc"],
        "offline_stage2_acc": case["offline_stage2_acc"],
    }

    for model in MODELS:
        log(f"\n  --- {model} ---")
        load_model(model)
        time.sleep(0.5)
        sid = f"final-cmp-{case_idx}-{model.replace('.','_').replace('-','_')}-{int(time.time())}"
        try:
            response = run_chat(sid, case["question"], case["images"], model)
            log(f"  Response ({len(response)} chars): {response[:200]}...")
            case_results[model] = response
        except Exception as e:
            log(f"  ERROR: {e}")
            case_results[model] = f"ERROR: {e}"

    results.append(case_results)

with open(OUT_JSON, "w") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)

log(f"\n\n{'='*60}")
log("FINAL COMPARISON SUMMARY")
log('='*60)
for r in results:
    log(f"\n--- {r['case']} ---")
    log(f"  Offline scores: base_acc={r['offline_base_acc']}, stage2_acc={r['offline_stage2_acc']}")
    for model in MODELS:
        resp = r.get(model, "N/A")
        log(f"  {model}: {resp[:200]}...")

with open(OUT_TXT, "w") as f:
    f.write("\n".join(log_lines))

log(f"\nSaved to {OUT_JSON} and {OUT_TXT}")
