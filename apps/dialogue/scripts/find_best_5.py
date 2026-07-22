"""
Find the 5 best cases where ckpt4890 is correct but base is wrong,
covering diverse medical domains.
Output full details for demo display.
"""
import json
import os

EVAL_ROOT = "/fast_share/yanchangdong/projects/medical/MedEvalKit/eval_results"

def load_json(path):
    with open(path) as f:
        return json.load(f)

# Collect all "SFT correct, base wrong" cases with rich metadata
all_wins = []

# 1. SuperGPQA (text-only MCQ, diverse medical disciplines)
base = load_json(f"{EVAL_ROOT}/qwen35_9b_base_nothink/SuperGPQA/results.json")
sft = load_json(f"{EVAL_ROOT}/ckpt4890_alldata/SuperGPQA/results.json")
for i in range(len(base)):
    if not base[i]['correct'] and sft[i]['correct']:
        all_wins.append({
            "dataset": "SuperGPQA",
            "domain": base[i].get('field', '') or base[i].get('discipline', ''),
            "subdomain": base[i].get('subfield', ''),
            "question": base[i]['question'],
            "options": base[i].get('options') or base[i].get('choices', []),
            "correct_answer": base[i]['answer'],
            "base_response": base[i].get('response', ''),
            "sft_response": sft[i].get('response', ''),
            "has_image": False,
            "difficulty": base[i].get('difficulty', ''),
        })

# 2. MedXpertQA-Text (expert-level clinical reasoning)
base = load_json(f"{EVAL_ROOT}/base_mmmu_medxpert/MedXpertQA-Text/results.json")
sft = load_json(f"{EVAL_ROOT}/ckpt4890_mmmu_medxpert/MedXpertQA-Text/results.json")
for i in range(len(base)):
    if not base[i]['correct'] and sft[i]['correct']:
        all_wins.append({
            "dataset": "MedXpertQA-Text",
            "domain": base[i].get('body_system', ''),
            "subdomain": base[i].get('medical_task', ''),
            "question": base[i]['question'],
            "options": base[i].get('choices', []),
            "correct_answer": base[i]['answer'],
            "base_response": base[i].get('response', ''),
            "sft_response": sft[i].get('response', ''),
            "has_image": False,
            "difficulty": "expert",
        })

# 3. MedXpertQA-MM (expert-level with images)
base = load_json(f"{EVAL_ROOT}/base_mmmu_medxpert/MedXpertQA-MM/results.json")
sft = load_json(f"{EVAL_ROOT}/ckpt4890_mmmu_medxpert/MedXpertQA-MM/results.json")
for i in range(len(base)):
    if not base[i]['correct'] and sft[i]['correct']:
        all_wins.append({
            "dataset": "MedXpertQA-MM",
            "domain": base[i].get('body_system', ''),
            "subdomain": base[i].get('medical_task', ''),
            "question": base[i]['question'],
            "options": base[i].get('choices', []),
            "correct_answer": base[i]['answer'],
            "base_response": base[i].get('response', ''),
            "sft_response": sft[i].get('response', ''),
            "has_image": True,
            "difficulty": "expert",
        })

# 4. PMC_VQA (VQA with medical images)
base = load_json(f"{EVAL_ROOT}/qwen35_9b_base_nothink/PMC_VQA/results.json")
sft = load_json(f"{EVAL_ROOT}/ckpt4890_alldata/PMC_VQA/results.json")
for i in range(len(base)):
    if not base[i]['correct'] and sft[i]['correct']:
        all_wins.append({
            "dataset": "PMC_VQA",
            "domain": "VQA",
            "subdomain": "",
            "question": base[i].get('prompt', ''),
            "options": base[i].get('choices', []),
            "correct_answer": base[i]['answer'],
            "base_response": base[i].get('response', ''),
            "sft_response": sft[i].get('response', ''),
            "has_image": True,
            "difficulty": "",
        })

print(f"Total SFT wins: {len(all_wins)}")

# Group by dataset
from collections import Counter
ds_counts = Counter(w['dataset'] for w in all_wins)
print("By dataset:", dict(ds_counts))

# Group by domain
domain_counts = Counter(w['domain'] for w in all_wins)
print("Top domains:", domain_counts.most_common(20))

# Select 5 diverse cases
# Strategy: pick from different datasets AND different domains
selected = []
used_datasets = set()
used_domains = set()

# Priority: try to pick one from each dataset
priority_datasets = ["SuperGPQA", "MedXpertQA-Text", "MedXpertQA-MM", "PMC_VQA"]

for target_ds in priority_datasets:
    candidates = [w for w in all_wins 
                  if w['dataset'] == target_ds 
                  and w['domain'] not in used_domains
                  and len(w['question']) > 50
                  and len(w['sft_response']) > 20]
    
    # Prefer cases with longer, more interesting responses
    candidates.sort(key=lambda x: len(x['sft_response']), reverse=True)
    
    if candidates:
        pick = candidates[min(5, len(candidates)-1)]  # Not the longest, but reasonably detailed
        selected.append(pick)
        used_datasets.add(target_ds)
        used_domains.add(pick['domain'])
        print(f"\nSelected from {target_ds}:")
        print(f"  Domain: {pick['domain']} / {pick['subdomain']}")
        print(f"  Q: {pick['question'][:120]}...")
        print(f"  Correct: {pick['correct_answer'][:60]}")
        print(f"  Base resp: {pick['base_response'][:120]}...")
        print(f"  SFT resp:  {pick['sft_response'][:120]}...")

# Fill remaining with diverse picks
remaining = [w for w in all_wins 
             if w['domain'] not in used_domains 
             and len(w['question']) > 50
             and len(w['sft_response']) > 20]
remaining.sort(key=lambda x: len(x['sft_response']), reverse=True)

while len(selected) < 5 and remaining:
    pick = remaining.pop(min(5, len(remaining)-1))
    if pick['domain'] not in used_domains:
        selected.append(pick)
        used_domains.add(pick['domain'])
        print(f"\nFill from {pick['dataset']}:")
        print(f"  Domain: {pick['domain']} / {pick['subdomain']}")
        print(f"  Q: {pick['question'][:120]}...")

# Save selected cases
out_path = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/selected_5_cases.json"
with open(out_path, "w") as f:
    json.dump(selected, f, ensure_ascii=False, indent=2)
print(f"\n\nSaved {len(selected)} cases to {out_path}")

# Print summary
print(f"\n{'='*60}")
print("SELECTED 5 CASES SUMMARY")
print('='*60)
for i, c in enumerate(selected):
    print(f"\n{i+1}. [{c['dataset']}] {c['domain']} / {c['subdomain']}")
    print(f"   Q: {c['question'][:150]}...")
    print(f"   Correct answer: {c['correct_answer'][:80]}")
    print(f"   Base response:  {c['base_response'][:100]}...")
    print(f"   SFT response:   {c['sft_response'][:100]}...")
