"""Build analysis prompts from scenario_eval_full1054_for_inference.jsonl.

Prompts are stage-specific (伤员发生地 / 野战分类场 / …). When a sample_id
(v2_id) is provided, the exact prompt text from that row is used; otherwise
the stage template extracted from the JSONL is filled with the live
description and attached image keys.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

# monorepo: apps/med-trauma/frontend/public/data/…
# standalone layout fallback: <root>/public/data/…
_APP_ROOT = Path(__file__).resolve().parents[1]
_CANDIDATES = (
    _APP_ROOT / "frontend" / "public" / "data" / "scenario_eval_full1054_for_inference.jsonl",
    _APP_ROOT / "public" / "data" / "scenario_eval_full1054_for_inference.jsonl",
)
_DEFAULT_JSONL = next((p for p in _CANDIDATES if p.is_file()), _CANDIDATES[0])

INFERENCE_JSONL = Path(
    os.environ.get("INFERENCE_PROMPT_JSONL", str(_DEFAULT_JSONL))
)

# Stable order when multiple images are attached
IMAGE_KEY_ORDER = ("injury", "xray", "ecg", "ct", "other")

# UI 有「洗消组」，但 inference JSONL 未覆盖；保留与历史一致的兜底
_DECON_FALLBACK_SYSTEM = (
    "你是一名严谨的战时分级救治军医，请按《战伤救治规则》与战创伤救治原则作答，分点、结构化、可执行。"
)
_DECON_FALLBACK_TASK = (
    "请针对疑似污染/洗消场景，给出人员防护、污染控制、伤员处置、复测分流与安全注意事项。"
)
_DECON_FALLBACK_OUTPUT = (
    "【输出格式】\n"
    "一、图像/影像判读\n"
    "二、本阶段处置措施\n"
    "三、伤情特异处置\n"
    "四、分类、伤标、后送/分流和交接记录\n"
    "五、安全禁忌和不得遗漏事项"
)
_IMAGE_INPUT_LINES: dict[str, str] = {
    "injury": "创面照片：请基于图像本身判读，不要用文字臆测补全图像结论。",
    "xray": "X 线 / DR：请基于图像本身判读，不要用文字臆测补全图像结论。",
    "ecg": "十二导联心电图：请基于图像本身判读，不要用文字臆测补全图像结论。",
    "ct": "CT：请基于图像本身判读，不要用文字臆测补全图像结论。",
}

_VISIBLE_RE = re.compile(
    r"^(?P<head>.*?【可见伤情】\n)(?P<body>.*?)(\n\n【图像输入】\n)(?P<img>.*?)(\n\n【任务要求】\n)(?P<tail>.*)$",
    re.S,
)


@dataclass(frozen=True)
class StagePromptTemplate:
    stage_label: str
    system_prompt: str
    head: str  # through 【可见伤情】\n
    image_input_lines: dict[str, str]  # api key → bullet line text (no leading "- ")
    task_and_format: str  # 【任务要求】 body + 【输出格式】…


@dataclass(frozen=True)
class SamplePrompt:
    sample_id: str
    stage_label: str
    system_prompt: str
    prompt: str


def _parse_prompt_parts(prompt: str) -> dict[str, str] | None:
    m = _VISIBLE_RE.match(prompt or "")
    if not m:
        return None
    return {
        "head": m.group("head"),
        "body": m.group("body"),
        "img": m.group("img"),
        "tail": m.group("tail"),
    }


def _parse_image_lines(image_block: str) -> dict[str, str]:
    """Map API image keys to line text (without leading '- ')."""
    out: dict[str, str] = {}
    block = (image_block or "").strip()
    if not block or block == "无图像输入。":
        return out
    for raw in block.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            line = line[2:].strip()
        if not line:
            continue
        if line.startswith("创面照片"):
            out["injury"] = line
        elif line.startswith("X 线") or line.startswith("X线"):
            out["xray"] = line
        elif line.startswith("十二导联心电图"):
            out["ecg"] = line
        elif line.startswith("CT"):
            out["ct"] = line
    return out


@lru_cache(maxsize=1)
def _load_inference_bank() -> tuple[dict[str, StagePromptTemplate], dict[str, SamplePrompt]]:
    path = INFERENCE_JSONL
    if not path.is_file():
        raise FileNotFoundError(f"inference prompt jsonl not found: {path}")

    stage_templates: dict[str, StagePromptTemplate] = {}
    samples: dict[str, SamplePrompt] = {}

    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            sample_id = str(row.get("id") or "").strip()
            stage = str(row.get("stage") or "").strip()
            system_prompt = str(row.get("system_prompt") or "").strip()
            prompt = str(row.get("prompt") or "")
            if not stage or not prompt:
                continue

            if sample_id:
                samples[sample_id] = SamplePrompt(
                    sample_id=sample_id,
                    stage_label=stage,
                    system_prompt=system_prompt or _DECON_FALLBACK_SYSTEM,
                    prompt=prompt,
                )

            if stage in stage_templates:
                continue
            parts = _parse_prompt_parts(prompt)
            if not parts:
                continue
            img_lines = _parse_image_lines(parts["img"])
            # merge known line texts from this sample; keep defaults for missing mods
            for key, default in _IMAGE_INPUT_LINES.items():
                img_lines.setdefault(key, default)
            stage_templates[stage] = StagePromptTemplate(
                stage_label=stage,
                system_prompt=system_prompt or _DECON_FALLBACK_SYSTEM,
                head=parts["head"],
                image_input_lines=img_lines,
                task_and_format=parts["tail"],
            )

    # 洗消组兜底（JSONL 无此阶段）
    if "洗消组" not in stage_templates:
        stage_templates["洗消组"] = StagePromptTemplate(
            stage_label="洗消组",
            system_prompt=_DECON_FALLBACK_SYSTEM,
            head=(
                "你是一名战时分级救治军医，当前阶段为【洗消组】。\n"
                "请根据当前可见伤情，给出符合战时分级救治场景的判断和处置建议。\n\n"
                "【可见伤情】\n"
            ),
            image_input_lines=dict(_IMAGE_INPUT_LINES),
            task_and_format=f"{_DECON_FALLBACK_TASK}\n\n{_DECON_FALLBACK_OUTPUT}",
        )

    if not stage_templates:
        raise RuntimeError(f"no stage templates parsed from {path}")
    return stage_templates, samples


def get_stage_templates() -> dict[str, StagePromptTemplate]:
    return _load_inference_bank()[0]


def get_sample_prompt(sample_id: str | None) -> SamplePrompt | None:
    if not sample_id:
        return None
    return _load_inference_bank()[1].get(str(sample_id).strip())


def _human_image_label(item: dict[str, Any], *, index: int = 0) -> str:
    """Natural label for prompts — never [injury-1] / 「创面照片 · 影像 1」机器编号。"""
    key = str(item.get("key") or "").strip()
    raw = str(item.get("label") or "").strip()
    modality = {
        "injury": "创面照片",
        "xray": "X 线 / DR",
        "ecg": "十二导联心电图",
        "ct": "CT",
        "other": "其他影像",
    }.get(key)
    if modality:
        base = modality
    elif raw:
        base = raw.split("·", 1)[0].strip() or raw
    else:
        base = key or f"影像{index + 1}"
    # 「创面照片 · 影像 1」→ 创面照片；多张时用第 N 张
    image_index = item.get("image_index")
    if isinstance(image_index, int) and image_index >= 0:
        n = image_index + 1
    else:
        # fallback: parse trailing digits from image_id only for ordering, not for display id
        n = None
    if n is not None and n > 0:
        count_hint = item.get("image_count")
        if count_hint is None:
            return base if n == 1 else f"{base}（第{n}张）"
        if isinstance(count_hint, int) and count_hint <= 1:
            return base
        return f"{base}（第{n}张）"
    return base


_IMAGE_INPUT_GUIDANCE = "请基于图像本身判读，不要用文字臆测补全图像结论。"


def _image_block(
    image_keys: list[str],
    lines: dict[str, str],
    image_items: list[dict[str, Any]] | None = None,
) -> str:
    """【图像输入】正文：不再按模态打预设标签，有图时只保留一句统一判读要求。"""
    _ = lines  # 阶段模板里的逐模态文案暂不使用，保留参数兼容调用方
    has_items = False
    if image_items:
        has_items = any(
            str(item.get("key") or "").strip() in IMAGE_KEY_ORDER for item in image_items
        )
    if not has_items:
        has_items = any(k in IMAGE_KEY_ORDER for k in (image_keys or []))
    # 旧版：按模态列出「- 创面照片：… / - 心电图：…」（已弃用，保留对照）
    # if image_items:
    #     bullets = []
    #     for index, item in enumerate(image_items):
    #         ...
    #         bullets.append(f"- {label}：{guidance}")
    return _IMAGE_INPUT_GUIDANCE if has_items else "无图像输入。"


def _per_image_output_instruction(image_items: list[dict[str, Any]] | None) -> str:
    if not image_items:
        return ""
    headings: list[str] = []
    for index, item in enumerate(image_items):
        key = str(item.get("key") or "").strip()
        if key not in IMAGE_KEY_ORDER:
            continue
        label = _human_image_label(item, index=index)
        headings.append(f"- {label}")
    if not headings:
        return ""
    # 原版【逐影像判读要求】（保留注释，便于对照/恢复）：
    # return (
    #     "\n\n【逐影像判读要求】\n"
    #     "在“一、图像/影像判读”中，必须严格按下列标题和顺序逐张输出；"
    #     "每个标题下只写对应影像的判读。即使多张影像属于同一模态，也不得合并。"
    #     "标题使用自然名称即可（如「创面照片」「创面照片（第2张）」），不要写方括号机器编号：\n"
    #     + "\n".join(headings)
    # )
    # 简化版（已弃用，保留对照）：
    # return (
    #     "\n\n【逐影像判读要求】\n"
    #     "在“一、图像/影像判读”中，严格按下列标题和顺序逐张输出判读；"
    #     "每个标题下只写对应影像的判读。即使多张影像属于同一模态，也不得合并。"
    #     "标题使用自然名称即可（如「创面照片」「创面照片（第2张）」）\n"
    #     + "\n".join(headings)
    # )
    # A+B：单图不注入；多图才注入「完整性优先」文案。
    if len(headings) <= 1:
        return ""
    return (
        "\n\n【逐影像判读要求】\n"
        "当前为多张影像输入。在“一、图像/影像判读”中，请把图像类型作为标题，并按顺序分别论述各影像详细所见与判断，"
        "标题使用自然名称即可（如「创面照片」「受伤环境图」「心电图」「X光」「CT」等，需根据图像内容给出合适的名称）。\n"
        "不得把不同影像混写成一段。\n"
        "每张影像的判读都应尽量完整：写清部位、伤类/伤型所见（如有），以及影像支持的详细判读，不能输出臆测内容。\n"
        "分影像写完后，可用一小段做综合判读（结合生命体征与伤情背景）；"
        "综合段不能代替各影像本身的分别判读。\n"
        "必须且只能用固定格式对标题分节：每张影像独占一行「- 标题」，"
        "标题后换行再写正文；不要使用 ###、1. **标题**、列表加粗等其它分节写法。\n"
        + "\n".join(headings)
    )


def build_user_prompt(
    *,
    stage_label: str,
    visible_injury: str,
    image_keys: list[str],
    sample_id: str | None = None,
    image_items: list[dict[str, Any]] | None = None,
) -> str:
    """Compose user prompt from inference JSONL (exact sample or stage template)."""
    sample = get_sample_prompt(sample_id)
    if sample and sample.stage_label == stage_label:
        return sample.prompt
    if sample and not stage_label:
        return sample.prompt

    templates = get_stage_templates()
    tmpl = templates.get(stage_label)
    if not tmpl:
        raise ValueError(f"unsupported stage for eval prompt: {stage_label}")

    injury_text = (visible_injury or "").strip() or "（未填写可见伤情）"
    image_block = _image_block(image_keys, tmpl.image_input_lines, image_items)
    prompt = (
        f"{tmpl.head}{injury_text}\n\n"
        f"【图像输入】\n{image_block}\n\n"
        f"【任务要求】\n{tmpl.task_and_format}"
    )
    # 【逐影像判读要求】由 _per_image_output_instruction 按影像数量决定是否追加
    return f"{prompt}{_per_image_output_instruction(image_items)}"


_PLAIN_SYSTEM = (
    "你是一名民用急诊/创伤科医生，只按普通院前急救与急诊创伤思路作答。"
    "不要扮演军医，不要套用战时分级救治、战伤救治规则或军用分诊体系。"
    "回答使用自然语言；不要输出影像编号、机器标签或占位符"
    "（例如 [injury-1]、[xray-1]、「创面照片 · 影像 1」这类标识）。"
    "禁止提及或建议：伤标、伤票、后送、交接记录、MARCH、START、红黄绿标、"
    "野战分类、分级救治阶梯、战伤救治规则等战创伤/军事专用概念。"
    "可用普通医疗表述代替，例如：止血包扎、固定、吸氧、建立静脉通路、"
    "监测生命体征、尽快转运至有条件医院等。"
)

# 对比消融：不把军用场景名直接喂给通用模型
_PLAIN_STAGE_ALIASES = {
    "伤员发生地": "事故现场",
    "野战分类场": "分诊点",
    "洗消组": "洗消处理点",
    "重伤救治组": "重症救治点",
    "手术组": "手术准备/手术室",
}


def build_plain_user_prompt(
    *,
    stage_label: str,
    visible_injury: str,
) -> str:
    """Minimal civilian prompt: clinical facts + images only (no war-trauma template)."""
    raw_stage = (stage_label or "").strip()
    stage = _PLAIN_STAGE_ALIASES.get(raw_stage, raw_stage) or "未指定"
    injury = (visible_injury or "").strip() or "（未填写患者情况）"
    return (
        f"场景：{stage}\n\n"
        f"患者情况：\n{injury}\n\n"
        "请根据上述信息和所附图片（如有），用普通急诊创伤思路给出判断与处置建议。\n"
        "要求：\n"
        "1. 直接描述所见，不要写影像编号标签（如 [injury-1]）。\n"
        "2. 不要写伤标、伤票、后送、MARCH、军用分诊等战创伤专用内容。\n"
        "3. 结构自定，保持简洁、可执行即可。"
    )


def _user_content_with_images(
    *,
    user_prompt: str,
    image_keys: list[str],
    image_data_urls: dict[str, str | list[str]],
    image_items: list[dict[str, Any]] | None = None,
    annotate_images: bool = True,
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    if image_items:
        for index, item in enumerate(image_items):
            key = str(item.get("key") or "").strip()
            if key not in IMAGE_KEY_ORDER:
                continue
            url = str(item.get("data_url") or "").strip()
            if not url:
                continue
            # 暂时注释：影像说明文字不再写入 prompt；仅保留 image_url 附件。
            # if annotate_images:
            #     label = _human_image_label(item, index=index)
            #     content.append({
            #         "type": "text",
            #         "text": f"以下为【{label}】。",
            #     })
            _ = annotate_images  # 保留参数，避免调用方改动
            content.append({"type": "image_url", "image_url": {"url": url}})
    else:
        for key in IMAGE_KEY_ORDER:
            if key not in image_keys:
                continue
            value = image_data_urls.get(key)
            urls = value if isinstance(value, list) else [value]
            for url in urls:
                if url:
                    content.append({"type": "image_url", "image_url": {"url": url}})
    content.append({"type": "text", "text": user_prompt})
    return content


def build_plain_chat_messages(
    *,
    stage_label: str,
    visible_injury: str,
    image_keys: list[str],
    image_data_urls: dict[str, str | list[str]],
    image_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """No war-trauma system / 五段输出格式 — for generic-model ablation."""
    user_prompt = build_plain_user_prompt(
        stage_label=stage_label,
        visible_injury=visible_injury,
    )
    content = _user_content_with_images(
        user_prompt=user_prompt,
        image_keys=image_keys,
        image_data_urls=image_data_urls,
        image_items=image_items,
        # 绝不把 [injury-1] / 「创面照片 · 影像 1」喂给通用模型
        annotate_images=False,
    )
    return [
        {"role": "system", "content": _PLAIN_SYSTEM},
        {"role": "user", "content": content},
    ]


def build_chat_messages(
    *,
    stage_label: str,
    visible_injury: str,
    image_keys: list[str],
    image_data_urls: dict[str, str | list[str]],
    sample_id: str | None = None,
    image_items: list[dict[str, Any]] | None = None,
    prompt_style: str = "eval",
) -> list[dict[str, Any]]:
    style = (prompt_style or "eval").strip().lower()
    if style == "plain":
        return build_plain_chat_messages(
            stage_label=stage_label,
            visible_injury=visible_injury,
            image_keys=image_keys,
            image_data_urls=image_data_urls,
            image_items=image_items,
        )

    sample = get_sample_prompt(sample_id)
    if sample and (not stage_label or sample.stage_label == stage_label):
        system_prompt = sample.system_prompt
        user_prompt = f"{sample.prompt}{_per_image_output_instruction(image_items)}"
    else:
        templates = get_stage_templates()
        tmpl = templates.get(stage_label)
        if not tmpl:
            raise ValueError(f"unsupported stage for eval prompt: {stage_label}")
        system_prompt = tmpl.system_prompt
        user_prompt = build_user_prompt(
            stage_label=stage_label,
            visible_injury=visible_injury,
            image_keys=image_keys,
            sample_id=None,
            image_items=image_items,
        )

    content = _user_content_with_images(
        user_prompt=user_prompt,
        image_keys=image_keys,
        image_data_urls=image_data_urls,
        image_items=image_items,
        annotate_images=True,
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": content},
    ]


# Back-compat aliases used by older imports / docs
SYSTEM_PROMPT = _DECON_FALLBACK_SYSTEM
