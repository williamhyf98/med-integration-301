"""
Run comparison tests between Qwen3.5-9B (base) and Qwen3.5-9B-stage2-20000
through the demo backend API, then display results in demo sessions.
"""
import base64
import json
import os
import time
import uuid
import requests

for k in ["http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"]:
    os.environ.pop(k, None)

BACKEND = "http://127.0.0.1:8000"
IMG_ROOT = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/MedBench_VLM/images"

CASES = [
    {
        "name": "肝脏CT-转移瘤诊断",
        "images": ["MedClass/classification/liver/image/liver_10_slice333.png"],
        "question": (
            "患者男，69岁，因'上腹部疼痛、消瘦乏力半年余'就诊。体温36.8℃。\n"
            "请根据患者的腹部CT图片和症状表现，选出最符合患者的是下列哪个临床诊断？\n"
            "候选诊断：肝癌、肝脏转移瘤、肝血管瘤"
        ),
        "expected": "肝脏转移瘤",
    },
    {
        "name": "肝脏CT-肝癌诊断",
        "images": ["MedClass/classification/liver/image/liver_59_slice141.png"],
        "question": (
            "患者，男，64岁，因'腹部持续性钝疼，食欲减退、乏力1月余'就诊。体温36.4℃。\n"
            "请根据患者的腹部CT图片和症状表现，选出最符合患者的是下列哪个临床诊断？\n"
            "候选诊断：肝癌、肝转移瘤、胰腺癌"
        ),
        "expected": "肝癌",
    },
    {
        "name": "肩关节骨折-影像报告",
        "images": ["MedGen/DX/IMG-0035-00001.jpg", "MedGen/DX/IMG-0036-00001.jpg"],
        "question": (
            "一张右侧肩关节正位DX和一张右侧肱骨穿胸位DX。\n"
            "请根据患者的DX图像生成影像报告，包含影像表现和诊断意见两个部分。\n"
            "结构化数据：患者年龄：72岁；性别：女。"
        ),
        "expected": "右侧肱骨近端骨折",
    },
    {
        "name": "肠镜ES-正常结肠",
        "images": ["MedGen/ES/13361708311.jpg"],
        "question": (
            "一张肠ES。请根据患者的ES图像生成影像报告，包含影像表现和诊断意见两个部分。\n"
            "结构化数据：患者年龄：45岁；性别：男。"
        ),
        "expected": "结肠黏膜正常/未见明显异常",
    },
    {
        "name": "乳腺X线-钙化评估",
        "images": ["MedTherapy/图99.png"],
        "question": (
            "患者：女，64岁。常规乳腺X线筛查回访。\n"
            "无症状体检，乳腺X线摄片发现条状钙化影，要求评估。\n"
            "终末期肾病行肾移植术10年，长期口服免疫抑制剂。\n"
            "请根据影像判断钙化性质并给出治疗建议。"
        ),
        "expected": "良性钙化/建议随访",
    },
]

MODELS = ["Qwen3.5-9B", "Qwen3.5-9B-stage2-20000"]


def encode_image(path: str) -> str:
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = path.rsplit(".", 1)[-1].lower()
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}.get(ext, "image/png")
    return f"data:{mime};base64,{b64}"


def load_model(model_name: str):
    r = requests.post(f"{BACKEND}/models/load", data={"model": model_name}, timeout=30)
    r.raise_for_status()
    print(f"  Loaded model: {model_name}")


def run_chat(session_id: str, question: str, image_paths: list, model: str, enable_think: bool = False):
    files = []
    for img_rel in image_paths:
        full_path = os.path.join(IMG_ROOT, img_rel)
        mime = "image/jpeg" if full_path.lower().endswith((".jpg", ".jpeg")) else "image/png"
        files.append(("image", (os.path.basename(full_path), open(full_path, "rb"), mime)))

    data = {
        "session_id": session_id,
        "prompt": question,
        "model": model,
        "use_system_prompt": "true",
        "enable_think": "true" if enable_think else "false",
        "stream": "true",
        "temperature": "0.7",
        "top_p": "0.8",
        "top_k": "20",
        "presence_penalty": "1.5",
        "max_tokens": "4096",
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


def main():
    results = []

    for case_idx, case in enumerate(CASES):
        print(f"\n{'='*60}")
        print(f"Case {case_idx+1}: {case['name']}")
        print(f"  Question: {case['question'][:80]}...")
        print(f"  Expected: {case['expected']}")
        print(f"  Images: {case['images']}")

        case_results = {"case": case["name"], "question": case["question"], "expected": case["expected"]}

        for model in MODELS:
            print(f"\n  --- Testing with {model} ---")
            load_model(model)
            time.sleep(1)

            sid = f"compare-{case_idx}-{model.replace('.', '_').replace('-', '_')}-{int(time.time())}"
            try:
                response = run_chat(sid, case["question"], case["images"], model)
                print(f"  Response ({len(response)} chars): {response[:150]}...")
                case_results[model] = response
            except Exception as e:
                print(f"  ERROR: {e}")
                case_results[model] = f"ERROR: {e}"

        results.append(case_results)

    out_path = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/comparison_results.json"
    with open(out_path, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n\nResults saved to {out_path}")

    print("\n" + "=" * 60)
    print("COMPARISON SUMMARY")
    print("=" * 60)
    for r in results:
        print(f"\n--- {r['case']} ---")
        print(f"  Expected: {r['expected']}")
        for model in MODELS:
            resp = r.get(model, "N/A")
            print(f"  {model}: {resp[:120]}...")


if __name__ == "__main__":
    main()
