"""
Create demo sessions showing side-by-side comparison between
Qwen3.5-9B (base) and Qwen3.5-9B-stage2-20000.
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

DEMO_CASES = [
    {
        "title_prefix": "肩关节骨折报告",
        "images": ["MedGen/DX/IMG-0035-00001.jpg", "MedGen/DX/IMG-0036-00001.jpg"],
        "question": (
            "一张右侧肩关节正位DX和一张右侧肱骨穿胸位DX。\n"
            "请根据患者的DX图像生成影像报告，包含影像表现和诊断意见两个部分。\n"
            "结构化数据：患者年龄：72岁；性别：女。"
        ),
    },
    {
        "title_prefix": "肝脏CT诊断(转移瘤)",
        "images": ["MedClass/classification/liver/image/liver_10_slice333.png"],
        "question": (
            "患者男，69岁，因'上腹部疼痛、消瘦乏力半年余'就诊。体温36.8℃。\n"
            "请根据患者的腹部CT图片和症状表现，选出最符合的临床诊断。\n"
            "候选诊断：肝癌、肝脏转移瘤、肝血管瘤"
        ),
    },
    {
        "title_prefix": "乳腺X线钙化评估",
        "images": ["MedTherapy/图99.png"],
        "question": (
            "患者：女，64岁。常规乳腺X线筛查回访。无不适。\n"
            "乳腺X线摄片发现条状钙化影，要求评估。\n"
            "终末期肾病行肾移植术10年，长期口服免疫抑制剂。\n"
            "请根据影像判断钙化性质并给出治疗建议。"
        ),
    },
]

MODELS = ["Qwen3.5-9B", "Qwen3.5-9B-stage2-20000"]


def load_model(model_name):
    r = requests.post(f"{BACKEND}/models/load", data={"model": model_name}, timeout=30)
    r.raise_for_status()
    print(f"  Loaded: {model_name}")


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
        "use_system_prompt": "true",
        "enable_think": "false",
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
    print("Creating demo comparison sessions...\n")

    for case in DEMO_CASES:
        for model in MODELS:
            model_short = "Base" if model == "Qwen3.5-9B" else "Stage2"
            session_id = f"demo-{case['title_prefix']}-{model_short}-{int(time.time())}"
            title = f"[{model_short}] {case['title_prefix']}"

            print(f"\n--- {title} ---")
            load_model(model)
            time.sleep(0.5)

            try:
                response = run_chat(session_id, case["question"], case["images"], model)
                print(f"  OK ({len(response)} chars): {response[:100]}...")

                requests.put(
                    f"{BACKEND}/session/{session_id}/rename",
                    data={"new_title": title},
                    timeout=10
                )
                print(f"  Session created: {title}")
            except Exception as e:
                print(f"  ERROR: {e}")

    print("\n\nDone! All demo sessions created.")
    print("Open the frontend and you should see the comparison sessions in the sidebar.")


if __name__ == "__main__":
    main()
