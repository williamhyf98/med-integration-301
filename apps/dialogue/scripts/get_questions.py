import json, os
os.environ.pop('http_proxy', None)
os.environ.pop('https_proxy', None)
os.environ.pop('all_proxy', None)

base_dir = '/local_data/huojianfan/med-integration-301/apps/dialogue/backend/prompt_adjust/eval_results/round0_format_qwen35_9b_base_20260327_162059'
with open(f'{base_dir}/raw_results.json') as f:
    base_raw = json.load(f)
with open(f'{base_dir}/details.json') as f:
    base_det = json.load(f)

targets = {(159, 'MedClass'), (196, 'MedClass'), (15, 'MedGen'), (99, 'MedTherapy'), (67, 'MedClass')}
for idx, d in enumerate(base_det):
    key = (d['id'], d['task'])
    if key in targets:
        raw = base_raw[idx]
        print(f"=== {d['task']}/{d['id']} ===")
        print(f"FULL_QUESTION:")
        print(raw['question'])
        print(f"---IMAGES: {raw.get('_img_paths', [])}")
        print()
