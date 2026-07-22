"""Rerun 397B judge for MedOCR/MedQC patch (both G9V and Qwen)."""
import base64, json, os, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

JUDGE_BASE = "http://10.31.112.47:8000/v1"
JUDGE_MODEL = "./Qwen3.5-397B-A17B-GPTQ-Int4"
client = OpenAI(api_key="EMPTY", base_url=JUDGE_BASE, timeout=300)
CONCURRENCY = 4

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


def judge_one(entry, model_name):
    prompt_text = JUDGE_PROMPT.format(question=entry["question"], answer=entry[model_name])
    content_parts = []
    for ip in entry.get("images", []):
        if os.path.isfile(ip):
            try:
                content_parts.append({"type": "image_url", "image_url": {"url": img_to_data_url(ip)}})
            except Exception:
                pass
    content_parts.append({"type": "text", "text": prompt_text})
    try:
        resp = client.chat.completions.create(
            model=JUDGE_MODEL,
            messages=[{"role": "user", "content": content_parts}],
            max_tokens=2048, temperature=0.1,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        text = resp.choices[0].message.content or ""
    except Exception as e:
        text = f"[ERROR] {e}"

    score = None
    reason = ""
    m = re.search(r'"score"\s*:\s*(\d)', text)
    if m:
        score = int(m.group(1))
    m2 = re.search(r'"reason"\s*:\s*"([^"]*)"', text)
    if m2:
        reason = m2.group(1)
    return score, reason, text


def main():
    with open("medbench_rerun_patch.json") as f:
        patch = json.load(f)

    models_to_judge = ["G9-V-Med-0320", "Qwen3.5-9B"]
    jobs = [(i, mn) for i in range(len(patch)) for mn in models_to_judge]
    total = len(jobs)
    print(f"Total judge jobs: {total}", flush=True)

    results = {}
    done = 0
    t0 = time.time()

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futs = {pool.submit(judge_one, patch[i], mn): (i, mn) for i, mn in jobs}
        for fut in as_completed(futs):
            i, mn = futs[fut]
            score, reason, raw = fut.result()
            results[(i, mn)] = {"score": score, "reason": reason, "raw": raw}
            done += 1
            if done % 10 == 0 or done == total:
                elapsed = time.time() - t0
                rate = done / elapsed if elapsed > 0 else 0
                eta = (total - done) / rate if rate > 0 else 0
                print(f"  {done}/{total}  ({elapsed:.0f}s, ETA {eta:.0f}s)", flush=True)

    print(f"\nDone in {time.time()-t0:.1f}s", flush=True)

    for i, entry in enumerate(patch):
        for mn, pfx in [("G9-V-Med-0320", "g9v"), ("Qwen3.5-9B", "qwen")]:
            r = results.get((i, mn), {})
            entry[f"{pfx}_judge_score"] = r.get("score")
            entry[f"{pfx}_judge_reason"] = r.get("reason", "")
            entry[f"{pfx}_judge_raw"] = r.get("raw", "")

    with open("medbench_rerun_patch_judged.json", "w") as f:
        json.dump(patch, f, ensure_ascii=False, indent=2)
    print("Saved medbench_rerun_patch_judged.json")

    for task in ["MedOCR", "MedQC"]:
        tc = [e for e in patch if e["task"] == task]
        for pfx, mn in [("g9v", "G9-V-Med-0320"), ("qwen", "Qwen3.5-9B")]:
            scores = [e[f"{pfx}_judge_score"] for e in tc if e[f"{pfx}_judge_score"] is not None]
            avg = sum(scores) / len(scores) if scores else 0
            print(f"  {task}/{mn}: avg={avg:.2f}, scored={len(scores)}/30")


if __name__ == "__main__":
    main()
