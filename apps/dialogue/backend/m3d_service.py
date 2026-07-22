"""M3D-LaMed-Phi-3-4B 独立推理服务。

用 venv `/local_data/medical/envs/m3d` 启动，避免把 M3D 的
transformers/monai 依赖污染主后端 `Med_display` 环境。

启动示例：
    CUDA_VISIBLE_DEVICES=0 /local_data/medical/envs/m3d/bin/python m3d_service.py

接口：
    GET  /health
    POST /m3d/infer  {"vid": "...", "question": "..."}
"""
import os
import threading
from typing import Optional

import numpy as np
import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer

import volume3d


MODEL_DIR = os.environ.get("M3D_MODEL_DIR", "/local_data/medical/models/M3D-LaMed-Phi-3-4B")
HOST = os.environ.get("M3D_HOST", "127.0.0.1")
PORT = int(os.environ.get("M3D_PORT", "8200"))
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE_NAME = os.environ.get("M3D_DTYPE", "float32").lower()
DTYPE = torch.bfloat16 if DTYPE_NAME in {"bf16", "bfloat16"} else torch.float32

# image_size[32,256,256] / patch[4,16,16] = [8,16,16] = 2048 patch；
# M3D 的 SPP projector 再池化到 256 个图像 token。
PROJ_OUT_NUM = 256
DEFAULT_QUESTION = "Can you provide a caption consists of findings for this medical image?"


class InferRequest(BaseModel):
    vid: str
    question: str = DEFAULT_QUESTION
    max_new_tokens: int = 512
    do_sample: bool = False
    temperature: Optional[float] = None


class InferResponse(BaseModel):
    vid: str
    question: str
    response: str
    model: str
    device: str
    dtype: str


app = FastAPI(title="M3D-LaMed inference service")
_tokenizer = None
_model = None
_model_lock = threading.Lock()


def _load_model():
    global _tokenizer, _model
    if _model is not None and _tokenizer is not None:
        return _tokenizer, _model
    with _model_lock:
        if _model is not None and _tokenizer is not None:
            return _tokenizer, _model
        print(f"[m3d] loading tokenizer from {MODEL_DIR}", flush=True)
        tok = AutoTokenizer.from_pretrained(
            MODEL_DIR,
            model_max_length=512,
            padding_side="right",
            use_fast=False,
            trust_remote_code=True,
        )
        print(f"[m3d] loading model dtype={DTYPE} device={DEVICE}", flush=True)
        model = AutoModelForCausalLM.from_pretrained(
            MODEL_DIR,
            torch_dtype=DTYPE,
            trust_remote_code=True,
        ).to(DEVICE).eval()
        _tokenizer = tok
        _model = model
        print("[m3d] model ready", flush=True)
        return _tokenizer, _model


def _load_image_tensor(vid: str) -> torch.Tensor:
    npy_path = volume3d.build_m3d_input(vid)
    if npy_path is None:
        raise HTTPException(status_code=404, detail=f"volume not found or cannot build M3D input: {vid}")
    arr = np.load(str(npy_path))
    if arr.shape != (1, 32, 256, 256):
        raise HTTPException(status_code=500, detail=f"bad M3D input shape for {vid}: {arr.shape}")
    return torch.from_numpy(arr).unsqueeze(0).to(device=DEVICE, dtype=DTYPE)


@app.get("/health")
def health():
    meta = {
        "ok": True,
        "loaded": _model is not None,
        "model_dir": MODEL_DIR,
        "device": DEVICE,
        "dtype": str(DTYPE).replace("torch.", ""),
    }
    if DEVICE == "cuda":
        meta["cuda_device"] = torch.cuda.get_device_name(0)
        meta["cuda_mem_allocated_mb"] = round(torch.cuda.memory_allocated() / 1024 / 1024, 1)
    return meta


@app.post("/m3d/infer", response_model=InferResponse)
def infer(req: InferRequest):
    question = (req.question or DEFAULT_QUESTION).strip()
    tok, model = _load_model()
    image_pt = _load_image_tensor(req.vid)
    input_txt = "<im_patch>" * PROJ_OUT_NUM + question
    encoded = tok(input_txt, return_tensors="pt")
    input_ids = encoded["input_ids"].to(DEVICE)
    attention_mask = encoded.get("attention_mask")
    if attention_mask is not None:
        attention_mask = attention_mask.to(DEVICE)

    gen_kwargs = {
        "max_new_tokens": int(req.max_new_tokens),
        "do_sample": bool(req.do_sample),
    }
    if req.temperature is not None:
        gen_kwargs["temperature"] = float(req.temperature)
    if attention_mask is not None:
        gen_kwargs["attention_mask"] = attention_mask

    # 单卡模型推理串行化，避免并发请求同时占用显存/kv-cache。
    with _model_lock, torch.no_grad():
        output_ids = model.generate(image_pt, input_ids, **gen_kwargs)
    text = tok.batch_decode(output_ids, skip_special_tokens=True)[0].strip()
    return InferResponse(
        vid=req.vid,
        question=question,
        response=text,
        model="M3D-LaMed-Phi-3-4B",
        device=DEVICE,
        dtype=str(DTYPE).replace("torch.", ""),
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT)
