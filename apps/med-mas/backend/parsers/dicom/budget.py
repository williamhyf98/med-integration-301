"""Prepare DICOM-derived PIL images to fit a vLLM multimodal token budget.

The estimator is calibrated for the current Qwen/vLLM setup observed in local
tests: a 512x512 image costs about 256 visual tokens plus small template
overhead. Treat this as a practical budget controller rather than an exact
tokenizer replacement.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image

from backend.parsers.dicom.adapter import dicom_to_pil_images, save_debug_outputs


DEFAULT_MAX_CONTEXT_TOKENS = 131_072
DEFAULT_RESERVED_TEXT_TOKENS = 4_096
DEFAULT_RESERVED_OUTPUT_TOKENS = 4_096
DEFAULT_SAFETY_MARGIN_TOKENS = 4_096
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


@dataclass(frozen=True)
class PreparedImageResult:
    images: list[Image.Image]
    report: dict[str, object]


def estimate_image_tokens(width: int, height: int, *, patch_size: int = 32, min_tokens: int = 64) -> int:
    """Estimate visual tokens for one image.

    This follows the empirical pattern seen in vLLM responses:
    512x512 -> about 16 * 16 = 256 image tokens.
    """

    return max(min_tokens, math.ceil(width / patch_size) * math.ceil(height / patch_size))


def image_token_budget(
    *,
    max_context_tokens: int = DEFAULT_MAX_CONTEXT_TOKENS,
    reserved_text_tokens: int = DEFAULT_RESERVED_TEXT_TOKENS,
    reserved_output_tokens: int = DEFAULT_RESERVED_OUTPUT_TOKENS,
    safety_margin_tokens: int = DEFAULT_SAFETY_MARGIN_TOKENS,
) -> int:
    budget = max_context_tokens - reserved_text_tokens - reserved_output_tokens - safety_margin_tokens
    if budget <= 0:
        raise ValueError("Reserved token counts leave no budget for images.")
    return budget


def target_size_for_token_budget(
    width: int,
    height: int,
    token_budget: int,
    *,
    patch_size: int = 32,
    min_side: int = 64,
    min_tokens: int = 64,
) -> tuple[int, int]:
    """Find a resized image size whose estimated token count fits the budget."""

    token_budget = max(min_tokens, token_budget)
    current_tokens = estimate_image_tokens(width, height, patch_size=patch_size, min_tokens=min_tokens)
    if current_tokens <= token_budget:
        return width, height

    scale = math.sqrt(token_budget / current_tokens)
    target_width = max(min_side, int(width * scale))
    target_height = max(min_side, int(height * scale))

    # Round down to patch multiples so token estimates are stable and conservative.
    target_width = max(min_side, (target_width // patch_size) * patch_size)
    target_height = max(min_side, (target_height // patch_size) * patch_size)

    while (
        target_width > min_side
        and target_height > min_side
        and estimate_image_tokens(target_width, target_height, patch_size=patch_size, min_tokens=min_tokens)
        > token_budget
    ):
        target_width = max(min_side, target_width - patch_size)
        target_height = max(min_side, target_height - patch_size)

    return target_width, target_height


def uniformly_sample_images(images: list[Image.Image], max_images: int) -> list[Image.Image]:
    """Keep frames spread across the whole series."""

    if max_images >= len(images):
        return images
    if max_images <= 0:
        return []
    if max_images == 1:
        return [images[len(images) // 2]]
    indexes = [round(i * (len(images) - 1) / (max_images - 1)) for i in range(max_images)]
    return [images[index] for index in indexes]


def prepare_images_for_context(
    images: list[Image.Image],
    *,
    max_context_tokens: int = DEFAULT_MAX_CONTEXT_TOKENS,
    reserved_text_tokens: int = DEFAULT_RESERVED_TEXT_TOKENS,
    reserved_output_tokens: int = DEFAULT_RESERVED_OUTPUT_TOKENS,
    safety_margin_tokens: int = DEFAULT_SAFETY_MARGIN_TOKENS,
    patch_size: int = 32,
    min_side: int = 64,
    min_tokens: int = 64,
    overflow_policy: Literal["resize_then_sample", "resize_only", "sample_only"] = "resize_then_sample",
) -> PreparedImageResult:
    """Resize and, if needed, uniformly sample images to fit the context budget."""

    budget = image_token_budget(
        max_context_tokens=max_context_tokens,
        reserved_text_tokens=reserved_text_tokens,
        reserved_output_tokens=reserved_output_tokens,
        safety_margin_tokens=safety_margin_tokens,
    )
    original_tokens = sum(estimate_image_tokens(*image.size, patch_size=patch_size, min_tokens=min_tokens) for image in images)
    original_sizes = [list(image.size) for image in images]

    working = images
    resized = False
    sampled = False

    if original_tokens > budget and overflow_policy in {"resize_then_sample", "resize_only"} and images:
        per_image_budget = max(min_tokens, budget // len(images))
        resized_images: list[Image.Image] = []
        for image in images:
            target_size = target_size_for_token_budget(
                image.width,
                image.height,
                per_image_budget,
                patch_size=patch_size,
                min_side=min_side,
                min_tokens=min_tokens,
            )
            if target_size == image.size:
                resized_images.append(image)
            else:
                resized_images.append(image.resize(target_size, Image.Resampling.LANCZOS))
                resized = True
        working = resized_images

    current_tokens = sum(estimate_image_tokens(*image.size, patch_size=patch_size, min_tokens=min_tokens) for image in working)
    if current_tokens > budget and overflow_policy in {"resize_then_sample", "sample_only"}:
        # At minimum, each retained image costs min_tokens. Sample enough frames to fit.
        max_images = max(1, budget // min_tokens)
        working = uniformly_sample_images(working, max_images)
        sampled = True
        current_tokens = sum(estimate_image_tokens(*image.size, patch_size=patch_size, min_tokens=min_tokens) for image in working)

    report: dict[str, object] = {
        "max_context_tokens": max_context_tokens,
        "reserved_text_tokens": reserved_text_tokens,
        "reserved_output_tokens": reserved_output_tokens,
        "safety_margin_tokens": safety_margin_tokens,
        "image_token_budget": budget,
        "num_images_original": len(images),
        "num_images_prepared": len(working),
        "original_estimated_image_tokens": original_tokens,
        "prepared_estimated_image_tokens": current_tokens,
        "fits_budget": current_tokens <= budget,
        "resized": resized,
        "sampled": sampled,
        "original_first_size": original_sizes[0] if original_sizes else None,
        "prepared_first_size": list(working[0].size) if working else None,
        "prepared_unique_sizes": sorted({tuple(image.size) for image in working}),
        "overflow_policy": overflow_policy,
    }
    return PreparedImageResult(images=working, report=report)


@dataclass(frozen=True)
class PreparedBundleResult:
    """A budget-fit multimodal bundle produced from a ``dicom_to_multimodal_bundle`` manifest.

    ``video_records`` are kept as videos (the model server consumes them via
    ``video_url``). Their entry in ``per_record_frame_budget`` says how many
    frames the server should sample. ``image_records`` covers native stills
    plus per-cine keyframe grids that were saved as PNGs upstream.
    """

    image_records: list[dict[str, object]]
    video_records: list[dict[str, object]]
    per_record_frame_budget: dict[str, int]
    report: dict[str, object]


def load_images_or_dicom(
    input_path: str | Path,
    *,
    input_type: Literal["auto", "dicom", "images"] = "auto",
    max_frames: int | None = None,
) -> tuple[list[Image.Image], dict[str, object]]:
    """Load either raw DICOM input or existing image files as PIL images."""

    path = Path(input_path)
    if input_type == "auto":
        if _collect_dicom_paths(path):
            input_type = "dicom"
        elif _collect_image_paths(path):
            input_type = "images"
        else:
            raise FileNotFoundError(f"No DICOM or image files found in: {path}")

    if input_type == "dicom":
        images, metadata = dicom_to_pil_images(path, output_mode="RGB", max_frames=max_frames)
        metadata["input_type"] = "dicom"
        return images, metadata

    image_paths = _collect_image_paths(path)
    if max_frames is not None:
        image_paths = image_paths[:max_frames]
    if not image_paths:
        raise FileNotFoundError(f"No image files found in: {path}")
    images = [Image.open(image_path).convert("RGB") for image_path in image_paths]
    metadata: dict[str, object] = {
        "input": str(path),
        "input_type": "images",
        "num_input_files": len(image_paths),
        "num_series": 0,
        "num_output_images": len(images),
        "series": [],
        "outputs": [
            {
                "source_path": str(image_path),
                "frame_index": None,
                "window": {"name": "source_image", "center": None, "width": None},
                "pil_mode": image.mode,
                "size": list(image.size),
                "metadata": {"SourceImagePath": str(image_path)},
            }
            for image_path, image in zip(image_paths, images)
        ],
        "notes": ["Input was loaded from existing image files, not DICOM headers."],
    }
    return images, metadata


def _collect_image_paths(path: Path) -> list[Path]:
    if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
        return [path]
    if path.is_dir():
        return sorted(
            child
            for child in path.rglob("*")
            if child.is_file() and child.suffix.lower() in IMAGE_SUFFIXES
        )
    return []


def _collect_dicom_paths(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if _looks_like_dicom(path) else []
    if path.is_dir():
        return sorted(child for child in path.rglob("*") if child.is_file() and _looks_like_dicom(child))
    return []


def _looks_like_dicom(path: Path) -> bool:
    if path.suffix.lower() in {".dcm", ".dicom", ".ima"}:
        return True
    try:
        with path.open("rb") as handle:
            handle.seek(128)
            return handle.read(4) == b"DICM"
    except OSError:
        return False


def prepare_bundle_for_context(
    manifest: dict,
    *,
    max_context_tokens: int = DEFAULT_MAX_CONTEXT_TOKENS,
    reserved_text_tokens: int = DEFAULT_RESERVED_TEXT_TOKENS,
    reserved_output_tokens: int = DEFAULT_RESERVED_OUTPUT_TOKENS,
    safety_margin_tokens: int = DEFAULT_SAFETY_MARGIN_TOKENS,
    max_frames_per_video: int = 8,
    min_frames_per_video: int = 4,
    patch_size: int = 32,
    min_side: int = 64,
    min_tokens: int = 64,
) -> PreparedBundleResult:
    """Fit an image + video multimodal bundle into a token budget.

    Videos stay as videos — this function only decides how many frames each
    should contribute to the shared token budget (the model server samples
    that many on its side). Stills and cine keyframe grids are then resized
    against the remaining budget with the existing image budgeter.
    """

    budget = image_token_budget(
        max_context_tokens=max_context_tokens,
        reserved_text_tokens=reserved_text_tokens,
        reserved_output_tokens=reserved_output_tokens,
        safety_margin_tokens=safety_margin_tokens,
    )
    records = list(manifest.get("records", []))
    image_records = [r for r in records if r.get("kind") == "image"]
    video_records = [r for r in records if r.get("kind") == "video"]

    per_record_frame_budget: dict[str, int] = {}
    video_pool_tokens = int(budget * 0.4) if video_records else 0
    if video_records:
        base = max(min_frames_per_video, video_pool_tokens // (len(video_records) * min_tokens))
        base = min(base, max_frames_per_video)
        for r in video_records:
            src = int(r.get("num_frames") or max_frames_per_video)
            frames = min(base, max(min_frames_per_video, src))
            key = r.get("source_path") or r.get("output_path") or ""
            per_record_frame_budget[key] = frames

    still_images: list[Image.Image] = []
    still_owners: list[dict] = []
    for r in image_records:
        p = r.get("output_path")
        if not p or not Path(p).exists():
            continue
        still_images.append(Image.open(p).convert("RGB"))
        still_owners.append(r)

    reserved_for_videos = sum(n * min_tokens for n in per_record_frame_budget.values())
    prepared_stills = prepare_images_for_context(
        still_images,
        max_context_tokens=max_context_tokens,
        reserved_text_tokens=reserved_text_tokens,
        reserved_output_tokens=reserved_output_tokens + reserved_for_videos,
        safety_margin_tokens=safety_margin_tokens,
        patch_size=patch_size,
        min_side=min_side,
        min_tokens=min_tokens,
    )

    total_kept = len(prepared_stills.images)
    if total_kept < len(still_owners):
        if total_kept <= 1:
            picked_owners = [still_owners[len(still_owners) // 2]] if still_owners else []
        else:
            idx = [round(i * (len(still_owners) - 1) / (total_kept - 1)) for i in range(total_kept)]
            picked_owners = [still_owners[i] for i in idx]
    else:
        picked_owners = still_owners

    prepared_still_records = [
        {**owner, "prepared_size": list(img.size)}
        for img, owner in zip(prepared_stills.images, picked_owners)
    ]
    prepared_video_records = [
        {**r, "frames_to_sample": per_record_frame_budget.get(r.get("source_path") or r.get("output_path") or "", min_frames_per_video)}
        for r in video_records
    ]

    report: dict[str, object] = {
        "image_token_budget": budget,
        "num_stills_in": len(image_records),
        "num_stills_out": len(prepared_still_records),
        "num_videos": len(video_records),
        "frames_per_video_planned": per_record_frame_budget,
        "reserved_for_video_tokens": reserved_for_videos,
        "stills_report": prepared_stills.report,
    }
    return PreparedBundleResult(
        image_records=prepared_still_records,
        video_records=prepared_video_records,
        per_record_frame_budget=per_record_frame_budget,
        report=report,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit DICOM-derived or existing images into a vLLM context budget.")
    parser.add_argument("input_path", help="DICOM file/directory or image file/directory")
    parser.add_argument("--output-dir",
                        default=str(Path.cwd() / "out" / "image_context_budget"))
    parser.add_argument("--input-type", choices=["auto", "dicom", "images"], default="auto")
    parser.add_argument("--max-context-tokens", type=int, default=DEFAULT_MAX_CONTEXT_TOKENS)
    parser.add_argument("--reserved-text-tokens", type=int, default=DEFAULT_RESERVED_TEXT_TOKENS)
    parser.add_argument("--reserved-output-tokens", type=int, default=DEFAULT_RESERVED_OUTPUT_TOKENS)
    parser.add_argument("--safety-margin-tokens", type=int, default=DEFAULT_SAFETY_MARGIN_TOKENS)
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument("--overflow-policy", choices=["resize_then_sample", "resize_only", "sample_only"], default="resize_then_sample")
    args = parser.parse_args()

    images, metadata = load_images_or_dicom(
        args.input_path,
        input_type=args.input_type,
        max_frames=args.max_frames,
    )
    prepared = prepare_images_for_context(
        images,
        max_context_tokens=args.max_context_tokens,
        reserved_text_tokens=args.reserved_text_tokens,
        reserved_output_tokens=args.reserved_output_tokens,
        safety_margin_tokens=args.safety_margin_tokens,
        overflow_policy=args.overflow_policy,
    )

    output_dir = Path(args.output_dir)
    save_debug_outputs(prepared.images, metadata | {"context_budget_report": prepared.report}, output_dir, prefix="prepared")
    with open(output_dir / "context_budget_report.json", "w", encoding="utf-8") as handle:
        json.dump(prepared.report, handle, indent=2, ensure_ascii=False)
    print(json.dumps(prepared.report, indent=2, ensure_ascii=False))
    print(f"Saved prepared images and report to {output_dir}")


if __name__ == "__main__":
    main()
