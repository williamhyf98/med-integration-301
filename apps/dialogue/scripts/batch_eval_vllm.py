"""
Batch eval: Qwen3.5-9B vs G9-V-Med-0320 on all 300 MedBench_VLM samples.
Directly hit vLLM OpenAI API with concurrent requests.
"""
import base64, json, os, sys, time, glob
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

MODELS = {
    "Qwen3.5-9B": {
        "base_url": "http://127.0.0.1:8100/v1",
        "model_id": "/local_data/work/MedEvalKit/Med_model/Qwen3.5-9B",
    },
    "G9-V-Med-0320": {
        "base_url": "http://127.0.0.1:8102/v1",
        "model_id": "/fast_share/chenchi/swift-train/output/qwen3.5-9b-medical-full-alldata/v1-20260403-193041/checkpoint-4890",
    },
    "Lingshu-32B": {
        "base_url": "http://127.0.0.1:8103/v1",
        "model_id": "/local_data/medical/models/Lingshu-32B",
    },
}

IMG_BASE = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/images"
QA_DIR  = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/MedBench_VLM_QA"
CONCURRENCY_PER_MODEL = 8
MAX_TOKENS = 2048

clients = {}
for name, cfg in MODELS.items():
    clients[name] = OpenAI(api_key="EMPTY", base_url=cfg["base_url"], timeout=180)

def img_to_data_url(path):
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = {"jpg":"jpeg","jpeg":"jpeg","png":"png","gif":"gif","bmp":"bmp"}.get(ext,"png")
    return f"data:image/{mime};base64,{b64}"

def load_all_cases():
    cases = []
    for jf in sorted(glob.glob(os.path.join(QA_DIR, "*.jsonl"))):
        task = os.path.splitext(os.path.basename(jf))[0]
        with open(jf, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                raw_ip = d.get("img_path") or []
                if isinstance(raw_ip, str):
                    raw_ip = [raw_ip]
                img_paths = []
                for ip in raw_ip:
                    full = os.path.join(IMG_BASE, ip)
                    if os.path.isfile(full):
                        img_paths.append(full)
                cases.append({
                    "task": task,
                    "id": d.get("other", {}).get("id", ""),
                    "question": d["question"],
                    "answer_ref": d.get("answer", ""),
                    "images": img_paths,
                })
    return cases

def run_one(model_name, case_idx, case):
    cfg = MODELS[model_name]
    client = clients[model_name]

    content_parts = []
    for ip in case["images"]:
        try:
            url = img_to_data_url(ip)
            content_parts.append({"type": "image_url", "image_url": {"url": url}})
        except Exception:
            pass
    content_parts.append({"type": "text", "text": case["question"]})

    messages = [{"role": "user", "content": content_parts}]

    try:
        resp = client.chat.completions.create(
            model=cfg["model_id"],
            messages=messages,
            max_tokens=MAX_TOKENS,
            temperature=0.3,
            top_p=0.8,
            extra_body={
                "chat_template_kwargs": {"enable_thinking": False},
            },
        )
        text = resp.choices[0].message.content or ""
    except Exception as e:
        text = f"[ERROR] {e}"

    return model_name, case_idx, text

def P(msg):
    print(msg, flush=True)

def main():
    cases = load_all_cases()
    P(f"Total cases: {len(cases)}")
    P(f"Models: {list(MODELS.keys())}")
    P(f"Concurrency per model: {CONCURRENCY_PER_MODEL}")

    results = {name: [""] * len(cases) for name in MODELS}
    total_jobs = len(cases) * len(MODELS)
    done_count = 0
    t0 = time.time()

    with ThreadPoolExecutor(max_workers=CONCURRENCY_PER_MODEL * len(MODELS)) as pool:
        futures = []
        for model_name in MODELS:
            for i, case in enumerate(cases):
                futures.append(pool.submit(run_one, model_name, i, case))

        for fut in as_completed(futures):
            model_name, idx, text = fut.result()
            results[model_name][idx] = text
            done_count += 1
            if done_count % 20 == 0 or done_count == total_jobs:
                elapsed = time.time() - t0
                rate = done_count / elapsed if elapsed > 0 else 0
                eta = (total_jobs - done_count) / rate if rate > 0 else 0
                P(f"  Progress: {done_count}/{total_jobs}  ({elapsed:.0f}s elapsed, ETA {eta:.0f}s)")

    elapsed = time.time() - t0
    print(f"\nAll done in {elapsed:.1f}s")

    out = []
    for i, case in enumerate(cases):
        entry = {
            "index": i,
            "task": case["task"],
            "id": case["id"],
            "question": case["question"],
            "answer_ref": case["answer_ref"],
            "images": case["images"],
        }
        for name in MODELS:
            entry[name] = results[name][i]
        out.append(entry)

    out_file = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_all_results.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"Saved to {out_file}")

    for task in sorted(set(c["task"] for c in cases)):
        task_indices = [i for i, c in enumerate(cases) if c["task"] == task]
        print(f"  {task}: {len(task_indices)} cases")

if __name__ == "__main__":
    main()
