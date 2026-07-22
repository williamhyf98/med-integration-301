"""M3D-LaMed-Phi-3-4B 加载 + 推理自测脚本。

目的：验证权重能正确加载、图文前向打通、能生成文本（caption/VQA）。
这是接入对话前的"冒烟测试"，跑通即说明 adapter 可行。

用法（务必用装好依赖的 venv，见 docs/M3D接入-接力文档.md Step A）：
    # 随机体数据兜底验证前向通路（不依赖上传）
    /local_data/medical/envs/m3d/bin/python m3d_selftest.py

    # 用真实上传的 volume（vid 来自 /volume/list 或 volume3d_store/ 目录名）
    /local_data/medical/envs/m3d/bin/python m3d_selftest.py <vid> "你的问题(可选)"

环境变量：
    M3D_MODEL_DIR   权重目录，默认 /local_data/medical/models/M3D-LaMed-Phi-3-4B
    CUDA_VISIBLE_DEVICES  指定空闲卡（当前 0-3 空闲，4-7 被训练占用）

关键规格（来自 config.json / added_tokens.json，勿改）：
    - 图像输入 shape: (1, 32, 256, 256) float32 0-1；generate 时再 unsqueeze 成 (1,1,32,256,256)
    - <im_patch> token id = 32011；PROJ_OUT_NUM = 256（image_size/patch 再经 spatial pool /8）
    - generate 签名: model.generate(images=image_pt, inputs=input_id, ...)
"""
import os
import sys

import numpy as np
import torch

MODEL_DIR = os.environ.get("M3D_MODEL_DIR", "/local_data/medical/models/M3D-LaMed-Phi-3-4B")
G9_DIR = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend"
# image_size[32,256,256] / patch[4,16,16] = [8,16,16] = 2048 patch，spp pooling /8 = 256
PROJ_OUT_NUM = 256
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def load_image(vid):
    """返回 (1,32,256,256) float32 0-1 的 numpy。传 vid 则走真实上传，否则随机兜底。"""
    if vid:
        sys.path.insert(0, G9_DIR)
        import volume3d  # noqa: E402
        p = volume3d.build_m3d_input(vid)
        if p is None:
            raise SystemExit(f"build_m3d_input 失败：vid={vid} 不存在或无原始文件")
        print(f"[input] 用真实 volume {vid} -> {p}")
        return np.load(str(p))
    print("[input] 用随机体数据兜底（仅验证前向通路，不代表真实语义）")
    return np.random.rand(1, 32, 256, 256).astype(np.float32)


def main():
    vid = sys.argv[1] if len(sys.argv) > 1 else None
    question = sys.argv[2] if len(sys.argv) > 2 else \
        "Can you provide a caption consists of findings for this medical image?"

    print(f"[env] torch={torch.__version__} cuda={torch.version.cuda} device={DEVICE}")
    import transformers
    print(f"[env] transformers={transformers.__version__}")

    from transformers import AutoTokenizer, AutoModelForCausalLM

    print(f"[load] tokenizer from {MODEL_DIR}")
    tok = AutoTokenizer.from_pretrained(
        MODEL_DIR, model_max_length=512, padding_side="right",
        use_fast=False, trust_remote_code=True,
    )
    print("[load] model (float32, trust_remote_code) ...")
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_DIR, torch_dtype=torch.float32, trust_remote_code=True,
    ).to(DEVICE).eval()
    print("[load] OK")

    arr = load_image(vid)
    assert arr.shape == (1, 32, 256, 256), f"bad input shape {arr.shape}"
    image_pt = torch.from_numpy(arr).unsqueeze(0).to(dtype=torch.float32, device=DEVICE)  # (1,1,32,256,256)

    input_txt = "<im_patch>" * PROJ_OUT_NUM + question
    input_id = tok(input_txt, return_tensors="pt")["input_ids"].to(DEVICE)
    print(f"[infer] question: {question}")

    with torch.no_grad():
        gen = model.generate(image_pt, input_id, max_new_tokens=256, do_sample=False)
    text = tok.batch_decode(gen, skip_special_tokens=True)[0]
    print("\n========== M3D 输出 ==========")
    print(text)
    print("==============================")
    print("\nSELFTEST_OK")


if __name__ == "__main__":
    main()
