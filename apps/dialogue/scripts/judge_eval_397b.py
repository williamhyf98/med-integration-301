"""
Use Qwen3.5-397B as judge to evaluate model answers on MedBench_VLM.
Supports --model flag: 'g9v' (default) or 'qwen'.
"""
import argparse, base64, json, os, sys, time, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

parser = argparse.ArgumentParser()
parser.add_argument("--model", choices=["g9v", "qwen"], default="g9v")
parser.add_argument("--concurrency", type=int, default=4)
args = parser.parse_args()

TARGET_MODEL = "G9-V-Med-0320" if args.model == "g9v" else "Qwen3.5-9B"
JUDGE_BASE_URL = "http://10.31.112.47:8000/v1"
JUDGE_MODEL_ID = "./Qwen3.5-397B-A17B-GPTQ-Int4"
CONCURRENCY = args.concurrency
MAX_TOKENS = 2048

client = OpenAI(api_key="EMPTY", base_url=JUDGE_BASE_URL, timeout=300)

JUDGE_PROMPT = """你是一位资深医学专家评审。请根据以下医学影像问答，评估【待评答案】的质量。

## 评分标准（1-5分）
- **5分**: 答案完全正确，专业且全面，格式规范
- **4分**: 答案基本正确，有小瑕疵但不影响核心判断
- **3分**: 答案部分正确，有明显遗漏或小错误
- **2分**: 答案存在较大错误，但有部分可取之处
- **1分**: 答案完全错误或未能回答问题

## 原始问题
{question}

## 待评答案
{answer}

## 请输出
请先简要分析答案的优缺点（2-3句话），然后给出评分。
严格按以下JSON格式输出：
```json
{{"score": <1-5>, "reason": "<简要评价>"}}
```"""

def img_to_data_url(path):
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = {"jpg":"jpeg","jpeg":"jpeg","png":"png","gif":"gif","bmp":"bmp"}.get(ext,"png")
    return f"data:image/{mime};base64,{b64}"

def judge_one(idx, item):
    question = item["question"]
    answer = item[TARGET_MODEL]
    images = item.get("images", [])

    prompt_text = JUDGE_PROMPT.format(question=question, answer=answer)

    content_parts = []
    for ip in images:
        if os.path.isfile(ip):
            try:
                url = img_to_data_url(ip)
                content_parts.append({"type": "image_url", "image_url": {"url": url}})
            except Exception:
                pass
    content_parts.append({"type": "text", "text": prompt_text})

    messages = [{"role": "user", "content": content_parts}]

    try:
        resp = client.chat.completions.create(
            model=JUDGE_MODEL_ID,
            messages=messages,
            max_tokens=MAX_TOKENS,
            temperature=0.1,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        text = resp.choices[0].message.content or ""
    except Exception as e:
        text = f"[ERROR] {e}"

    score = None
    reason = ""
    try:
        m = re.search(r'\{[^}]*"score"\s*:\s*(\d)[^}]*"reason"\s*:\s*"([^"]*)"[^}]*\}', text)
        if not m:
            m = re.search(r'"score"\s*:\s*(\d)', text)
        if m:
            score = int(m.group(1))
            reason = m.group(2) if m.lastindex >= 2 else ""
    except Exception:
        pass

    return idx, score, reason, text

def P(msg):
    print(msg, flush=True)

def main():
    with open("/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_all_results.json") as f:
        data = json.load(f)

    P(f"Target model: {TARGET_MODEL}")
    P(f"Total cases: {len(data)}")
    P(f"Judge: {JUDGE_MODEL_ID} @ {JUDGE_BASE_URL}")
    P(f"Concurrency: {CONCURRENCY}")
    P("")

    results = [None] * len(data)
    done_count = 0
    t0 = time.time()
    total = len(data)

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futures = [pool.submit(judge_one, i, item) for i, item in enumerate(data)]

        for fut in as_completed(futures):
            idx, score, reason, raw = fut.result()
            results[idx] = {"score": score, "reason": reason, "raw_judge": raw}
            done_count += 1
            if done_count % 10 == 0 or done_count == total:
                elapsed = time.time() - t0
                rate = done_count / elapsed if elapsed > 0 else 0
                eta = (total - done_count) / rate if rate > 0 else 0
                scored = sum(1 for r in results if r and r["score"] is not None)
                P(f"  Progress: {done_count}/{total}  (scored: {scored}, {elapsed:.0f}s elapsed, ETA {eta:.0f}s)")

    elapsed = time.time() - t0
    P(f"\nAll done in {elapsed:.1f}s")

    for i in range(len(data)):
        data[i]["judge_score"] = results[i]["score"] if results[i] else None
        data[i]["judge_reason"] = results[i]["reason"] if results[i] else ""
        data[i]["judge_raw"] = results[i]["raw_judge"] if results[i] else ""

    suffix = "g9v" if args.model == "g9v" else "qwen"
    out_file = f"/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_judge_{suffix}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    P(f"Saved to {out_file}")

    P("\n" + "=" * 80)
    P(f"{TARGET_MODEL} 评分汇总 (by 397B Judge)")
    P("=" * 80)

    tasks = {}
    for item in data:
        task = item["task"]
        if task not in tasks:
            tasks[task] = []
        tasks[task].append(item)

    P(f"{'Task':<15} {'样本数':>6} {'有评分':>6} {'平均分':>8} {'5分':>5} {'4分':>5} {'3分':>5} {'2分':>5} {'1分':>5}")
    P("-" * 80)

    all_scores = []
    for task in sorted(tasks.keys()):
        items = tasks[task]
        scores = [it["judge_score"] for it in items if it["judge_score"] is not None]
        all_scores.extend(scores)
        avg = sum(scores) / len(scores) if scores else 0
        dist = {s: scores.count(s) for s in [5,4,3,2,1]}
        P(f"{task:<15} {len(items):>6} {len(scores):>6} {avg:>8.2f} {dist[5]:>5} {dist[4]:>5} {dist[3]:>5} {dist[2]:>5} {dist[1]:>5}")

    if all_scores:
        avg_all = sum(all_scores) / len(all_scores)
        dist_all = {s: all_scores.count(s) for s in [5,4,3,2,1]}
        P("-" * 80)
        P(f"{'总计':<15} {len(data):>6} {len(all_scores):>6} {avg_all:>8.2f} {dist_all[5]:>5} {dist_all[4]:>5} {dist_all[3]:>5} {dist_all[2]:>5} {dist_all[1]:>5}")

if __name__ == "__main__":
    main()
