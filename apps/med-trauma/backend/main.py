"""War trauma demo API — analyze stream."""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from llm_client import ping as llm_ping, stream_chat
from model_registry import AVAILABLE_MODELS, config_for_model
from prompt_builder import IMAGE_KEY_ORDER, build_chat_messages
from schemas import AnalyzeStreamRequest

load_dotenv()

DEMO_TOKEN = os.getenv("DEMO_TOKEN", "demo")
API_PORT = int(os.getenv("API_PORT", "8080"))

app = FastAPI(title="War Trauma Demo API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def verify_token(x_demo_token: str | None = Header(default=None)) -> None:
    if DEMO_TOKEN and x_demo_token != DEMO_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid demo token")


@app.get("/health")
def health():
    return {"ok": True}


MODALITY_LABELS: dict[str, str] = {
    "injury": "创面照片",
    "ecg": "心电图",
    "xray": "X光",
    "ct": "CT",
    "other": "其他",
}

def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.get("/models")
def list_models():
    default_model = AVAILABLE_MODELS[0]["name"]
    return {
        "models": AVAILABLE_MODELS,
        "default_model": default_model,
    }


@app.get("/llm/ping")
def llm_ping_route(model: str | None = Query(default=None)):
    return llm_ping(config_for_model(model))


@app.post("/analyze/stream")
def analyze_stream(body: AnalyzeStreamRequest):
    image_keys: list[str] = []
    image_urls: dict[str, list[str]] = {}
    image_items: list[dict[str, str | int]] = []
    image_counts: dict[str, int] = {}
    for image in body.images:
        if image.key not in IMAGE_KEY_ORDER:
            continue
        fallback_index = image_counts.get(image.key, 0)
        image_counts[image.key] = fallback_index + 1
        if image.key not in image_keys:
            image_keys.append(image.key)
        if image.data_url:
            image_urls.setdefault(image.key, []).append(image.data_url)
            image_index = image.image_index if image.image_index >= 0 else fallback_index
            image_id = (image.image_id or "").strip() or f"{image.key}-{image_index + 1}"
            image_label = (image.image_label or "").strip() or (
                f"{MODALITY_LABELS.get(image.key, image.key)} · 影像 {image_index + 1}"
            )
            image_items.append({
                "key": image.key,
                "image_id": image_id,
                "label": image_label,
                "image_index": image_index,
                "data_url": image.data_url,
            })

    for item in image_items:
        item["image_count"] = image_counts.get(str(item.get("key") or ""), 1)

    try:
        messages = build_chat_messages(
            stage_label=body.stage_label,
            visible_injury=body.description,
            image_keys=image_keys,
            image_data_urls=image_urls,
            sample_id=(body.sample_id or "").strip() or None,
            image_items=image_items,
            prompt_style=body.prompt_style,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = config_for_model(body.model)

    scene_label = body.stage_label
    modalities = [
        {"key": key, "label": MODALITY_LABELS.get(key, key)}
        for key in image_keys
    ]

    def event_stream():
        yield _sse({
            "type": "meta",
            "model": cfg.model,
            "scene": scene_label,
            "modalities": modalities,
            "prompt_style": body.prompt_style,
        })
        try:
            for token in stream_chat(messages, cfg):
                if token:
                    yield _sse({"type": "token", "token": token})
            yield _sse({"type": "done"})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "error": str(exc)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=API_PORT, reload=True)
