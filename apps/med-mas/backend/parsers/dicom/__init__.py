"""
backend.parsers.dicom
---------------------

同事提供的 DICOM 多模态适配器（二次封装）。

对外稳定入口
~~~~~~~~~~~~
- :func:`dicom_to_multimodal_bundle` —— 一个目录扫描并输出 PNG/MP4 + manifest.json
- :func:`dicom_to_pil_images`        —— 单文件/目录 → PIL 图片列表 + 元数据
- :func:`prepare_bundle_for_context` —— 按上下文预算裁剪 image/video 数量
- :func:`prepare_images_for_context` —— 只处理 PIL 图片列表的预算裁剪
- :func:`estimate_image_tokens`      —— 单张图片的 vLLM 视觉 token 估算

上层模块（``backend.parsers.dicom_parser``）负责把这些原语拼装成
:class:`backend.core.state.RawDicomSeries`。业务代码不建议直接 import
本子包内部实现。
"""

from __future__ import annotations

from backend.parsers.dicom.adapter import (
    DicomAdapterError,
    DicomImageRecord,
    dicom_to_multimodal_bundle,
    dicom_to_pil_images,
    export_dicom_images_jsonl,
    save_debug_outputs,
)
from backend.parsers.dicom.budget import (
    DEFAULT_MAX_CONTEXT_TOKENS,
    DEFAULT_RESERVED_OUTPUT_TOKENS,
    DEFAULT_RESERVED_TEXT_TOKENS,
    DEFAULT_SAFETY_MARGIN_TOKENS,
    PreparedBundleResult,
    PreparedImageResult,
    estimate_image_tokens,
    image_token_budget,
    load_images_or_dicom,
    prepare_bundle_for_context,
    prepare_images_for_context,
    target_size_for_token_budget,
    uniformly_sample_images,
)
from backend.parsers.dicom.ultrasound import (
    USMode,
    USRecord,
    is_ultrasound,
    process_us_dicom,
)

__all__ = [
    # adapter
    "DicomAdapterError",
    "DicomImageRecord",
    "dicom_to_multimodal_bundle",
    "dicom_to_pil_images",
    "export_dicom_images_jsonl",
    "save_debug_outputs",
    # budget
    "DEFAULT_MAX_CONTEXT_TOKENS",
    "DEFAULT_RESERVED_OUTPUT_TOKENS",
    "DEFAULT_RESERVED_TEXT_TOKENS",
    "DEFAULT_SAFETY_MARGIN_TOKENS",
    "PreparedBundleResult",
    "PreparedImageResult",
    "estimate_image_tokens",
    "image_token_budget",
    "load_images_or_dicom",
    "prepare_bundle_for_context",
    "prepare_images_for_context",
    "target_size_for_token_budget",
    "uniformly_sample_images",
    # ultrasound
    "USMode",
    "USRecord",
    "is_ultrasound",
    "process_us_dicom",
]
