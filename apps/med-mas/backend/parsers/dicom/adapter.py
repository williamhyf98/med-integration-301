"""DICOM input adapter for image-model inference.

The main entry point is ``dicom_to_pil_images``. It accepts a single DICOM file,
a DICOM series directory, or a list of DICOM files, and returns display-ready
``PIL.Image`` objects plus de-identified metadata.

This module is intentionally small and framework-free so it can be dropped into
an existing model service whose current input is already ``PIL.Image``.
"""

from __future__ import annotations

import json
import math
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Literal, NamedTuple

try:
    import numpy as np
    import pydicom
    from PIL import Image, ImageDraw
    from pydicom.dataset import Dataset, FileDataset
except ImportError as error:
    raise ImportError(
        "dicom_adapter.py requires numpy, pydicom, and Pillow. Install them with: "
        "pip install numpy pydicom Pillow"
    ) from error

try:  # pydicom >= 3
    from pydicom.pixels import apply_color_lut, apply_modality_lut, apply_voi_lut, convert_color_space
except ImportError:  # pydicom 2.x
    from pydicom.pixel_data_handlers.util import (  # type: ignore[no-redef]
        apply_color_lut,
        apply_modality_lut,
        apply_voi_lut,
        convert_color_space,
    )


WindowSpec = tuple[str, float | None, float | None]
WindowPolicy = Literal["auto", "dicom", "ct_multi", "none"]
ExportLayout = Literal["flat", "modality_tree", "mirror_tree"]


CT_WINDOW_PRESETS: dict[str, tuple[float, float]] = {
    "lung": (-600.0, 1500.0),
    "mediastinum": (40.0, 400.0),
    "soft_tissue": (50.0, 400.0),
    "abdomen": (50.0, 400.0),
    "brain": (40.0, 80.0),
    "bone": (400.0, 1800.0),
}


PHI_KEYWORDS: set[str] = {
    "PatientName",
    "PatientID",
    "PatientBirthDate",
    "PatientBirthTime",
    "PatientAddress",
    "OtherPatientIDs",
    "OtherPatientNames",
    "PatientTelephoneNumbers",
    "ReferringPhysicianName",
    "PerformingPhysicianName",
    "OperatorsName",
    "InstitutionName",
    "InstitutionAddress",
    "AccessionNumber",
}


SAFE_METADATA_KEYWORDS: tuple[str, ...] = (
    "SOPClassUID",
    "SOPInstanceUID",
    "StudyInstanceUID",
    "SeriesInstanceUID",
    "FrameOfReferenceUID",
    "Modality",
    "BodyPartExamined",
    "StudyDescription",
    "SeriesDescription",
    "ProtocolName",
    "Manufacturer",
    "ManufacturerModelName",
    "Rows",
    "Columns",
    "NumberOfFrames",
    "SamplesPerPixel",
    "PhotometricInterpretation",
    "BitsAllocated",
    "BitsStored",
    "HighBit",
    "PixelRepresentation",
    "PixelSpacing",
    "ImagerPixelSpacing",
    "SliceThickness",
    "SpacingBetweenSlices",
    "ImageOrientationPatient",
    "ImagePositionPatient",
    "InstanceNumber",
    "SeriesNumber",
    "WindowCenter",
    "WindowWidth",
    "VOILUTFunction",
    "RescaleIntercept",
    "RescaleSlope",
    "RescaleType",
    "TransferSyntaxUID",
    "NumberOfWaveformChannels",
    "NumberOfWaveformSamples",
    "SamplingFrequency",
    "WaveformBitsAllocated",
    "WaveformSampleInterpretation",
)


class DicomAdapterError(RuntimeError):
    """Raised when a DICOM cannot be converted into model input images."""


class DicomImageRecord(NamedTuple):
    """One generated image and its provenance."""

    image: Image.Image
    source_path: str
    frame_index: int | None
    window_name: str


def dicom_to_pil_images(
    dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    *,
    window_policy: WindowPolicy = "auto",
    custom_windows: Iterable[WindowSpec] | None = None,
    output_mode: Literal["L", "RGB"] = "L",
    max_frames: int | None = None,
    include_pixel_stats: bool = True,
    force: bool = False,
) -> tuple[list[Image.Image], dict[str, Any]]:
    """Convert DICOM input into one or more PIL images and de-identified metadata.

    Args:
        dicom_input: A DICOM file, a directory containing a DICOM series, or an
            iterable of DICOM file paths.
        window_policy: How to select display windows.
            ``auto`` uses DICOM VOI when present and CT body-part presets when helpful.
            ``dicom`` only uses DICOM VOI/min-max.
            ``ct_multi`` emits multiple common CT windows when modality is CT.
            ``none`` skips VOI/windowing and min-max normalizes.
        custom_windows: Optional explicit windows as ``(name, center, width)``.
            Use ``(name, None, None)`` for min-max normalization.
        output_mode: ``L`` for grayscale model inputs or ``RGB``.
        max_frames: Optional cap for very large multi-frame objects/series.
        include_pixel_stats: Include per-output min/max/shape summaries in metadata.
        force: Pass ``force=True`` to pydicom for non-conformant files.

    Returns:
        A tuple ``(images, metadata)`` where ``images`` is a list of PIL.Image
        objects and ``metadata`` is JSON-serialisable.
    """

    paths = _collect_dicom_paths(dicom_input)
    if not paths:
        raise DicomAdapterError(f"No DICOM files found in: {dicom_input}")

    datasets = [_read_dicom(path, force=force) for path in paths]
    series_groups = _group_by_series(paths, datasets)

    records: list[DicomImageRecord] = []
    generated_meta: list[dict[str, Any]] = []
    frames_seen = 0

    for series_uid, items in series_groups.items():
        sorted_items = _sort_series_items(items)
        for path, ds in sorted_items:
            file_records, file_meta = _convert_dataset_to_records(
                ds,
                path,
                window_policy=window_policy,
                custom_windows=custom_windows,
                output_mode=output_mode,
                remaining_frames=None if max_frames is None else max_frames - frames_seen,
                include_pixel_stats=include_pixel_stats,
            )
            records.extend(file_records)
            generated_meta.extend(file_meta)
            frames_seen = len(records)
            if max_frames is not None and frames_seen >= max_frames:
                break
        if max_frames is not None and frames_seen >= max_frames:
            break

    images = [record.image for record in records]
    metadata = {
        "input": _input_summary(dicom_input),
        "num_input_files": len(paths),
        "num_series": len(series_groups),
        "num_output_images": len(images),
        "series": [_series_summary(series_uid, items) for series_uid, items in series_groups.items()],
        "outputs": generated_meta,
        "notes": [
            "Metadata is de-identified by only exporting a safe allowlist of DICOM keywords.",
            "If pixel decoding fails for compressed DICOM, install pylibjpeg plugins or python-gdcm.",
        ],
    }
    return images, metadata


def save_debug_outputs(
    images: list[Image.Image],
    metadata: dict[str, Any],
    output_dir: str | os.PathLike[str],
    *,
    prefix: str = "dicom",
) -> None:
    """Save generated images and metadata for manual inspection."""

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for index, image in enumerate(images):
        image.save(out / f"{prefix}_{index:04d}.png")
    with open(out / f"{prefix}_metadata.json", "w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2, ensure_ascii=False)


def export_dicom_images_jsonl(
    dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str],
    *,
    window_policy: WindowPolicy = "auto",
    custom_windows: Iterable[WindowSpec] | None = None,
    output_mode: Literal["L", "RGB"] = "RGB",
    max_frames: int | None = 5000,
    include_pixel_stats: bool = True,
    force: bool = False,
    image_prefix: str = "dicom",
    image_format: Literal["PNG", "JPEG"] = "PNG",
    jsonl_name: str = "metadata.jsonl",
    layout: ExportLayout = "mirror_tree",
    metadata_name: str = "metadata.json",
) -> dict[str, Any]:
    """Export DICOM-derived images and metadata for downstream model pipelines.

    This is the file-oriented adapter for downstream model pipelines. It accepts
    a single DICOM file, a directory, or an iterable of paths.

    ``layout="flat"`` writes all images to ``output_dir/images`` and writes one
    JSONL row per image to ``metadata.jsonl``.

    ``layout="modality_tree"`` writes images under modality folders such as
    ``X-ray`` and ``ultrasound`` while preserving the source path below that
    folder. Each modality folder gets its own ``metadata.json`` file.

    ``layout="mirror_tree"`` mirrors the input directory tree under
    ``output_dir``. Each source directory gets an ``Image`` folder with
    converted frames and metadata; multi-frame DICOMs also get a sibling
    ``video`` folder with MP4 exports and video metadata.
    """

    if layout == "mirror_tree":
        return _export_dicom_mirror_tree(
            dicom_input,
            output_dir,
            window_policy=window_policy,
            custom_windows=custom_windows,
            output_mode=output_mode,
            max_frames=max_frames,
            include_pixel_stats=include_pixel_stats,
            force=force,
            image_format=image_format,
            metadata_name=metadata_name,
        )

    images, metadata = dicom_to_pil_images(
        dicom_input,
        window_policy=window_policy,
        custom_windows=custom_windows,
        output_mode=output_mode,
        max_frames=max_frames,
        include_pixel_stats=include_pixel_stats,
        force=force,
    )

    out = Path(output_dir)
    suffix = ".jpg" if image_format == "JPEG" else ".png"
    image_rows: list[dict[str, Any]] = []
    modality_outputs: dict[str, dict[str, Any]] = {}

    if layout == "flat":
        image_dir = out / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        jsonl_path = out / jsonl_name

        with open(jsonl_path, "w", encoding="utf-8") as handle:
            for index, (image, item) in enumerate(zip(images, metadata["outputs"])):
                image_path = image_dir / f"{image_prefix}_{index:06d}{suffix}"
                row = _save_exported_image_row(
                    image,
                    item,
                    image_path,
                    image_index=index,
                    image_format=image_format,
                )
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                image_rows.append(row)
    elif layout == "modality_tree":
        source_root = _source_tree_root(dicom_input)
        rows_by_modality: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for index, (image, item) in enumerate(zip(images, metadata["outputs"])):
            source_path = Path(str(item.get("source_path") or f"image_{index}"))
            category = _modality_category(item.get("metadata", {}))
            relative_parent = _relative_parent_for_output(source_path, source_root)
            base_name = source_path.stem or image_prefix
            frame = item.get("frame_index")
            window_name = _safe_filename(str((item.get("window") or {}).get("name") or "image"))
            frame_part = f"_frame{int(frame):04d}" if frame is not None else ""
            image_name = f"{base_name}{frame_part}_{window_name}{suffix}"
            image_path = out / category / relative_parent / image_name

            row = _save_exported_image_row(
                image,
                item,
                image_path,
                image_index=index,
                image_format=image_format,
                modality_category=category,
            )
            rows_by_modality[category].append(row)
            image_rows.append(row)

        for category, rows in rows_by_modality.items():
            metadata_path = out / category / metadata_name
            metadata_path.parent.mkdir(parents=True, exist_ok=True)
            category_payload = {
                "modality_category": category,
                "num_images": len(rows),
                "images": rows,
            }
            with open(metadata_path, "w", encoding="utf-8") as handle:
                json.dump(category_payload, handle, indent=2, ensure_ascii=False)
            modality_outputs[category] = {
                "metadata_path": str(metadata_path),
                "num_images": len(rows),
            }
    else:
        raise ValueError(f"Unsupported export layout: {layout}")

    manifest = {
        "input": metadata["input"],
        "output_dir": str(out),
        "layout": layout,
        "num_input_files": metadata["num_input_files"],
        "num_series": metadata["num_series"],
        "num_output_images": len(image_rows),
        "image_format": image_format,
        "modality_outputs": modality_outputs,
        "series": metadata["series"],
        "notes": metadata["notes"],
    }
    if layout == "flat":
        manifest["image_dir"] = str(image_dir)
        manifest["jsonl_path"] = str(jsonl_path)
    with open(out / "manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)

    return manifest


def _export_dicom_mirror_tree(
    dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str],
    *,
    window_policy: WindowPolicy,
    custom_windows: Iterable[WindowSpec] | None,
    output_mode: Literal["L", "RGB"],
    max_frames: int | None,
    include_pixel_stats: bool,
    force: bool,
    image_format: Literal["PNG", "JPEG"],
    metadata_name: str,
) -> dict[str, Any]:
    out = Path(output_dir)
    paths = _collect_dicom_paths(dicom_input)
    if not paths:
        raise DicomAdapterError(f"No DICOM files found in: {dicom_input}")

    source_root = _source_tree_root(dicom_input)
    suffix = ".jpg" if image_format == "JPEG" else ".png"
    image_rows_by_dir: dict[Path, list[dict[str, Any]]] = defaultdict(list)
    video_rows_by_dir: dict[Path, list[dict[str, Any]]] = defaultdict(list)
    errors: list[dict[str, str]] = []
    image_count = 0
    video_count = 0
    outputs_seen = 0
    series_groups: dict[str, list[tuple[Path, FileDataset]]] = defaultdict(list)

    for path in paths:
        if max_frames is not None and outputs_seen >= max_frames:
            break

        try:
            ds = _read_dicom(path, force=force)
        except DicomAdapterError as exc:
            errors.append({"path": str(path), "error": f"read: {exc}"})
            continue

        series_uid = str(getattr(ds, "SeriesInstanceUID", "NO_SERIES_UID"))
        series_groups[series_uid].append((path, ds))
        remaining = None if max_frames is None else max(0, max_frames - outputs_seen)

        try:
            records, meta_items = _convert_dataset_to_records(
                ds,
                path,
                window_policy=window_policy,
                custom_windows=custom_windows,
                output_mode=output_mode,
                remaining_frames=remaining,
                include_pixel_stats=include_pixel_stats,
            )
        except DicomAdapterError as exc:
            errors.append({"path": str(path), "error": f"decode: {exc}"})
            continue

        relative_parent = _relative_parent_for_output(path, source_root)
        target_parent = out / relative_parent
        image_dir = target_parent / "Image"
        base_name = _safe_filename(path.stem)
        file_rows: list[dict[str, Any]] = []

        for record, item in zip(records, meta_items):
            image_path = image_dir / _mirror_image_filename(base_name, item, suffix)
            row = _save_exported_image_row(
                record.image,
                item,
                image_path,
                image_index=image_count,
                image_format=image_format,
                modality_category=_modality_category(item.get("metadata", {})),
            )
            row["relative_source_dir"] = str(relative_parent)
            image_rows_by_dir[image_dir].append(row)
            file_rows.append(row)
            image_count += 1
            outputs_seen += 1

        if _dataset_num_frames(ds) > 1 and records:
            try:
                video_dir = target_parent / "video"
                video_dir.mkdir(parents=True, exist_ok=True)
                video_path = video_dir / f"{base_name}.mp4"
                video_records = _records_for_video(records)
                _write_records_as_mp4(video_records, ds, video_path)
                video_row = {
                    "video_path": str(video_path),
                    "video_index": video_count,
                    "source_path": str(path),
                    "relative_source_dir": str(relative_parent),
                    "num_frames": len(video_records),
                    "fps": _dicom_video_fps(ds),
                    "metadata": _safe_metadata(ds),
                    "image_metadata_path": str(image_dir / metadata_name),
                }
                video_rows_by_dir[video_dir].append(video_row)
                video_count += 1
            except Exception as exc:  # noqa: BLE001
                errors.append({"path": str(path), "error": f"video: {exc}"})

    image_metadata_outputs: dict[str, dict[str, Any]] = {}
    for image_dir, rows in image_rows_by_dir.items():
        payload = {
            "kind": "image",
            "directory": str(image_dir),
            "num_images": len(rows),
            "images": rows,
        }
        metadata_path = image_dir / metadata_name
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        image_metadata_outputs[str(image_dir)] = {
            "metadata_path": str(metadata_path),
            "num_images": len(rows),
        }

    video_metadata_outputs: dict[str, dict[str, Any]] = {}
    for video_dir, rows in video_rows_by_dir.items():
        payload = {
            "kind": "video",
            "directory": str(video_dir),
            "num_videos": len(rows),
            "videos": rows,
        }
        metadata_path = video_dir / metadata_name
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        video_metadata_outputs[str(video_dir)] = {
            "metadata_path": str(metadata_path),
            "num_videos": len(rows),
        }

    manifest = {
        "input": _input_summary(dicom_input),
        "source_root": str(source_root),
        "output_dir": str(out),
        "layout": "mirror_tree",
        "num_input_files": len(paths),
        "num_series": len(series_groups),
        "num_output_images": image_count,
        "num_output_videos": video_count,
        "image_format": image_format,
        "image_metadata_outputs": image_metadata_outputs,
        "video_metadata_outputs": video_metadata_outputs,
        "series": [_series_summary(series_uid, items) for series_uid, items in series_groups.items()],
        "errors": errors,
        "notes": [
            "Output directories mirror the input directory tree below source_root.",
            "Each mirrored source directory stores converted frames under Image/metadata.json.",
            "Multi-frame DICOMs also get MP4 exports under video/metadata.json.",
            "Metadata is de-identified by only exporting a safe allowlist of DICOM keywords.",
        ],
    }
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
    return manifest


def _save_exported_image_row(
    image: Image.Image,
    item: dict[str, Any],
    image_path: Path,
    *,
    image_index: int,
    image_format: Literal["PNG", "JPEG"],
    modality_category: str | None = None,
) -> dict[str, Any]:
    image_path.parent.mkdir(parents=True, exist_ok=True)
    save_image = image
    if image_format == "JPEG" and save_image.mode != "RGB":
        save_image = save_image.convert("RGB")
    save_image.save(image_path, format=image_format)

    row = {
        "image_path": str(image_path),
        "image_index": image_index,
        "source_path": item.get("source_path"),
        "frame_index": item.get("frame_index"),
        "window": item.get("window"),
        "pil_mode": item.get("pil_mode"),
        "size": item.get("size"),
        "metadata": item.get("metadata", {}),
    }
    if modality_category is not None:
        row["modality_category"] = modality_category
    if "waveform_metadata" in item:
        row["waveform_metadata"] = item["waveform_metadata"]
    if "pixel_stats" in item:
        row["pixel_stats"] = item["pixel_stats"]
    return row


def _source_tree_root(dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> Path:
    if isinstance(dicom_input, (str, os.PathLike)):
        root = Path(dicom_input).resolve(strict=False)
        return root if root.is_dir() else root.parent

    paths = [Path(path).resolve(strict=False) for path in dicom_input]
    if not paths:
        return Path.cwd()
    parents = [str(path.parent) for path in paths]
    return Path(os.path.commonpath(parents))


def _relative_parent_for_output(source_path: Path, source_root: Path) -> Path:
    source_parent = source_path.resolve(strict=False).parent
    try:
        return source_parent.relative_to(source_root.resolve(strict=False))
    except ValueError:
        return Path()


def _mirror_image_filename(base_name: str, item: dict[str, Any], suffix: str) -> str:
    frame = item.get("frame_index")
    window_name = _safe_filename(str((item.get("window") or {}).get("name") or "image"))
    frame_part = f"_frame{int(frame):04d}" if frame is not None else ""
    return f"{base_name}{frame_part}_{window_name}{suffix}"


def _dataset_num_frames(ds: Dataset) -> int:
    try:
        return int(getattr(ds, "NumberOfFrames", 1) or 1)
    except (TypeError, ValueError):
        return 1


def _records_for_video(records: list[DicomImageRecord]) -> list[DicomImageRecord]:
    """Pick one display window per frame so MP4s do not duplicate CT presets."""

    if not records:
        return []
    first_window = records[0].window_name
    picked = [record for record in records if record.window_name == first_window]
    return picked or records


def _write_records_as_mp4(records: list[DicomImageRecord], ds: Dataset, video_path: Path) -> None:
    from backend.parsers.dicom.ultrasound import write_cine_mp4  # local import avoids hard PyAV dependency for image-only use

    frames = [np.asarray(record.image.convert("RGB"), dtype=np.uint8) for record in records]
    write_cine_mp4(frames, fps=_dicom_video_fps(ds), out_path=video_path)


def _dicom_video_fps(ds: Dataset) -> float:
    rd = getattr(ds, "RecommendedDisplayFrameRate", None)
    if rd:
        try:
            fps = float(rd)
            if fps > 0:
                return fps
        except (TypeError, ValueError):
            pass

    frame_time = getattr(ds, "FrameTime", None)
    if frame_time:
        try:
            frame_time_ms = float(frame_time)
            if frame_time_ms > 0:
                return 1000.0 / frame_time_ms
        except (TypeError, ValueError):
            pass

    frame_time_vector = getattr(ds, "FrameTimeVector", None)
    if frame_time_vector:
        try:
            values = [float(item) for item in frame_time_vector if float(item) > 0]
            if values:
                return 1000.0 / float(np.mean(values))
        except (TypeError, ValueError):
            pass

    return 25.0


def _modality_category(metadata: dict[str, Any]) -> str:
    modality = str(metadata.get("Modality") or "").upper()
    if modality == "US":
        return "ultrasound"
    if modality in {"CR", "DX", "DR", "RF", "XA"}:
        return "X-ray"
    if modality == "MG":
        return "mammography"
    if modality == "CT":
        return "CT"
    if modality in {"MR", "MRI"}:
        return "MRI"
    if modality in {"PT", "PET"}:
        return "PET"
    if modality == "NM":
        return "nuclear_medicine"
    if modality in {"ECG", "WAVEFORM"}:
        return "ECG"
    return _safe_filename(modality.lower()) if modality else "other"


def _safe_filename(value: str) -> str:
    safe = "".join(char if char.isalnum() or char in {"-", "_", "."} else "_" for char in value.strip())
    return safe.strip("._") or "item"


def dicom_to_multimodal_bundle(
    dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str],
    *,
    window_policy: WindowPolicy = "auto",
    output_mode: Literal["L", "RGB"] = "RGB",
    max_frames_per_non_us: int | None = None,
    us_export_video: bool = True,
    us_export_keyframe_grid: bool = False,
    us_export_adjacent_pairs: bool = False,
    us_grid_cols: int = 4,
    us_grid_rows: int = 4,
    us_adjacent_pair_direction: Literal["horizontal", "vertical"] = "horizontal",
    us_apply_deidentification: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """Route DICOMs by modality into image or video multimodal records.

    Ultrasound files are handed to ``ultrasound_adapter.process_us_dicom``
    which decides per-file whether the artefact is a still image (single-frame
    US, Doppler spectrum, M-mode) or cine-derived video records. By default,
    multi-frame US is video-first: cine clips are exported as MP4 for
    ``video_url`` input. Full 4x4 grids and adjacent frame-pair images are
    opt-in fallback/debug artefacts.

    Non-ultrasound files (CR, DX, CT, MR, waveform, ...) go through the
    existing ``dicom_to_pil_images`` pipeline and each generated PIL image is
    saved as its own PNG record.

    Returns a manifest dict with a ``records`` list where each record has a
    ``kind`` of ``"image"`` or ``"video"``, an ``output_path``, a semantic
    ``caption``, and mode-specific metadata.
    """

    from backend.parsers.dicom.ultrasound import (  # local import avoids a circular top-level dep
        USRecord,
        is_ultrasound,
        process_us_dicom,
    )

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    paths = _collect_dicom_paths(dicom_input)
    if not paths:
        raise DicomAdapterError(f"No DICOM files found in: {dicom_input}")

    us_records: list[USRecord] = []
    non_us_records: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    us_dir = out / "ultrasound"
    other_dir = out / "other"
    us_index = 0
    other_index = 0

    for path in paths:
        try:
            ds = _read_dicom(path, force=force)
        except DicomAdapterError as exc:
            errors.append({"path": str(path), "error": str(exc)})
            continue

        if is_ultrasound(ds):
            try:
                record = process_us_dicom(
                    ds,
                    path,
                    us_dir,
                    prefix=f"us_{us_index:03d}",
                    export_video=us_export_video,
                    export_keyframe_grid=us_export_keyframe_grid,
                    export_adjacent_pairs=us_export_adjacent_pairs,
                    keyframe_grid_cols=us_grid_cols,
                    keyframe_grid_rows=us_grid_rows,
                    adjacent_pair_direction=us_adjacent_pair_direction,
                    apply_deidentification=us_apply_deidentification,
                )
                us_records.append(record)
                us_index += 1
            except Exception as exc:  # noqa: BLE001
                errors.append({"path": str(path), "error": f"us_process: {exc}"})
            continue

        try:
            records, meta_items = _convert_dataset_to_records(
                ds,
                path,
                window_policy=window_policy,
                custom_windows=None,
                output_mode=output_mode,
                remaining_frames=max_frames_per_non_us,
                include_pixel_stats=False,
            )
        except DicomAdapterError as exc:
            errors.append({"path": str(path), "error": f"decode: {exc}"})
            continue

        other_dir.mkdir(parents=True, exist_ok=True)
        modality = _modality(ds) or "OTHER"
        for record, meta_item in zip(records, meta_items):
            filename = f"{modality.lower()}_{other_index:04d}.png"
            saved = other_dir / filename
            record.image.save(saved)
            non_us_records.append(
                {
                    "kind": "image",
                    "source_path": str(path),
                    "output_path": str(saved),
                    "caption": _caption_for_non_us(ds, record.window_name),
                    "modality": modality,
                    "frame_index": record.frame_index,
                    "window": record.window_name,
                    "metadata": meta_item.get("metadata", {}),
                }
            )
            other_index += 1

    manifest = {
        "num_inputs": len(paths),
        "num_us_records": len(us_records),
        "num_non_us_records": len(non_us_records),
        "num_us_cine_records": sum(1 for r in us_records if r.kind == "video"),
        "num_exported_videos": sum(1 for r in us_records if r.output_path and r.output_path.lower().endswith(".mp4")),
        "num_us_grid_images": sum(len(getattr(r, "keyframe_grid_paths", [])) for r in us_records),
        "num_us_adjacent_pair_images": sum(len(getattr(r, "adjacent_pair_paths", [])) for r in us_records),
        "num_images": len(non_us_records) + sum(1 for r in us_records if r.kind == "image"),
        "us_processing": {
            "export_video": us_export_video,
            "export_keyframe_grid": us_export_keyframe_grid,
            "export_adjacent_pairs": us_export_adjacent_pairs,
            "grid_cols": us_grid_cols,
            "grid_rows": us_grid_rows,
            "adjacent_pair_direction": us_adjacent_pair_direction,
            "apply_deidentification": us_apply_deidentification,
        },
        "errors": errors,
        "records": (
            [r.to_dict() for r in us_records] + non_us_records
        ),
    }
    with open(out / "multimodal_manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
    return manifest


def _caption_for_non_us(ds: Dataset, window_name: str) -> str:
    modality = _modality(ds) or "image"
    body = str(getattr(ds, "BodyPartExamined", "") or "").strip().lower()
    desc = str(getattr(ds, "SeriesDescription", "") or getattr(ds, "StudyDescription", "") or "").strip()
    parts = [f"{modality} image"]
    if body:
        parts.append(f"of the {body}")
    if desc:
        parts.append(f"({desc})")
    if window_name and window_name not in {"minmax", "waveform"}:
        parts.append(f"[{window_name} window]")
    return " ".join(parts) + "."


def _collect_dicom_paths(dicom_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> list[Path]:
    if isinstance(dicom_input, (str, os.PathLike)):
        root = Path(dicom_input)
        if root.is_file():
            return [root]
        if root.is_dir():
            candidates = [path for path in root.rglob("*") if path.is_file() and not path.name.startswith(".")]
            dicoms: list[Path] = []
            for candidate in candidates:
                if _looks_like_dicom(candidate):
                    dicoms.append(candidate)
            return sorted(dicoms)
        return []
    return [Path(path) for path in dicom_input if Path(path).is_file()]


def _looks_like_dicom(path: Path) -> bool:
    if path.suffix.lower() in {".dcm", ".dicom", ".ima"}:
        return True
    try:
        with open(path, "rb") as handle:
            handle.seek(128)
            return handle.read(4) == b"DICM"
    except OSError:
        return False


_JPEG_TRANSFER_SYNTAX_PREFIX = "1.2.840.10008.1.2.4."


def _transfer_syntax(ds: Dataset) -> str:
    fm = getattr(ds, "file_meta", None)
    if fm is None:
        return ""
    return str(getattr(fm, "TransferSyntaxUID", "") or "")


def _is_jpeg_transfer_syntax(ds: Dataset) -> bool:
    """Return True when pixel_array already decoded YCbCr → RGB via the JPEG codec.

    For 1.2.840.10008.1.2.4.* (JPEG-family) transfer syntaxes with a YBR
    ``PhotometricInterpretation``, ``ds.pixel_array`` returns RGB, so any
    subsequent ``convert_color_space`` call would double-convert and drive
    most pixels to black.
    """

    return _transfer_syntax(ds).startswith(_JPEG_TRANSFER_SYNTAX_PREFIX)


def _read_dicom(path: Path, *, force: bool) -> FileDataset:
    try:
        return pydicom.dcmread(str(path), force=force, defer_size="4 KB")
    except Exception as error:  # noqa: BLE001
        raise DicomAdapterError(f"Could not read DICOM file {path}: {error}") from error


def _group_by_series(paths: list[Path], datasets: list[FileDataset]) -> dict[str, list[tuple[Path, FileDataset]]]:
    groups: dict[str, list[tuple[Path, FileDataset]]] = defaultdict(list)
    for path, ds in zip(paths, datasets):
        series_uid = str(getattr(ds, "SeriesInstanceUID", "NO_SERIES_UID"))
        groups[series_uid].append((path, ds))
    return dict(groups)


def _sort_series_items(items: list[tuple[Path, FileDataset]]) -> list[tuple[Path, FileDataset]]:
    if len(items) <= 1:
        return items

    normal = _slice_normal(items[0][1])

    def sort_key(item: tuple[Path, FileDataset]) -> tuple[float, float, str]:
        path, ds = item
        ipp = getattr(ds, "ImagePositionPatient", None)
        if ipp is not None and normal is not None:
            try:
                return (0.0, float(np.dot(np.array(ipp, dtype=float), normal)), str(path))
            except Exception:  # noqa: BLE001
                pass
        instance = getattr(ds, "InstanceNumber", None)
        try:
            return (1.0, float(instance), str(path))
        except Exception:  # noqa: BLE001
            return (2.0, math.inf, str(path))

    return sorted(items, key=sort_key)


def _slice_normal(ds: Dataset) -> np.ndarray | None:
    iop = getattr(ds, "ImageOrientationPatient", None)
    if iop is None:
        return None
    try:
        values = np.array(iop, dtype=float)
        return np.cross(values[0:3], values[3:6])
    except Exception:  # noqa: BLE001
        return None


def _convert_dataset_to_records(
    ds: FileDataset,
    path: Path,
    *,
    window_policy: WindowPolicy,
    custom_windows: Iterable[WindowSpec] | None,
    output_mode: Literal["L", "RGB"],
    remaining_frames: int | None,
    include_pixel_stats: bool,
) -> tuple[list[DicomImageRecord], list[dict[str, Any]]]:
    if "PixelData" not in ds and "WaveformSequence" in ds:
        return _convert_waveform_to_records(
            ds,
            path,
            output_mode=output_mode,
            remaining_frames=remaining_frames,
            include_pixel_stats=include_pixel_stats,
        )

    arr = _pixel_array(ds, path)
    frames = _split_frames(arr, ds)
    if remaining_frames is not None:
        frames = frames[: max(0, remaining_frames)]

    windows = list(custom_windows) if custom_windows is not None else _select_windows(ds, window_policy)

    records: list[DicomImageRecord] = []
    output_meta: list[dict[str, Any]] = []
    for frame_index, frame in enumerate(frames):
        frame_arrays = _prepare_frame_variants(frame, ds, windows)
        for (window_name, center, width), image_arr in zip(windows, frame_arrays):
            image = _array_to_pil(image_arr, ds, output_mode=output_mode)
            records.append(
                DicomImageRecord(
                    image=image,
                    source_path=str(path),
                    frame_index=frame_index if len(frames) > 1 else None,
                    window_name=window_name,
                )
            )
            item: dict[str, Any] = {
                "source_path": str(path),
                "frame_index": frame_index if len(frames) > 1 else None,
                "window": {"name": window_name, "center": center, "width": width},
                "pil_mode": image.mode,
                "size": list(image.size),
                "metadata": _safe_metadata(ds),
            }
            if include_pixel_stats:
                item["pixel_stats"] = {
                    "shape_before_pil": list(np.asarray(image_arr).shape),
                    "min": _json_number(np.nanmin(image_arr)),
                    "max": _json_number(np.nanmax(image_arr)),
                }
            output_meta.append(item)
    return records, output_meta


def _convert_waveform_to_records(
    ds: FileDataset,
    path: Path,
    *,
    output_mode: Literal["L", "RGB"],
    remaining_frames: int | None,
    include_pixel_stats: bool,
) -> tuple[list[DicomImageRecord], list[dict[str, Any]]]:
    """Convert DICOM waveform multiplex groups, such as ECG, into plotted PIL images."""

    records: list[DicomImageRecord] = []
    output_meta: list[dict[str, Any]] = []
    waveform_items = list(getattr(ds, "WaveformSequence", []))
    if remaining_frames is not None:
        waveform_items = waveform_items[: max(0, remaining_frames)]

    for waveform_index, waveform in enumerate(waveform_items):
        signals = _decode_waveform_array(waveform)
        channel_names = _waveform_channel_names(waveform)
        sampling_frequency = float(getattr(waveform, "SamplingFrequency", 0) or 0)
        image = _draw_waveform_image(signals, channel_names, sampling_frequency)
        if output_mode == "L":
            image = image.convert("L")

        records.append(
            DicomImageRecord(
                image=image,
                source_path=str(path),
                frame_index=waveform_index if len(waveform_items) > 1 else None,
                window_name="waveform",
            )
        )

        item: dict[str, Any] = {
            "source_path": str(path),
            "frame_index": waveform_index if len(waveform_items) > 1 else None,
            "window": {"name": "waveform", "center": None, "width": None},
            "pil_mode": image.mode,
            "size": list(image.size),
            "metadata": _safe_metadata(ds),
            "waveform_metadata": _waveform_metadata(waveform, channel_names),
        }
        if include_pixel_stats:
            item["pixel_stats"] = {
                "shape_before_pil": list(signals.shape),
                "min": _json_number(np.nanmin(signals)),
                "max": _json_number(np.nanmax(signals)),
            }
        output_meta.append(item)

    if not records:
        raise DicomAdapterError(f"DICOM has WaveformSequence but no waveform items: {path}")
    return records, output_meta


def _decode_waveform_array(waveform: Dataset) -> np.ndarray:
    """Decode one DICOM WaveformSequence item into ``samples x channels`` physical values."""

    channels = int(getattr(waveform, "NumberOfWaveformChannels", 0) or 0)
    samples = int(getattr(waveform, "NumberOfWaveformSamples", 0) or 0)
    bits = int(getattr(waveform, "WaveformBitsAllocated", 16) or 16)
    interpretation = str(getattr(waveform, "WaveformSampleInterpretation", "SS") or "SS").upper()
    if channels <= 0 or samples <= 0:
        raise DicomAdapterError("Waveform item is missing channel/sample counts.")

    dtype = _waveform_dtype(bits, interpretation)
    raw = np.frombuffer(waveform.WaveformData, dtype=dtype)
    expected = channels * samples
    if raw.size < expected:
        raise DicomAdapterError(f"WaveformData is shorter than expected: {raw.size} < {expected}")
    raw = raw[:expected].reshape(samples, channels).astype(np.float64)

    for index, channel in enumerate(getattr(waveform, "ChannelDefinitionSequence", [])):
        if index >= raw.shape[1]:
            break
        sensitivity = float(getattr(channel, "ChannelSensitivity", 1) or 1)
        correction = float(getattr(channel, "ChannelSensitivityCorrectionFactor", 1) or 1)
        baseline = float(getattr(channel, "ChannelBaseline", 0) or 0)
        raw[:, index] = (raw[:, index] + baseline) * sensitivity * correction
    return raw


def _waveform_dtype(bits: int, interpretation: str) -> np.dtype:
    if bits == 8 and interpretation in {"SB", "SS"}:
        return np.dtype("<i1")
    if bits == 8:
        return np.dtype("<u1")
    if bits == 16 and interpretation in {"SS", "SB"}:
        return np.dtype("<i2")
    if bits == 16:
        return np.dtype("<u2")
    if bits == 32 and interpretation in {"SL", "SS"}:
        return np.dtype("<i4")
    if bits == 32:
        return np.dtype("<u4")
    raise DicomAdapterError(f"Unsupported waveform sample format: bits={bits}, interpretation={interpretation}")


def _waveform_channel_names(waveform: Dataset) -> list[str]:
    names: list[str] = []
    for index, channel in enumerate(getattr(waveform, "ChannelDefinitionSequence", [])):
        label = getattr(channel, "ChannelLabel", None)
        if not label and hasattr(channel, "ChannelSourceSequence"):
            label = getattr(channel.ChannelSourceSequence[0], "CodeMeaning", None)
        text = str(label or f"CH{index + 1}")
        text = text.replace("Lead ", "")
        text = text.replace(" (Einthoven)", "")
        names.append(text)
    return names


def _waveform_metadata(waveform: Dataset, channel_names: list[str]) -> dict[str, Any]:
    return {
        "NumberOfWaveformChannels": _to_jsonable(getattr(waveform, "NumberOfWaveformChannels", None)),
        "NumberOfWaveformSamples": _to_jsonable(getattr(waveform, "NumberOfWaveformSamples", None)),
        "SamplingFrequency": _to_jsonable(getattr(waveform, "SamplingFrequency", None)),
        "WaveformBitsAllocated": _to_jsonable(getattr(waveform, "WaveformBitsAllocated", None)),
        "WaveformSampleInterpretation": _to_jsonable(getattr(waveform, "WaveformSampleInterpretation", None)),
        "channel_names": channel_names,
    }


def _draw_waveform_image(signals: np.ndarray, channel_names: list[str], sampling_frequency: float) -> Image.Image:
    """Render multiplexed ECG/waveform samples as stacked lead traces.

    Grid follows the clinical ECG convention (25 mm/s, 10 mm/mV) so each large
    (100 px) square = 0.2 s horizontally, 0.5 mV vertically. Small (20 px)
    squares are 0.04 s / 0.1 mV. Axis labels annotate the actual time span and
    per-lead amplitude so the model can read intervals and voltages.
    """

    samples, channels = signals.shape
    width = max(1200, min(3600, samples // 4))
    row_height = 180
    left_margin = 110
    right_margin = 30
    top_margin = 45
    bottom_margin = 55  # extra space for x-axis time labels
    height = top_margin + bottom_margin + row_height * channels

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    plot_left = left_margin
    plot_right = width - right_margin
    plot_width = max(1, plot_right - plot_left)
    duration = samples / sampling_frequency if sampling_frequency else 0.0
    title_parts = ["DICOM waveform"]
    if sampling_frequency:
        title_parts.append(f"{channels} channels")
        title_parts.append(f"{sampling_frequency:g} Hz")
        title_parts.append(f"{duration:.2f}s")
    title_parts.append("grid: 25 mm/s, 10 mm/mV (large square = 0.2s / 0.5mV)")
    draw.text((12, 12), " | ".join(title_parts), fill=(20, 20, 20))

    for channel_index in range(channels):
        y_top = top_margin + channel_index * row_height
        y_mid = y_top + row_height // 2
        y_bottom = y_top + row_height

        _draw_ecg_grid(draw, plot_left, plot_right, y_top, y_bottom)
        name = channel_names[channel_index] if channel_index < len(channel_names) else f"CH{channel_index + 1}"
        draw.text((12, y_mid - 8), name, fill=(20, 20, 20))

        signal = signals[:, channel_index]
        finite = np.isfinite(signal)
        if not finite.any():
            continue
        centered = signal - float(np.nanmedian(signal[finite]))
        amplitude = float(np.nanpercentile(np.abs(centered[finite]), 99))
        if amplitude <= 0:
            amplitude = 1.0
        y_scale = (row_height * 0.38) / amplitude

        # Per-lead amplitude annotation (units are whatever the DICOM channel
        # sensitivity resolves to — typically mV for ECG).
        draw.text((12, y_top + 4), f"±{amplitude:.2f}", fill=(60, 60, 60))

        step = max(1, int(math.ceil(samples / plot_width)))
        reduced = centered[::step]
        points = []
        for idx, value in enumerate(reduced):
            x = plot_left + int(idx * plot_width / max(1, len(reduced) - 1))
            y = int(y_mid - value * y_scale)
            points.append((x, max(y_top + 4, min(y_bottom - 4, y))))
        if len(points) > 1:
            draw.line(points, fill=(0, 0, 0), width=2)

    _draw_time_axis(draw, plot_left, plot_right, top_margin + row_height * channels, duration)
    return image


def _draw_time_axis(
    draw: ImageDraw.ImageDraw,
    left: int,
    right: int,
    baseline: int,
    duration_s: float,
) -> None:
    """Time-axis tick labels along the bottom of the waveform figure."""

    if duration_s <= 0:
        return
    plot_width = right - left
    if duration_s <= 2:
        tick_step_s = 0.2
    elif duration_s <= 6:
        tick_step_s = 0.5
    elif duration_s <= 20:
        tick_step_s = 1.0
    else:
        tick_step_s = 2.0
    t = 0.0
    while t <= duration_s + 1e-9:
        x = left + int(t / duration_s * plot_width)
        draw.line([(x, baseline), (x, baseline + 6)], fill=(60, 60, 60), width=1)
        label = f"{t:.1f}s" if tick_step_s < 1 else f"{t:.0f}s"
        draw.text((x + 2, baseline + 8), label, fill=(60, 60, 60))
        t += tick_step_s


def _draw_ecg_grid(draw: ImageDraw.ImageDraw, left: int, right: int, top: int, bottom: int) -> None:
    small = 20
    large = small * 5
    for x in range(left, right + 1, small):
        color = (255, 235, 235) if (x - left) % large else (255, 205, 205)
        draw.line([(x, top), (x, bottom)], fill=color, width=1)
    for y in range(top, bottom + 1, small):
        color = (255, 235, 235) if (y - top) % large else (255, 205, 205)
        draw.line([(left, y), (right, y)], fill=color, width=1)
    draw.line([(left, top), (right, top), (right, bottom), (left, bottom), (left, top)], fill=(220, 220, 220), width=1)


def _pixel_array(ds: FileDataset, path: Path) -> np.ndarray:
    if "PixelData" not in ds:
        if "WaveformSequence" in ds:
            raise DicomAdapterError(f"DICOM contains waveform data but no PixelData: {path}")
        raise DicomAdapterError(f"DICOM has no PixelData: {path}")
    try:
        return ds.pixel_array
    except Exception as error:  # noqa: BLE001
        transfer_syntax = getattr(getattr(ds, "file_meta", None), "TransferSyntaxUID", "unknown")
        raise DicomAdapterError(
            "Could not decode pixel data for "
            f"{path} (TransferSyntaxUID={transfer_syntax}). "
            "For compressed DICOM, try installing: "
            "`pip install pylibjpeg pylibjpeg-libjpeg pylibjpeg-openjpeg pylibjpeg-rle` "
            "or `pip install python-gdcm`."
        ) from error


def _split_frames(arr: np.ndarray, ds: Dataset) -> list[np.ndarray]:
    number_of_frames = int(getattr(ds, "NumberOfFrames", 1) or 1)
    samples_per_pixel = int(getattr(ds, "SamplesPerPixel", 1) or 1)

    if number_of_frames > 1 and arr.ndim >= 3:
        return [np.asarray(arr[index]) for index in range(arr.shape[0])]
    if samples_per_pixel > 1 and arr.ndim == 4:
        return [np.asarray(arr[index]) for index in range(arr.shape[0])]
    return [np.asarray(arr)]


def _select_windows(ds: Dataset, policy: WindowPolicy) -> list[WindowSpec]:
    if policy == "none":
        return [("minmax", None, None)]

    if policy == "ct_multi" and _modality(ds) == "CT":
        relevant = _relevant_ct_windows(ds)
        if relevant:
            return relevant
        return [(name, center, width) for name, (center, width) in CT_WINDOW_PRESETS.items()]

    if policy == "auto" and _modality(ds) == "CT":
        relevant = _relevant_ct_windows(ds)
        if relevant:
            return relevant

    if policy in {"auto", "dicom"} and hasattr(ds, "WindowCenter") and hasattr(ds, "WindowWidth"):
        return _dicom_windows(ds)

    if policy == "auto" and _modality(ds) == "CT":
        return [("soft_tissue", *CT_WINDOW_PRESETS["soft_tissue"])]

    return [("minmax", None, None)]


def _relevant_ct_windows(ds: Dataset) -> list[WindowSpec]:
    """Body-part-aware CT window trimming.

    Returns 2-3 windows likely to be diagnostically useful for the exam.
    Empty list means "no informed guess" — caller should fall back.
    """

    body = str(getattr(ds, "BodyPartExamined", "") or "").upper()
    description = " ".join(
        str(getattr(ds, key, "") or "").upper()
        for key in ("StudyDescription", "SeriesDescription", "ProtocolName")
    )
    text = f"{body} {description}"
    if any(token in text for token in ("CHEST", "LUNG", "THORAX")):
        return [
            ("lung", *CT_WINDOW_PRESETS["lung"]),
            ("mediastinum", *CT_WINDOW_PRESETS["mediastinum"]),
            ("bone", *CT_WINDOW_PRESETS["bone"]),
        ]
    if any(token in text for token in ("BRAIN", "HEAD", "SKULL")):
        return [
            ("brain", *CT_WINDOW_PRESETS["brain"]),
            ("bone", *CT_WINDOW_PRESETS["bone"]),
        ]
    if any(token in text for token in ("ABDOMEN", "LIVER", "KIDNEY", "PELVIS", "PANCREAS")):
        return [
            ("abdomen", *CT_WINDOW_PRESETS["abdomen"]),
            ("bone", *CT_WINDOW_PRESETS["bone"]),
        ]
    if any(token in text for token in ("SPINE", "BONE")):
        return [
            ("bone", *CT_WINDOW_PRESETS["bone"]),
            ("soft_tissue", *CT_WINDOW_PRESETS["soft_tissue"]),
        ]
    return []


def _dicom_windows(ds: Dataset) -> list[WindowSpec]:
    centers = _as_float_list(getattr(ds, "WindowCenter", None))
    widths = _as_float_list(getattr(ds, "WindowWidth", None))
    if not centers or not widths:
        return [("minmax", None, None)]
    count = max(len(centers), len(widths))
    windows = []
    for index in range(count):
        center = centers[min(index, len(centers) - 1)]
        width = widths[min(index, len(widths) - 1)]
        explanation = _window_explanation(ds, index)
        windows.append((explanation or f"dicom_voi_{index}", center, width))
    return windows


def _window_explanation(ds: Dataset, index: int) -> str | None:
    value = getattr(ds, "WindowCenterWidthExplanation", None)
    if value is None:
        return None
    values = value if isinstance(value, (list, tuple, pydicom.multival.MultiValue)) else [value]
    if not values:
        return None
    return str(values[min(index, len(values) - 1)]).strip() or None


def _prepare_frame_variants(
    frame: np.ndarray,
    ds: Dataset,
    windows: list[WindowSpec],
) -> list[np.ndarray]:
    """Return one uint8 array per window for a single decoded frame.

    Modality LUT / colour-space conversion is computed once per frame; only the
    windowing + normalization pass runs per window. This makes CT ``ct_multi``
    (six presets) ~5x faster than re-running Modality LUT for each window.
    """

    photometric = str(getattr(ds, "PhotometricInterpretation", "") or "").upper()

    if photometric == "PALETTE COLOR":
        try:
            arr = apply_color_lut(frame, ds)
            if arr.dtype != np.uint8:
                arr = _normalize_to_uint8(arr)
            return [arr for _ in windows]
        except Exception:  # noqa: BLE001
            pass

    if _is_color_frame(frame, ds):
        arr = _prepare_color_frame(frame, ds)
        return [arr for _ in windows]

    calibrated = _apply_modality_calibration(frame, ds)
    variants: list[np.ndarray] = []
    for _, center, width in windows:
        variants.append(_apply_window_and_normalize(calibrated, ds, center=center, width=width, photometric=photometric))
    return variants


def _prepare_frame_for_display(frame: np.ndarray, ds: Dataset, *, center: float | None, width: float | None) -> np.ndarray:
    """Single-window convenience wrapper kept for external callers."""

    return _prepare_frame_variants(frame, ds, [("_single", center, width)])[0]


def _apply_modality_calibration(frame: np.ndarray, ds: Dataset) -> np.ndarray:
    arr = frame.astype(np.float64, copy=False)
    try:
        arr = apply_modality_lut(arr, ds).astype(np.float64, copy=False)
    except Exception:  # noqa: BLE001
        slope = float(getattr(ds, "RescaleSlope", 1) or 1)
        intercept = float(getattr(ds, "RescaleIntercept", 0) or 0)
        arr = arr * slope + intercept
    return arr


def _apply_window_and_normalize(
    arr: np.ndarray,
    ds: Dataset,
    *,
    center: float | None,
    width: float | None,
    photometric: str,
) -> np.ndarray:
    if center is not None and width is not None:
        arr = _apply_window(arr, center, width)
    elif hasattr(ds, "WindowCenter") and hasattr(ds, "WindowWidth"):
        try:
            arr = apply_voi_lut(arr, ds).astype(np.float64, copy=False)
        except Exception:  # noqa: BLE001
            pass

    arr = _normalize_to_uint8(arr)
    if photometric == "MONOCHROME1":
        arr = 255 - arr
    return arr


def _prepare_color_frame(frame: np.ndarray, ds: Dataset) -> np.ndarray:
    arr = np.asarray(frame)
    photometric = str(getattr(ds, "PhotometricInterpretation", "") or "").upper()
    if photometric.startswith("YBR") and not _is_jpeg_transfer_syntax(ds):
        try:
            arr = convert_color_space(arr, photometric, "RGB")
        except Exception:  # noqa: BLE001
            pass
    if arr.dtype != np.uint8:
        arr = _normalize_to_uint8(arr)
    return arr


def _is_color_frame(frame: np.ndarray, ds: Dataset) -> bool:
    samples_per_pixel = int(getattr(ds, "SamplesPerPixel", 1) or 1)
    photometric = str(getattr(ds, "PhotometricInterpretation", "") or "").upper()
    return samples_per_pixel >= 3 or frame.ndim == 3 or photometric in {"RGB", "YBR_FULL", "YBR_FULL_422"}


def _apply_window(arr: np.ndarray, center: float, width: float) -> np.ndarray:
    if width <= 0:
        return arr
    lower = center - width / 2.0
    upper = center + width / 2.0
    return np.clip(arr, lower, upper)


def _normalize_to_uint8(arr: np.ndarray) -> np.ndarray:
    arr = np.asarray(arr, dtype=np.float64)
    finite = np.isfinite(arr)
    if not finite.any():
        return np.zeros(arr.shape, dtype=np.uint8)
    low = float(np.nanmin(arr[finite]))
    high = float(np.nanmax(arr[finite]))
    if high <= low:
        return np.zeros(arr.shape, dtype=np.uint8)
    scaled = (arr - low) * (255.0 / (high - low))
    return np.clip(np.rint(scaled), 0, 255).astype(np.uint8)


def _array_to_pil(arr: np.ndarray, ds: Dataset, *, output_mode: Literal["L", "RGB"]) -> Image.Image:
    if arr.ndim == 2:
        image = Image.fromarray(arr.astype(np.uint8))
    elif arr.ndim == 3 and arr.shape[-1] >= 3:
        image = Image.fromarray(arr[..., :3].astype(np.uint8))
    else:
        squeezed = np.squeeze(arr)
        if squeezed.ndim != 2:
            raise DicomAdapterError(f"Unsupported pixel shape after processing: {arr.shape}")
        image = Image.fromarray(squeezed.astype(np.uint8))

    if output_mode == "RGB" and image.mode != "RGB":
        return image.convert("RGB")
    if output_mode == "L" and image.mode != "L":
        return image.convert("L")
    return image


def _safe_metadata(ds: Dataset) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    file_meta = getattr(ds, "file_meta", None)
    if file_meta is not None and hasattr(file_meta, "TransferSyntaxUID"):
        meta["TransferSyntaxUID"] = str(file_meta.TransferSyntaxUID)

    for keyword in SAFE_METADATA_KEYWORDS:
        if keyword in PHI_KEYWORDS or not hasattr(ds, keyword):
            continue
        try:
            value = getattr(ds, keyword)
        except Exception:  # noqa: BLE001
            continue
        meta[keyword] = _to_jsonable(value)
    return meta


def _series_summary(series_uid: str, items: list[tuple[Path, FileDataset]]) -> dict[str, Any]:
    first = items[0][1]
    return {
        "SeriesInstanceUID": series_uid,
        "num_files": len(items),
        "metadata": _safe_metadata(first),
    }


def _input_summary(dicom_input: Any) -> Any:
    if isinstance(dicom_input, (str, os.PathLike)):
        return str(dicom_input)
    return [str(path) for path in dicom_input]


def _modality(ds: Dataset) -> str:
    return str(getattr(ds, "Modality", "") or "").upper()


def _as_float_list(value: Any) -> list[float]:
    if value is None:
        return []
    if isinstance(value, pydicom.multival.MultiValue):
        return [float(item) for item in value]
    if isinstance(value, (list, tuple)):
        return [float(item) for item in value]
    return [float(value)]


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    if isinstance(value, pydicom.uid.UID):
        return str(value)
    if isinstance(value, pydicom.multival.MultiValue):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return str(value)


def _json_number(value: Any) -> int | float | None:
    try:
        number = float(value)
    except Exception:  # noqa: BLE001
        return None
    if math.isfinite(number) and number.is_integer():
        return int(number)
    return number if math.isfinite(number) else None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Export DICOM input to images plus per-image JSONL metadata.")
    parser.add_argument("dicom_input", help="DICOM file or directory")
    parser.add_argument("--output-dir", default="dicom_jsonl_output", help="Directory for images and JSONL metadata")
    parser.add_argument("--window-policy", default="auto", choices=["auto", "dicom", "ct_multi", "none"])
    parser.add_argument("--window-center", type=float, default=None, help="Custom window center; overrides policy when used with --window-width")
    parser.add_argument("--window-width", type=float, default=None, help="Custom window width; overrides policy when used with --window-center")
    parser.add_argument("--window-name", default="custom", help="Name used in metadata for a custom CLI window")
    parser.add_argument("--max-frames", type=int, default=5000)
    parser.add_argument("--rgb", action="store_true", default=True, help="Deprecated: RGB output is now the default")
    parser.add_argument("--grayscale", action="store_true", help="Save grayscale images instead of RGB")
    parser.add_argument("--image-prefix", default="dicom", help="Prefix for exported image filenames")
    parser.add_argument("--image-format", default="PNG", choices=["PNG", "JPEG"], help="Output image format")
    parser.add_argument("--jsonl-name", default="metadata.jsonl", help="Output JSONL filename")
    parser.add_argument("--layout", default="mirror_tree", choices=["flat", "modality_tree", "mirror_tree"], help="Output directory layout")
    parser.add_argument("--metadata-name", default="metadata.json", help="Per-modality metadata JSON filename for modality_tree layout")
    parser.add_argument("--force", action="store_true", help="Force reading non-conformant DICOM files")
    args = parser.parse_args()

    if (args.window_center is None) != (args.window_width is None):
        parser.error("--window-center and --window-width must be provided together")

    cli_windows = None
    if args.window_center is not None and args.window_width is not None:
        cli_windows = [(args.window_name, args.window_center, args.window_width)]

    manifest = export_dicom_images_jsonl(
        args.dicom_input,
        args.output_dir,
        window_policy=args.window_policy,
        custom_windows=cli_windows,
        output_mode="L" if args.grayscale else "RGB",
        max_frames=args.max_frames,
        force=args.force,
        image_prefix=args.image_prefix,
        image_format=args.image_format,
        jsonl_name=args.jsonl_name,
        layout=args.layout,
        metadata_name=args.metadata_name,
    )
    if args.layout == "flat":
        print(
            f"Saved {manifest['num_output_images']} image(s) to {manifest['image_dir']} "
            f"and JSONL metadata to {manifest['jsonl_path']}"
        )
    elif args.layout == "modality_tree":
        print(
            f"Saved {manifest['num_output_images']} image(s) under modality folders in "
            f"{manifest['output_dir']}"
        )
    else:
        print(
            f"Saved {manifest['num_output_images']} image(s) and "
            f"{manifest.get('num_output_videos', 0)} video(s) under mirrored folders in "
            f"{manifest['output_dir']}"
        )
