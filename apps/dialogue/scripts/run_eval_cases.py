#!/usr/bin/env python3
"""
批量评测脚本：将 10 类 30 个医学案例分别用两个模型跑一遍，
结果自动保存到 chat_history.db 并显示在前端历史栏中。

用法:
    python run_eval_cases.py [--api-base http://localhost:8000] [--dry-run]
"""

import argparse
import json
import os
import sys
import time
import uuid

import requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_DIR = os.path.join(SCRIPT_DIR, "..", "docs", "assets", "case_images")

MODELS = ["Qwen3.5-9B", "G9-V-Med-0417-49000"]

EN_REASONING_SUFFIX = '\nAnswer with the option\'s letter from the given choices and put the letter in one "\\boxed{}".'
ZH_REASONING_SUFFIX = '\n请直接使用给定选项中的选项字母来回答该问题,并将答案包裹在"\\boxed{}"里'

# ---------------------------------------------------------------------------
# 10 cases: 1 per category (selected for stability and representativeness)
# lang: "en" or "zh" — controls which prompt template + suffix to use
# ---------------------------------------------------------------------------
CASES = [
    # 1. 基础医学知识 (MMLU-medical) — 外胚间充质：两轮都稳定答对
    {
        "category": "基础医学知识",
        "example": "例1",
        "title": "外胚间充质来源辨析",
        "lang": "en",
        "question": "Which of the following structures is derived from ectomesenchyme?",
        "options": "A.Motor neurons\nB.Skeletal muscles\nC.Melanocytes\nD.Sweat glands",
        "answer": "C",
        "image": None,
    },
    # 2. 医学综合考试问答 (MedMCQA) — 药物浓度：简短明确
    {
        "category": "医学综合考试问答",
        "example": "例3",
        "title": "药物浓度换算题",
        "lang": "en",
        "question": "Concentration of tropicamide:",
        "options": "A. 0.01\nB. 0.02\nC. 0.03\nD. 0.04",
        "answer": "A",
        "image": None,
    },
    # 3. 循证医学判断 (PubMedQA) — 统计显著性：两轮都稳定答对
    {
        "category": "循证医学判断",
        "example": "例3",
        "title": "统计显著性证据解读",
        "lang": "en",
        "question": "Is there a connection between sublingual varices and hypertension?\n\nContext: Sublingual varices have earlier been related to ageing, smoking and cardiovascular disease. An association between sublingual varices and hypertension was found (OR = 2.25, p<0.002). Mean systolic blood pressure was 123 and 132 mmHg in patients with grade 0 and grade 1 sublingual varices, respectively (p<0.0001). Sublingual varices indicate hypertension with a positive predictive value of 0.5 and a negative predictive value of 0.80.",
        "options": "A.yes\nB.no\nC.maybe",
        "answer": "A",
        "image": None,
    },
    # 4. 临床诊断推理 (MedQA_USMLE) — 导管术后胆固醇栓塞：两轮都答对
    {
        "category": "临床诊断推理",
        "example": "例3",
        "title": "导管术后胆固醇栓塞综合征",
        "lang": "en",
        "question": "Two weeks after undergoing an emergency cardiac catherization with stenting for unstable angina pectoris, a 61-year-old man has decreased urinary output and malaise. He has type 2 diabetes mellitus and osteoarthritis of the hips. Prior to admission, his medications were insulin and naproxen. He was also started on aspirin, clopidogrel, and metoprolol after the coronary intervention. His temperature is 38°C (100.4°F), pulse is 93/min, and blood pressure is 125/85 mm Hg. Examination shows mottled, reticulated purplish discoloration of the feet. Laboratory studies show: Hemoglobin count 14 g/dL, Leukocyte count 16,400/mm3, Segmented neutrophils 56%, Eosinophils 11%, Lymphocytes 31%, Monocytes 2%, Platelet count 260,000/mm3, ESR 68 mm/h, BUN 25 mg/dL, Creatinine 4.2 mg/dL. Renal biopsy shows intravascular spindle-shaped vacuoles. Which of the following is the most likely cause of this patient's symptoms?",
        "options": "A. Renal papillary necrosis\nB. Cholesterol embolization\nC. Eosinophilic granulomatosis with polyangiitis\nD. Polyarteritis nodosa",
        "answer": "B",
        "image": None,
    },
    # 5. 临床决策与处置 (Medbullets_op4) — 蛛网膜下腔出血：两轮都答对
    {
        "category": "临床决策与处置",
        "example": "例3",
        "title": "蛛网膜下腔出血后的并发症判断",
        "lang": "en",
        "question": "A 55-year-old woman is brought to the emergency department by her husband with a 1 hour history of an unremitting headache. The headache started suddenly while she was eating dinner and she says it feels like the \"worst headache of my life.\" An emergent CT scan of the head without contrast confirms the diagnosis, and a CT angiogram identifies the source of bleeding. The patient undergoes surgical management of her condition. On hospital day 3, she is found to be disoriented to person, place, and time. She also develops nausea and vomiting. Her temperature is 99.6°F (37.6°C), blood pressure is 100/60 mmHg, pulse is 112/min, and respirations are 16/min. Physical examination shows poor skin turgor. Capillary refill time is 4 seconds. Na+: 120 mEq/L, Cl-: 92 mEq/L, K+: 3.9 mEq/L, HCO3-: 26 mEq/L, BUN: 32 mg/dL, Creatinine: 1.0 mg/dL. Serum osmolality is 265 mEq/L and urine osmolality is 340 mEq/L. Urine sodium is 44 mEq/L. Which of the following is the most likely diagnosis?",
        "options": "A.Cerebral salt wasting\nB.Diuretic overuse\nC.Primary polydipsia\nD.Syndrome of inappropriate anti-diuretic hormone",
        "answer": "A",
        "image": None,
    },
    # 6. 高难医学推理 (SuperGPQA) — 细菌培养：两轮都稳定答对
    {
        "category": "高难医学推理",
        "example": "例1",
        "title": "细菌培养形态学识别",
        "lang": "en",
        "question": "Bacteria that may appear in liquid culture medium, starting to become turbid, showing flocculent precipitation after 24 hours, forming a bacterial film after 48 hours, and the bacterial film sinks in a stalactite-like manner when gently shaken could be:",
        "options": "A.Serratia marcescens\nB.Proteus vulgaris\nC.Yersinia pestis\nD.Enterobacter aerogenes\nE.Yersinia enterocolitica\nF.Yersinia pseudotuberculosis\nG.Yersinia ruckeri",
        "answer": "C",
        "image": None,
    },
    # 7. 医学专家级推理 (MedXpertQA-Text) — 高泌乳素：两轮都答对
    {
        "category": "医学专家级推理",
        "example": "例3",
        "title": "高泌乳素血症的诊断链",
        "lang": "en",
        "question": "A 34-year-old woman describes intermittent milky discharge from both breasts for the past 6 months. She also states that her menstrual cycle has become irregular during this time, with only two menses since the nipple discharge started. She is sexually active and reports reduced libido. She is hoping to conceive in the future and is concerned about her irregular menses. She does not take any medications and is otherwise healthy. She reports no changes in vision and has only occasional headaches. On physical examination, she has bilateral milky discharge with minimal areolar pressure and no discernible breast mass. Bilateral temporal visual-field defects are noted. Laboratory testing shows TSH 2.4 μU/mL, free thyroxine 1.4 ng/dL, and prolactin 389 ng/mL. A urine pregnancy test is negative. MRI of the sella demonstrates an 18-mm sellar mass with suprasellar extension and compression of the optic chiasm. Which one of the following next steps is most appropriate for this patient?",
        "options": "A. Begin octreotide therapy\nB. Begin levothyroxine replacement therapy\nC. Refer for neurosurgical evaluation\nD. Refer for stereotactic radiotherapy\nE. Start radiation therapy\nF. Start high-dose glucocorticoid therapy\nG. Schedule urgent transsphenoidal surgery\nH. Initiate clomiphene citrate for fertility\nI. Begin cabergoline 0.25 mg twice weekly\nJ. Begin bromocriptine 2.5 mg daily",
        "answer": "I",
        "image": None,
    },
    # 8. 中文临床考试 (CMExam) — 胎粪污染：两轮都答对
    {
        "category": "中文临床考试",
        "example": "例1",
        "title": "胎粪污染后的产科急诊处置",
        "lang": "zh",
        "question": "26岁，初产妇，妊娠39周，规律宫缩18小时，肛查宫口8cm，先露0，胎膜未破，腹部触诊为头先露，宫缩时宫体部不硬，持续30秒，间隔5分钟，胎心136次/分，B型超声检查示胎儿双顶径为9.0cm。若破膜后发现羊水为棕黄色，最合适的处理是",
        "options": "A.严密观察产程，等待自然分娩\nB.立即剖宫产\nC.小剂量滴注催产素\nD.持续吸氧，等待宫口开全\nE.产钳助娩",
        "answer": "B",
        "image": None,
    },
    # 9. 中文执业医师 (MedQA_MCMLE) — II型呼衰：两轮都答对
    {
        "category": "中文执业医师",
        "example": "例1",
        "title": "II型呼吸衰竭机制辨析",
        "lang": "zh",
        "question": "支气管哮喘患者发生Ⅱ型呼吸衰竭最主要的机制是（ ）。",
        "options": "A. 肺泡通气量下降\nB. 通气/血流比例失衡\nC. 氧耗量增加\nD. 肺内分流",
        "answer": "A",
        "image": None,
    },
    # 10. 视觉辅助诊断 (GMAI-MMBench) — 胸片实变（双方都对）：最稳定的视觉题
    {
        "category": "视觉辅助诊断",
        "example": "例3",
        "title": "双方都对的胸片实变判断",
        "lang": "en",
        "question": "Given the boxed region in the X-ray image, which abnormality is the image most indicative of?",
        "options": "A.pulmonary fibrosis\nB.bone fracture\nC.diffuse pulmonary nodule\nD.pulmonary consolidation",
        "answer": "D",
        "image": "gmai_case_9.png",
    },
]


def wait_for_model_ready(api_base: str, model: str, timeout: int = 600):
    """Verify model is available (dual-vLLM: both always running)."""
    print(f"\n{'='*60}")
    print(f"  Checking model: {model}")
    print(f"{'='*60}")

    try:
        resp = requests.post(f"{api_base}/models/load", data={"model": model}, timeout=30)
        resp.raise_for_status()
        result = resp.json()
        if result.get("status") == "ready":
            print(f"  Model {model} is ready.")
            return
    except Exception:
        pass

    start = time.time()
    while time.time() - start < timeout:
        time.sleep(5)
        try:
            status = requests.get(f"{api_base}/vllm/status", timeout=10).json()
            loading = status.get("loading", False)
            ready = status.get("vllm_ready", False)
            elapsed = int(time.time() - start)
            print(f"  [{elapsed}s] loading={loading}, ready={ready}")
            if not loading and ready:
                print(f"  Model {model} is ready!")
                return
        except Exception as e:
            print(f"  Status check error: {e}")

    print(f"  Proceeding anyway after {timeout}s (dual-vLLM mode)")


def build_prompt(case: dict) -> str:
    """Build prompt matching the original MedEvalKit evaluation template."""
    lang = case.get("lang", "en")
    question = case["question"]
    options = case["options"]
    if lang == "zh":
        prompt = f"\n问题： {question}\n选项： \n{options}"
        prompt += ZH_REASONING_SUFFIX
    else:
        prompt = f"\nQuestion: {question}\nOptions: \n{options}"
        prompt += EN_REASONING_SUFFIX
    return prompt


def send_case(api_base: str, model: str, case: dict, session_id: str, session_title: str):
    """Send a single case to the /chat API."""
    prompt = build_prompt(case)
    data = {
        "prompt": prompt,
        "session_id": session_id,
        "model": model,
        "max_tokens": 4096,
        "temperature": 0,
        "top_p": 0.001,
        "top_k": -1,
        "min_p": 0.0,
        "presence_penalty": 0.0,
        "frequency_penalty": 0.0,
        "repetition_penalty": 1.0,
        "stream": "false",
        "use_system_prompt": "false",
        "enable_think": "false",
        "seed": 42,
    }

    files = None
    if case["image"]:
        img_path = os.path.join(IMAGE_DIR, case["image"])
        if not os.path.exists(img_path):
            print(f"  WARNING: Image not found: {img_path}")
        else:
            files = [("image", (case["image"], open(img_path, "rb"), "image/png"))]

    resp = requests.post(f"{api_base}/chat", data=data, files=files, timeout=600)
    if files:
        for _, fobj in files:
            fobj[1].close()
    resp.raise_for_status()
    return resp.json()


def rename_session(api_base: str, session_id: str, title: str):
    """Rename a session to a descriptive title."""
    resp = requests.put(
        f"{api_base}/session/{session_id}/rename",
        data={"new_title": title},
        timeout=10,
    )
    resp.raise_for_status()


def run_eval(api_base: str, dry_run: bool = False):
    total = len(CASES) * len(MODELS)
    print(f"Total cases: {len(CASES)} x {len(MODELS)} models = {total} sessions")
    print(f"API base: {api_base}")

    if dry_run:
        print("\n[DRY RUN] Would create the following sessions:")
        for model in MODELS:
            for case in CASES:
                title = f"[{model}] {case['category']} - {case['example']}: {case['title']}"
                img_info = f" (with image: {case['image']})" if case["image"] else ""
                print(f"  {title}{img_info}")
        print(f"\nTotal: {total} sessions")
        return

    for model in MODELS:
        wait_for_model_ready(api_base, model)

        for i, case in enumerate(CASES):
            session_id = str(uuid.uuid4())
            title = f"[{model}] {case['category']} - {case['example']}: {case['title']}"
            idx = i + 1
            img_tag = " [IMG]" if case["image"] else ""
            print(f"\n  [{idx}/{len(CASES)}]{img_tag} {title}")

            try:
                result = send_case(api_base, model, case, session_id, title)
                rename_session(api_base, session_id, title)

                response_text = result.get("response", "")
                preview = response_text[:120].replace("\n", " ")
                print(f"    -> Response ({len(response_text)} chars): {preview}...")
                print(f"    -> Gold answer: {case['answer']}")
            except Exception as e:
                print(f"    -> ERROR: {e}")

            time.sleep(1)

        print(f"\n  Finished all cases for model: {model}")

    print(f"\n{'='*60}")
    print(f"  All done! {total} sessions created.")
    print(f"  Refresh the frontend to see results in the sidebar.")
    print(f"{'='*60}")


def main():
    parser = argparse.ArgumentParser(description="Batch evaluation: 30 cases x 2 models")
    parser.add_argument("--api-base", default="http://localhost:8000",
                        help="Backend API base URL (default: http://localhost:8000)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print planned sessions without executing")
    args = parser.parse_args()

    run_eval(args.api_base.rstrip("/"), dry_run=args.dry_run)


if __name__ == "__main__":
    main()
