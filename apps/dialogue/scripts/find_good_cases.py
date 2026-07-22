"""
Find cases where ckpt4890 (SFT rewritten) is correct but base is wrong.
Compare across all datasets, pick diverse examples.
"""
import json
import os

EVAL_ROOT = "/fast_share/yanchangdong/projects/medical/MedEvalKit/eval_results"

DATASETS = [
    {
        "name": "SuperGPQA",
        "base_dir": f"{EVAL_ROOT}/qwen35_9b_base_nothink/SuperGPQA",
        "sft_dir": f"{EVAL_ROOT}/ckpt4890_alldata/SuperGPQA",
    },
    {
        "name": "PMC_VQA",
        "base_dir": f"{EVAL_ROOT}/qwen35_9b_base_nothink/PMC_VQA",
        "sft_dir": f"{EVAL_ROOT}/ckpt4890_alldata/PMC_VQA",
    },
    {
        "name": "MMMU-Medical-val",
        "base_dir": f"{EVAL_ROOT}/base_mmmu_medxpert/MMMU-Medical-val",
        "sft_dir": f"{EVAL_ROOT}/ckpt4890_mmmu_medxpert/MMMU-Medical-val",
    },
    {
        "name": "MedXpertQA-Text",
        "base_dir": f"{EVAL_ROOT}/base_mmmu_medxpert/MedXpertQA-Text",
        "sft_dir": f"{EVAL_ROOT}/ckpt4890_mmmu_medxpert/MedXpertQA-Text",
    },
    {
        "name": "MedXpertQA-MM",
        "base_dir": f"{EVAL_ROOT}/base_mmmu_medxpert/MedXpertQA-MM",
        "sft_dir": f"{EVAL_ROOT}/ckpt4890_mmmu_medxpert/MedXpertQA-MM",
    },
]


def load_results(dir_path):
    rp = os.path.join(dir_path, "results.json")
    if not os.path.exists(rp):
        return None
    with open(rp) as f:
        return json.load(f)


def load_responses(dir_path):
    rp = os.path.join(dir_path, "response.json")
    if not os.path.exists(rp):
        return None
    with open(rp) as f:
        return json.load(f)


for ds in DATASETS:
    name = ds["name"]
    base_res = load_results(ds["base_dir"])
    sft_res = load_results(ds["sft_dir"])
    base_resp = load_responses(ds["base_dir"])
    sft_resp = load_responses(ds["sft_dir"])

    if base_res is None or sft_res is None:
        print(f"\n=== {name}: SKIP (missing results) ===")
        continue

    print(f"\n{'='*60}")
    print(f"Dataset: {name}")
    print(f"  Base type: {type(base_res)}, SFT type: {type(sft_res)}")

    if isinstance(base_res, dict) and isinstance(sft_res, dict):
        common_keys = set(base_res.keys()) & set(sft_res.keys())
        print(f"  Common keys: {len(common_keys)}")

        sft_better = []
        for k in common_keys:
            b_val = base_res[k]
            s_val = sft_res[k]
            if b_val != s_val:
                b_resp_text = base_resp.get(k, "") if base_resp else ""
                s_resp_text = sft_resp.get(k, "") if sft_resp else ""
                sft_better.append({
                    "key": k,
                    "base_answer": str(b_val)[:50],
                    "sft_answer": str(s_val)[:50],
                    "base_response": str(b_resp_text)[:300],
                    "sft_response": str(s_resp_text)[:300],
                })

        print(f"  Differing answers: {len(sft_better)}")
        for item in sft_better[:5]:
            print(f"\n  Key: {item['key']}")
            print(f"    Base answer: {item['base_answer']}")
            print(f"    SFT answer:  {item['sft_answer']}")
            if item['base_response']:
                print(f"    Base resp: {item['base_response'][:150]}...")
            if item['sft_response']:
                print(f"    SFT resp:  {item['sft_response'][:150]}...")

    elif isinstance(base_res, list) and isinstance(sft_res, list):
        print(f"  Base count: {len(base_res)}, SFT count: {len(sft_res)}")
        if base_res and isinstance(base_res[0], dict):
            print(f"  Item keys: {list(base_res[0].keys())}")
            diffs = 0
            for i in range(min(len(base_res), len(sft_res))):
                b = base_res[i]
                s = sft_res[i]
                if b.get('correct') != s.get('correct') or b.get('answer') != s.get('answer'):
                    diffs += 1
                    if diffs <= 3:
                        print(f"\n  Item {i}: base_correct={b.get('correct')}, sft_correct={s.get('correct')}")
                        print(f"    Question: {str(b.get('question',''))[:100]}")
            print(f"  Total differing: {diffs}")
