"""
Judge Lingshu-32B answers using 397B multimodal model.
Update medbench_judge_results.json with lingshu_judge_* fields.
"""
import base64, json, os, re, sys, time, glob
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

JUDGE_BASE_URL = "http://10.31.112.47:8000/v1"
JUDGE_MODEL_ID = "./Qwen3.5-397B-A17B-GPTQ-Int4"
CONCURRENCY = 32

ALL_RESULTS = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_all_results.json"
JUDGE_RESULTS = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_judge_results.json"

client = OpenAI(api_key="EMPTY", base_url=JUDGE_BASE_URL, timeout=300)

JUDGE_PROMPT = """\
你是一名资深放射科主任医师，负责评估 AI 医学影像助手给出的回答质量。

## 原始题目
{question}

## 待评回答
{answer}

## 评分标准（1-5 分）
- **5 分**：诊断/回答完全正确，影像描述准确，逻辑严密
- **4 分**：核心结论正确，但有次要细节瑕疵
- **3 分**：方向基本正确，但存在明显错误或遗漏
- **2 分**：核心判断错误，或影像描述存在严重事实性错误
- **1 分**：完全错误或答非所问

请结合影像仔细判断回答的正确性。输出严格 JSON 格式：
```json
{{"score": <1-5>, "reason": "<简要评价>"}}
```"""


def img_to_data_url(path):
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = {"jpg":"jpeg","jpeg":"jpeg","png":"png","gif":"gif","bmp":"bmp"}.get(ext,"png")
    return f"data:image/{mime};base64,{b64}"


def parse_judge(raw_text):
    m = re.search(r'\{[^{}]*"score"\s*:\s*(\d+)[^{}]*"reason"\s*:\s*"([^"]*)"[^{}]*\}', raw_text, re.DOTALL)
    if m:
        return int(m.group(1)), m.group(2)
    m2 = re.search(r'"score"\s*:\s*(\d+)', raw_text)
    if m2:
        return int(m2.group(1)), raw_text.strip()
    return 0, raw_text.strip()


def judge_one(idx, case):
    answer = case.get("Lingshu-32B", "")
    if not answer or answer.startswith("[ERROR]"):
        return idx, 0, "模型未生成有效回答", ""

    prompt_text = JUDGE_PROMPT.format(question=case["question"], answer=answer)

    content_parts = []
    for ip in case.get("images", []):
        if os.path.isfile(ip):
            try:
                content_parts.append({"type": "image_url", "image_url": {"url": img_to_data_url(ip)}})
            except Exception:
                pass
    content_parts.append({"type": "text", "text": prompt_text})

    try:
        resp = client.chat.completions.create(
            model=JUDGE_MODEL_ID,
            messages=[{"role": "user", "content": content_parts}],
            max_tokens=512,
            temperature=0.2,
            top_p=0.8,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        raw = resp.choices[0].message.content or ""
    except Exception as e:
        return idx, 0, f"[JUDGE ERROR] {e}", ""

    score, reason = parse_judge(raw)
    return idx, score, reason, raw


def P(msg):
    print(msg, flush=True)


def main():
    with open(ALL_RESULTS, "r", encoding="utf-8") as f:
        all_data = json.load(f)

    if os.path.exists(JUDGE_RESULTS):
        with open(JUDGE_RESULTS, "r", encoding="utf-8") as f:
            judge_data = json.load(f)
    else:
        judge_data = [{**c} for c in all_data]

    judge_map = {c["index"]: c for c in judge_data}
    for c in all_data:
        if c["index"] not in judge_map:
            judge_map[c["index"]] = {**c}
        else:
            judge_map[c["index"]]["Lingshu-32B"] = c.get("Lingshu-32B", "")

    cases_to_judge = []
    for c in all_data:
        entry = judge_map[c["index"]]
        if entry.get("lingshu_judge_score") and entry["lingshu_judge_score"] > 0 and not entry.get("lingshu_judge_reason", "").startswith("[JUDGE ERROR]"):
            continue
        cases_to_judge.append(c)

    P(f"Total cases: {len(all_data)}, to judge: {len(cases_to_judge)}")
    P(f"Judge model: {JUDGE_MODEL_ID} @ {JUDGE_BASE_URL}")
    P(f"Concurrency: {CONCURRENCY}")

    if not cases_to_judge:
        P("All cases already judged, nothing to do.")
        return

    done_count = 0
    total = len(cases_to_judge)
    t0 = time.time()

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futures = {pool.submit(judge_one, c["index"], c): c["index"] for c in cases_to_judge}

        for fut in as_completed(futures):
            idx, score, reason, raw = fut.result()
            entry = judge_map[idx]
            entry["lingshu_judge_score"] = score
            entry["lingshu_judge_reason"] = reason
            entry["lingshu_judge_raw"] = raw
            done_count += 1
            if done_count % 20 == 0 or done_count == total:
                elapsed = time.time() - t0
                rate = done_count / elapsed if elapsed > 0 else 0
                eta = (total - done_count) / rate if rate > 0 else 0
                P(f"  Progress: {done_count}/{total}  ({elapsed:.0f}s elapsed, ETA {eta:.0f}s)")

    out = [judge_map[i] for i in sorted(judge_map.keys())]

    with open(JUDGE_RESULTS, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    elapsed = time.time() - t0
    P(f"\nAll done in {elapsed:.1f}s")
    P(f"Saved to {JUDGE_RESULTS}")

    scores = [judge_map[c["index"]]["lingshu_judge_score"] for c in all_data if judge_map[c["index"]].get("lingshu_judge_score", 0) > 0]
    if scores:
        avg = sum(scores) / len(scores)
        dist = {s: scores.count(s) for s in sorted(set(scores))}
        P(f"\nLingshu-32B Judge Summary: avg={avg:.2f}, n={len(scores)}")
        P(f"  Distribution: {dist}")

        for task in sorted(set(c["task"] for c in all_data)):
            task_scores = [judge_map[c["index"]]["lingshu_judge_score"]
                           for c in all_data
                           if c["task"] == task and judge_map[c["index"]].get("lingshu_judge_score", 0) > 0]
            if task_scores:
                P(f"  {task}: avg={sum(task_scores)/len(task_scores):.2f} (n={len(task_scores)})")


if __name__ == "__main__":
    main()
