"""Pydantic request/response models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AnalyzeImage(BaseModel):
    key: str
    data_url: str
    image_id: str = ""
    image_label: str = ""
    image_index: int = -1


class AnalyzeStreamRequest(BaseModel):
    scene: str = ""
    stage_label: str
    description: str = ""
    model: str = "G9-V-Med"
    # 对应 scenario_eval_full1054_for_inference.jsonl 的 id（如 wse_0157_00_v2）
    sample_id: str = ""
    # eval = 战创伤专用五段模板；plain = 仅场景+描述+图片（通用消融）
    prompt_style: Literal["eval", "plain"] = "eval"
    images: list[AnalyzeImage] = Field(default_factory=list)
