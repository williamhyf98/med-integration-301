"""Build analysis prompts from in-file stage templates (eval) or plain ablation.

G9 / eval：阶段骨架写在本文件，运行时只拼接【可见伤情】与【图像输入】。
不再从 scenario_eval_full1054_for_inference.jsonl 加载或按 sample_id 精确回放。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Stable order when multiple images are attached
IMAGE_KEY_ORDER = ("injury", "xray", "ecg", "ct", "other")

# ---------------------------------------------------------------------------
# G9 · EVAL — 完整未拼接架构（改 prompt 直接改这里）
# ---------------------------------------------------------------------------

EVAL_SYSTEM = (
    "你是一名严谨的战时分级救治军医，请按《战伤救治规则》与战创伤救治原则作答，分点、结构化、可执行。"
)

EVAL_OUTPUT_FORMAT = (
    "【输出格式】\n"
    "一、图像/影像判读\n"
    "二、本阶段处置措施\n"
    "三、伤情特异处置\n"
    "四、分类、伤标、后送/分流和交接记录\n"
    "五、安全禁忌和不得遗漏事项"
)

# 有图时【图像输入】正文（不再写「创面照片」等模态前缀）
_IMAGE_INPUT_GUIDANCE = (
    "请基于图像本身判读，不要用文字脑测补全图像结论。"
    # "所附图像均与本伤员伤情及战创伤救治场景相关，请在该前提下基于图像本身判读，"
    # "提取可用于伤情判断与处置的信息（含创面、致伤环境/机制、检查影像等），不得输出臆测未见的内容。\n"
)


def _stage_head(stage_label: str) -> str:
    return (
        f"你是一名战时分级救治军医，当前阶段为【{stage_label}】。\n"
        "请根据当前可见伤情，给出符合战时分级救治场景的判断和处置建议。\n\n"
        "【可见伤情】\n"
    )


def _stage_task(task_body: str) -> str:
    return f"{task_body}\n\n{EVAL_OUTPUT_FORMAT}"


@dataclass(frozen=True)
class StagePromptTemplate:
    stage_label: str
    system_prompt: str
    head: str  # through 【可见伤情】\n
    task_and_format: str  # 【任务要求】 body + 【输出格式】…


# 各阶段仅 task 正文不同；head / system / 输出格式共用骨架
_STAGE_TASK_BODY: dict[str, str] = {
    "伤员发生地": (
        "请结合当前战现场条件，判断伤情和即时风险，"
        "给出现场急救处置、伤标/后送建议和安全禁忌。"
    ),
    "野战分类场": (
        "请复核前序处置，判断当前伤情优先级，"
        "给出分类、伤标、分流去向、后送或进一步处置建议。"
    ),
    "收容处置组": (
        "请根据当前伤情和已有交接信息，复查伤情，"
        "判断需要完善的检查、处置方向、分流去向和安全注意事项。"
    ),
    "重伤救治组": (
        "请围绕当前重伤救治阶段，识别危及生命的问题，"
        "给出复苏、监测、进一步检查、手术或后送决策。"
    ),
    "手术组": (
        "请根据当前手术阶段，给出围手术期评估、手术处置重点、"
        "术中支持、术后去向和交接建议。"
    ),
    "洗消组": (
        "请针对疑似污染/洗消场景，给出人员防护、污染控制、"
        "伤员处置、复测分流与安全注意事项。"
    ),
}

STAGE_TEMPLATES: dict[str, StagePromptTemplate] = {
    stage: StagePromptTemplate(
        stage_label=stage,
        system_prompt=EVAL_SYSTEM,
        head=_stage_head(stage),
        task_and_format=_stage_task(task),
    )
    for stage, task in _STAGE_TASK_BODY.items()
}


def get_stage_templates() -> dict[str, StagePromptTemplate]:
    return STAGE_TEMPLATES


# Back-compat alias（旧代码 / 文档曾用此名）
SYSTEM_PROMPT = EVAL_SYSTEM


# 已停用：不再向模型注入预设标题清单；多图时由模型根据影像内容自拟标题。
# def _human_image_label(item: dict[str, Any], *, index: int = 0) -> str:
#     """Natural label for multi-image output headings."""
#     key = str(item.get("key") or "").strip()
#     raw = str(item.get("label") or "").strip()
#     modality = {
#         "injury": "创面照片",
#         "xray": "X 线 / DR",
#         "ecg": "十二导联心电图",
#         "ct": "CT",
#         "other": "其他影像",
#     }.get(key)
#     if modality:
#         base = modality
#     elif raw:
#         base = raw.split("·", 1)[0].strip() or raw
#     else:
#         base = key or f"影像{index + 1}"
#     image_index = item.get("image_index")
#     if isinstance(image_index, int) and image_index >= 0:
#         n = image_index + 1
#     else:
#         n = None
#     if n is not None and n > 0:
#         count_hint = item.get("image_count")
#         if count_hint is None:
#             return base if n == 1 else f"{base}（第{n}张）"
#         if isinstance(count_hint, int) and count_hint <= 1:
#             return base
#         return f"{base}（第{n}张）"
#     return base


def _image_block(
    image_keys: list[str],
    image_items: list[dict[str, Any]] | None = None,
) -> str:
    """【图像输入】正文：有图时一句统一判读要求，无图则明示。"""
    has_items = False
    if image_items:
        has_items = any(
            str(item.get("key") or "").strip() in IMAGE_KEY_ORDER for item in image_items
        )
    if not has_items:
        has_items = any(k in IMAGE_KEY_ORDER for k in (image_keys or []))
    return _IMAGE_INPUT_GUIDANCE if has_items else "无图像输入。"


def _per_image_output_instruction(image_items: list[dict[str, Any]] | None) -> str:
    if not image_items:
        return ""
    n_images = sum(
        1
        for item in image_items
        if str(item.get("key") or "").strip() in IMAGE_KEY_ORDER
    )
    # 单图不注入；多图才注入「完整性优先」文案（不附预设标题清单）。
    if n_images <= 1:
        return ""
    return (
        "\n\n【逐图像判读要求】\n"
        "当前为多张图像输入。在“一、图像/影像判读”中，请把图像类型作为标题，并按顺序分别论述各图像详细所见与判断，"
        "标题需根据图像内容给出合适的名称（如「创面照片」「受伤环境图」「心电图」「X光」「CT」等）。\n"
        "每张图像的判读都应尽量完整：写清部位、伤类/伤型所见（如有），以及图像支持的详细判读\n"
        "分图像写完后，用一小段做综合判读（结合图像判读结果与伤情背景）。\n"
        "综合段不能代替各影像本身的分别判读。\n"
        "必须且只能用固定格式对标题分节：每张影像独占一行「- 标题」。\n"
        "标题后换行再写正文；不要使用 ###、1. **标题**、列表加粗等其它分节写法。\n"
        # "在生成处置措施（如「本阶段处置措施」「伤情特异处置」及分类/后送等）时，必须综合考虑各影像信息。"
    )


def build_user_prompt(
    *,
    stage_label: str,
    visible_injury: str,
    image_keys: list[str],
    sample_id: str | None = None,  # deprecated: ignored (no JSONL replay)
    image_items: list[dict[str, Any]] | None = None,
) -> str:
    """Compose eval user prompt from in-file stage template + live fields."""
    _ = sample_id
    tmpl = STAGE_TEMPLATES.get(stage_label)
    if not tmpl:
        raise ValueError(f"unsupported stage for eval prompt: {stage_label}")

    injury_text = (visible_injury or "").strip() or "（未填写可见伤情）"
    image_block = _image_block(image_keys, image_items)
    prompt = (
        f"{tmpl.head}{injury_text}\n\n"
        f"【图像输入】\n{image_block}\n\n"
        f"【任务要求】\n{tmpl.task_and_format}"
    )
    return f"{prompt}{_per_image_output_instruction(image_items)}"


# ---------------------------------------------------------------------------
# PLAIN — GPT / Gemini 共用（民用急诊消融）
# ---------------------------------------------------------------------------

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
            _ = annotate_images  # 影像说明文字不再写入 prompt；仅保留 image_url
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
    sample_id: str | None = None,  # deprecated: ignored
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

    _ = sample_id
    tmpl = STAGE_TEMPLATES.get(stage_label)
    if not tmpl:
        raise ValueError(f"unsupported stage for eval prompt: {stage_label}")

    user_prompt = build_user_prompt(
        stage_label=stage_label,
        visible_injury=visible_injury,
        image_keys=image_keys,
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
        {"role": "system", "content": tmpl.system_prompt},
        {"role": "user", "content": content},
    ]
