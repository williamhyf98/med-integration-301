"""Export SVS/NDPI whole-slide image previews and metadata.

SVS and NDPI are whole-slide pathology image formats. They are usually very
large multi-resolution pyramid images, so this adapter exports safe preview
images and structured metadata instead of loading the full-resolution slide into
memory.

Provenance
~~~~~~~~~~
本模块由同事提供（原路径 ``svs-ndpi/wsi_adapter.py``），按 :mod:`backend.parsers.dicom`
的组织约定挪入 :mod:`backend.parsers.wsi` 子包，供上层门面
:mod:`backend.parsers.wsi_parser` 消费。核心 API :func:`export_wsi_images` 签名
不变，保持与同事版本一致；对外可稳定引用。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Iterable

try:
    import openslide
    from openslide import OpenSlide
    from PIL import Image
except ImportError as exc:  # pragma: no cover - handled at runtime
    openslide = None
    OpenSlide = None
    Image = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


WSI_SUFFIXES = {".svs", ".ndpi"}
DEFAULT_METADATA_NAME = "metadata.json"


def export_wsi_images(
    wsi_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str],
    *,
    source_root: str | os.PathLike[str] | None = None,
    thumbnail_max_size: int = 2048,
    level_thumbnail_max_size: int = 1024,
    export_level_thumbnails: bool = True,
    export_original_levels: bool = False,
    original_level_mode: str = "auto",
    max_single_level_pixels: int = 50_000_000,
    tile_size: int = 4096,
    export_associated_images: bool = True,
    metadata_name: str = DEFAULT_METADATA_NAME,
) -> dict[str, Any]:
    """Export WSI previews and metadata while mirroring input directories."""

    _require_openslide()
    paths = _collect_wsi_paths(wsi_input)
    if not paths:
        raise FileNotFoundError(f"No .svs or .ndpi files found in: {wsi_input}")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    root = Path(source_root).resolve(strict=False) if source_root is not None else _source_tree_root(wsi_input)

    records: list[dict[str, Any]] = []
    records_by_dir: dict[Path, list[dict[str, Any]]] = {}
    errors: list[dict[str, str]] = []

    for index, path in enumerate(paths):
        relative_parent = _relative_parent_for_output(path, root)
        slide_dir = out / relative_parent / _safe_slide_dir_name(path)
        image_dir = slide_dir / "Image"
        original_dir = slide_dir / "Levels"
        associated_dir = slide_dir / "Associated"
        try:
            record = _export_single_wsi(
                path,
                image_dir=image_dir,
                original_dir=original_dir,
                associated_dir=associated_dir,
                thumbnail_max_size=thumbnail_max_size,
                level_thumbnail_max_size=level_thumbnail_max_size,
                export_level_thumbnails=export_level_thumbnails,
                export_original_levels=export_original_levels,
                original_level_mode=original_level_mode,
                max_single_level_pixels=max_single_level_pixels,
                tile_size=tile_size,
                export_associated_images=export_associated_images,
            )
            record.update(
                {
                    "slide_index": index,
                    "source_path": str(path),
                    "relative_source_dir": str(relative_parent),
                    "output_dir": str(slide_dir),
                }
            )
            records.append(record)
            records_by_dir.setdefault(slide_dir, []).append(record)
        except Exception as exc:  # noqa: BLE001
            errors.append({"source_path": str(path), "error": f"{type(exc).__name__}: {exc}"})

    slide_metadata_outputs: dict[str, dict[str, Any]] = {}
    for slide_dir, rows in records_by_dir.items():
        payload = {
            "kind": "whole_slide_image",
            "directory": str(slide_dir),
            "num_slides": len(rows),
            "slides": rows,
        }
        metadata_path = slide_dir / metadata_name
        _write_json(metadata_path, payload)
        slide_metadata_outputs[str(slide_dir)] = {
            "metadata_path": str(metadata_path),
            "num_slides": len(rows),
        }

    manifest = {
        "input": _input_summary(wsi_input),
        "source_root": str(root),
        "output_dir": str(out),
        "layout": "mirror_tree",
        "supported_suffixes": sorted(WSI_SUFFIXES),
        "num_input_slides": len(paths),
        "num_output_slides": len(records),
        "thumbnail_max_size": thumbnail_max_size,
        "level_thumbnail_max_size": level_thumbnail_max_size,
        "export_level_thumbnails": export_level_thumbnails,
        "export_original_levels": export_original_levels,
        "original_level_mode": original_level_mode,
        "max_single_level_pixels": max_single_level_pixels,
        "tile_size": tile_size,
        "export_associated_images": export_associated_images,
        "slide_metadata_outputs": slide_metadata_outputs,
        "records": records,
        "errors": errors,
        "notes": [
            "SVS/NDPI are whole-slide pathology images with multi-resolution pyramid levels.",
            "The full-resolution image is not loaded into memory; previews are generated from OpenSlide.",
            "When original levels are exported, large levels are tiled to preserve original pixels without loading the full level into memory.",
            "Output directories mirror the input directory tree below source_root.",
        ],
    }
    manifest_path = out / metadata_name
    _write_json(manifest_path, manifest)
    manifest["metadata_path"] = str(manifest_path)
    return manifest


def _export_single_wsi(
    path: Path,
    *,
    image_dir: Path,
    original_dir: Path,
    associated_dir: Path,
    thumbnail_max_size: int,
    level_thumbnail_max_size: int,
    export_level_thumbnails: bool,
    export_original_levels: bool,
    original_level_mode: str,
    max_single_level_pixels: int,
    tile_size: int,
    export_associated_images: bool,
) -> dict[str, Any]:
    slide = OpenSlide(str(path))
    try:
        image_dir.mkdir(parents=True, exist_ok=True)
        thumbnail_path = image_dir / f"{_safe_stem(path)}_thumbnail.png"
        thumbnail = slide.get_thumbnail((thumbnail_max_size, thumbnail_max_size)).convert("RGB")
        thumbnail.save(thumbnail_path)

        level_records: list[dict[str, Any]] = []
        for level, dimensions in enumerate(slide.level_dimensions):
            downsample = float(slide.level_downsamples[level])
            level_record: dict[str, Any] = {
                "level": level,
                "width": int(dimensions[0]),
                "height": int(dimensions[1]),
                "downsample": downsample,
            }
            if export_level_thumbnails:
                level_path = image_dir / f"{_safe_stem(path)}_level{level}.png"
                level_image = _read_level_preview(slide, level, level_thumbnail_max_size)
                level_image.save(level_path)
                level_record["preview_path"] = str(level_path)
                level_record["preview_size"] = list(level_image.size)
            if export_original_levels:
                level_record["original_export"] = _export_original_level(
                    slide,
                    level,
                    original_dir=original_dir,
                    slide_stem=_safe_stem(path),
                    mode=original_level_mode,
                    max_single_level_pixels=max_single_level_pixels,
                    tile_size=tile_size,
                )
            level_records.append(level_record)

        associated_records: list[dict[str, Any]] = []
        if export_associated_images:
            for name, image in slide.associated_images.items():
                associated_dir.mkdir(parents=True, exist_ok=True)
                associated_path = associated_dir / f"{_safe_filename(name)}.png"
                exported = image.convert("RGB")
                exported.save(associated_path)
                associated_records.append(
                    {
                        "name": name,
                        "path": str(associated_path),
                        "width": exported.size[0],
                        "height": exported.size[1],
                    }
                )

        return {
            "format": _detect_format(path),
            "file_size_bytes": path.stat().st_size,
            "level_count": int(slide.level_count),
            "dimensions": [int(slide.dimensions[0]), int(slide.dimensions[1])],
            "thumbnail_path": str(thumbnail_path),
            "thumbnail_size": list(thumbnail.size),
            "levels": level_records,
            "associated_images": associated_records,
            "properties": _public_properties(slide.properties),
        }
    finally:
        slide.close()


def _read_level_preview(slide: Any, level: int, max_size: int) -> Any:
    width, height = slide.level_dimensions[level]
    if width <= max_size and height <= max_size:
        return slide.read_region((0, 0), level, (width, height)).convert("RGB")

    scale = min(max_size / width, max_size / height)
    preview_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    # get_thumbnail lets OpenSlide choose an efficient pyramid level and avoids
    # loading the full-resolution slide into memory.
    return slide.get_thumbnail(preview_size).convert("RGB")


def _export_original_level(
    slide: Any,
    level: int,
    *,
    original_dir: Path,
    slide_stem: str,
    mode: str,
    max_single_level_pixels: int,
    tile_size: int,
) -> dict[str, Any]:
    width, height = slide.level_dimensions[level]
    pixel_count = int(width) * int(height)
    normalized_mode = mode.lower()
    if normalized_mode not in {"auto", "single", "tiles"}:
        raise ValueError(f"Unsupported original level export mode: {mode}")

    if normalized_mode == "auto":
        normalized_mode = "single" if pixel_count <= max_single_level_pixels else "tiles"

    level_dir = original_dir / f"level{level}"
    level_dir.mkdir(parents=True, exist_ok=True)

    if normalized_mode == "single":
        output_path = level_dir / f"{slide_stem}_level{level}_full.png"
        image = slide.read_region((0, 0), level, (width, height)).convert("RGB")
        image.save(output_path)
        return {
            "mode": "single",
            "path": str(output_path),
            "width": int(width),
            "height": int(height),
            "pixel_count": pixel_count,
        }

    tile_records: list[dict[str, Any]] = []
    for y in range(0, height, tile_size):
        tile_h = min(tile_size, height - y)
        for x in range(0, width, tile_size):
            tile_w = min(tile_size, width - x)
            output_path = level_dir / f"{slide_stem}_level{level}_x{x}_y{y}_w{tile_w}_h{tile_h}.png"
            location_level0 = _level_location_to_level0(slide, level, x, y)
            tile = slide.read_region(location_level0, level, (tile_w, tile_h)).convert("RGB")
            tile.save(output_path)
            tile_records.append(
                {
                    "path": str(output_path),
                    "x": int(x),
                    "y": int(y),
                    "width": int(tile_w),
                    "height": int(tile_h),
                    "level0_x": int(location_level0[0]),
                    "level0_y": int(location_level0[1]),
                }
            )

    return {
        "mode": "tiles",
        "directory": str(level_dir),
        "width": int(width),
        "height": int(height),
        "pixel_count": pixel_count,
        "tile_size": int(tile_size),
        "num_tiles": len(tile_records),
        "tiles": tile_records,
    }


def _level_location_to_level0(slide: Any, level: int, x: int, y: int) -> tuple[int, int]:
    downsample = float(slide.level_downsamples[level])
    return int(round(x * downsample)), int(round(y * downsample))


def _require_openslide() -> None:
    if _IMPORT_ERROR is not None or openslide is None:
        raise ImportError(
            "OpenSlide is required. Install in the active environment with: "
            "pip install openslide-python openslide-bin"
        ) from _IMPORT_ERROR


def _collect_wsi_paths(wsi_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> list[Path]:
    if isinstance(wsi_input, (str, os.PathLike)):
        root = Path(wsi_input)
        if root.is_file() and root.suffix.lower() in WSI_SUFFIXES:
            return [root]
        if root.is_dir():
            return sorted(path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in WSI_SUFFIXES)
        return []
    return sorted(Path(path) for path in wsi_input if Path(path).is_file() and Path(path).suffix.lower() in WSI_SUFFIXES)


def _source_tree_root(wsi_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> Path:
    if isinstance(wsi_input, (str, os.PathLike)):
        root = Path(wsi_input).resolve(strict=False)
        return root if root.is_dir() else root.parent
    paths = [Path(path).resolve(strict=False) for path in wsi_input]
    if not paths:
        return Path.cwd()
    return Path(os.path.commonpath([str(path.parent) for path in paths]))


def _relative_parent_for_output(source_path: Path, source_root: Path) -> Path:
    source_parent = source_path.resolve(strict=False).parent
    try:
        return source_parent.relative_to(source_root.resolve(strict=False))
    except ValueError:
        return Path()


def _detect_format(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".svs":
        return "Aperio SVS whole-slide image"
    if suffix == ".ndpi":
        return "Hamamatsu NDPI whole-slide image"
    return f"{suffix.removeprefix('.').upper()} whole-slide image"


def _public_properties(properties: Any) -> dict[str, str]:
    return {str(key): str(value) for key, value in sorted(dict(properties).items())}


def _safe_stem(path: Path) -> str:
    return _safe_filename(path.stem)


def _safe_slide_dir_name(path: Path) -> str:
    suffix = path.suffix.lower().removeprefix(".")
    return _safe_filename(f"{path.stem}_{suffix}")


def _safe_filename(name: str) -> str:
    safe = "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in name)
    return safe or "wsi"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)


def _input_summary(wsi_input: object) -> object:
    if isinstance(wsi_input, (str, os.PathLike)):
        return str(wsi_input)
    return [str(path) for path in wsi_input]


def main() -> None:
    parser = argparse.ArgumentParser(description="Export SVS/NDPI whole-slide previews and metadata.")
    parser.add_argument("wsi_input", help="SVS/NDPI file or directory")
    parser.add_argument("--output-dir", required=True, help="Directory for mirrored WSI outputs")
    parser.add_argument("--source-root", default=None, help="Root used to mirror relative input paths")
    parser.add_argument("--thumbnail-max-size", type=int, default=2048, help="Max width/height for main thumbnail")
    parser.add_argument("--level-thumbnail-max-size", type=int, default=1024, help="Max width/height for level previews")
    parser.add_argument("--no-level-thumbnails", action="store_true", help="Only write level metadata, not level previews")
    parser.add_argument("--export-original-levels", action="store_true", help="Export each pyramid level at original resolution")
    parser.add_argument(
        "--original-level-mode",
        default="auto",
        choices=["auto", "single", "tiles"],
        help="How to export original levels: auto chooses single for small levels and tiles for large levels",
    )
    parser.add_argument(
        "--max-single-level-pixels",
        type=int,
        default=50_000_000,
        help="Max pixels for saving an original level as one PNG in auto mode",
    )
    parser.add_argument("--tile-size", type=int, default=4096, help="Tile size for original level tiled export")
    parser.add_argument("--no-associated-images", action="store_true", help="Skip label/macro/associated images")
    parser.add_argument("--metadata-name", default=DEFAULT_METADATA_NAME, help="Manifest/metadata JSON filename")
    args = parser.parse_args()

    manifest = export_wsi_images(
        args.wsi_input,
        args.output_dir,
        source_root=args.source_root,
        thumbnail_max_size=args.thumbnail_max_size,
        level_thumbnail_max_size=args.level_thumbnail_max_size,
        export_level_thumbnails=not args.no_level_thumbnails,
        export_original_levels=args.export_original_levels,
        original_level_mode=args.original_level_mode,
        max_single_level_pixels=args.max_single_level_pixels,
        tile_size=args.tile_size,
        export_associated_images=not args.no_associated_images,
        metadata_name=args.metadata_name,
    )
    print(json.dumps({key: value for key, value in manifest.items() if key != "records"}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
