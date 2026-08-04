"""Ultrasound-aware DICOM adapter for multimodal LLM inputs.

Ultrasound DICOMs need different handling from CT/MR/CR:

1.  Single-frame vs. multi-frame routing. A static frame belongs in an
    ``image_url``. A cine is video-first by default: multi-frame US DICOMs are
    encoded to MP4 so they can be sent as ``video_url`` inputs. Full-frame
    grids and adjacent frame-pair images remain optional debugging/fallback
    artefacts.

2.  Vendor-specific colour space. For JPEG-Baseline (very common on GE Vivid)
    ``ds.pixel_array`` already returns RGB, even though the header still says
    ``YBR_FULL_422``. A blind ``YBR_FULL_422 -> RGB`` conversion would double-
    convert and drive most pixels negative / clipped to black.

3.  PHI / burned-in overlays. GE Vivid burns patient name, hospital, machine
    parameters onto the border of every frame. ``SequenceOfUltrasoundRegions``
    exists but ``RegionMin/MaxX0/Y0`` are frequently unset (as they are on this
    dataset). We fall back to two content-based crops:
      * for cines: pixels whose value never changes across frames are burned
        overlays; keep the bounding box of the temporally-dynamic region.
      * for stills: keep the tightest bounding box of non-black pixels.

4.  Mode-aware captioning. ``SequenceOfUltrasoundRegions[i].RegionDataType``
    tells us tissue (1) / colour flow (2) / PW spectrum (3) / CW spectrum (4) /
    M-mode (5/6). Combined with ``UltrasoundColorDataPresent`` and the
    single/multi-frame split, we can emit a caption that reflects what the
    frame actually is instead of "ultrasound image".

The main entry point is ``process_us_paths``. It returns a list of
``USRecord`` objects and writes PNGs for single-frame US, MP4s for multi-frame
US, and optional full-frame grids / adjacent frame-pair images into ``out_dir``.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Literal

import numpy as np
from PIL import Image
from pydicom.dataset import Dataset, FileDataset

try:
    import av  # PyAV, ffmpeg bindings
    HAS_PYAV = True
except ImportError:
    HAS_PYAV = False

from backend.parsers.dicom.adapter import (  # reuse existing primitives
    DicomAdapterError,
    _is_jpeg_transfer_syntax,
    _normalize_to_uint8,
    _pixel_array,
    _read_dicom,
    _safe_metadata,
    _split_frames,
    _transfer_syntax,
)


# --------------------------------------------------------------------------- #
# Types                                                                       #
# --------------------------------------------------------------------------- #


class USMode(str, Enum):
    B_MODE = "B-mode"
    COLOR_DOPPLER = "Color Doppler"
    PW_DOPPLER = "PW spectral Doppler"
    CW_DOPPLER = "CW spectral Doppler"
    M_MODE = "M-mode"
    B_MODE_WITH_DOPPLER = "B-mode with Doppler spectrum"
    B_MODE_WITH_M_MODE = "B-mode with M-mode"
    UNKNOWN = "ultrasound"


REGION_DATA_TYPE = {
    1: "tissue",
    2: "color_flow",
    3: "pw_spectral_doppler",
    4: "cw_spectral_doppler",
    5: "doppler_mean_trace",
    6: "m_mode",
    7: "waveform",
}


@dataclass
class USRecord:
    """One multimodal-ready artefact derived from a single US DICOM."""

    kind: Literal["image", "video"]
    source_path: str
    output_path: str                    # saved PNG (image) or MP4 (video)
    caption: str                        # semantic caption for the VLM prompt
    mode: str                           # USMode value
    num_frames: int                     # 1 for stills, N for cines
    fps: float | None = None
    duration_s: float | None = None
    keyframe_grid_path: str | None = None
    keyframe_grid_paths: list[str] = field(default_factory=list)
    keyframe_paths: list[str] = field(default_factory=list)
    adjacent_pair_paths: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    roi_bbox_xyxy: list[int] | None = None  # crop applied to the source, in original pixel coords

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- #
# Detection / classification                                                  #
# --------------------------------------------------------------------------- #


def is_ultrasound(ds: Dataset) -> bool:
    return str(getattr(ds, "Modality", "") or "").upper() == "US"


def _region_types(ds: Dataset) -> list[int]:
    regions = getattr(ds, "SequenceOfUltrasoundRegions", None) or []
    types: list[int] = []
    for r in regions:
        rdt = getattr(r, "RegionDataType", None)
        if rdt is not None:
            try:
                types.append(int(rdt))
            except (TypeError, ValueError):
                continue
    return types


def classify_us_mode(ds: Dataset) -> USMode:
    """Best-effort mode classification from SequenceOfUltrasoundRegions and headers.

    A frame that combines tissue + Doppler regions is a dual-panel echo view;
    keep that distinction because the caption for the VLM is very different.
    """

    n_frames = int(getattr(ds, "NumberOfFrames", 1) or 1)
    color_present = int(getattr(ds, "UltrasoundColorDataPresent", 0) or 0) == 1
    types = _region_types(ds)
    tissue = 1 in types
    color = 2 in types or color_present
    pw = 3 in types
    cw = 4 in types
    m_mode = 5 in types or 6 in types

    if tissue and (pw or cw):
        return USMode.B_MODE_WITH_DOPPLER
    if tissue and m_mode:
        return USMode.B_MODE_WITH_M_MODE
    if cw:
        return USMode.CW_DOPPLER
    if pw:
        return USMode.PW_DOPPLER
    if m_mode:
        return USMode.M_MODE
    if color:
        return USMode.COLOR_DOPPLER
    if tissue:
        return USMode.B_MODE
    return USMode.B_MODE if n_frames > 1 else USMode.UNKNOWN


def get_us_fps(ds: Dataset) -> float | None:
    rd = getattr(ds, "RecommendedDisplayFrameRate", None)
    if rd:
        try:
            return float(rd)
        except (TypeError, ValueError):
            pass
    ft = getattr(ds, "FrameTime", None)
    if ft:
        try:
            ft_ms = float(ft)
            if ft_ms > 0:
                return 1000.0 / ft_ms
        except (TypeError, ValueError):
            pass
    ftv = getattr(ds, "FrameTimeVector", None)
    if ftv:
        try:
            mean_ms = float(np.mean([float(x) for x in ftv]))
            if mean_ms > 0:
                return 1000.0 / mean_ms
        except (TypeError, ValueError):
            pass
    return None


# --------------------------------------------------------------------------- #
# Pixel decoding (colour-space aware)                                         #
# --------------------------------------------------------------------------- #


_JPEG_TRANSFER_SYNTAX_PREFIX = "1.2.840.10008.1.2.4."


def _extract_us_frames_rgb(ds: FileDataset, path: Path) -> list[np.ndarray]:
    """Decode US pixel data as a list of uint8 RGB frames.

    The critical bit: for JPEG-family transfer syntaxes, ``pixel_array`` has
    already run the JPEG YCbCr -> RGB conversion, even though the DICOM header
    still advertises ``YBR_FULL_422``. Re-applying ``convert_color_space`` on
    that data would drive most pixels below zero and clip to black.
    """

    arr = _pixel_array(ds, path)
    frames_raw = _split_frames(arr, ds)
    photometric = str(getattr(ds, "PhotometricInterpretation", "") or "").upper()
    is_jpeg = _is_jpeg_transfer_syntax(ds)

    rgb_frames: list[np.ndarray] = []
    for frame in frames_raw:
        frame = np.asarray(frame)
        if frame.ndim == 2:
            frame = np.stack([frame, frame, frame], axis=-1)
        elif frame.ndim == 3 and frame.shape[0] in (1, 3, 4) and frame.shape[-1] not in (1, 3, 4):
            frame = np.transpose(frame, (1, 2, 0))
        if frame.shape[-1] > 3:
            frame = frame[..., :3]

        if photometric.startswith("YBR") and not is_jpeg:
            try:
                from pydicom.pixels import convert_color_space
            except ImportError:
                from pydicom.pixel_data_handlers.util import convert_color_space  # type: ignore
            frame = convert_color_space(frame, photometric, "RGB")

        if frame.dtype != np.uint8:
            frame = _normalize_to_uint8(frame)
        rgb_frames.append(frame)
    return rgb_frames


# --------------------------------------------------------------------------- #
# De-identification / ROI                                                     #
# --------------------------------------------------------------------------- #


def _dynamic_roi_bbox(frames: list[np.ndarray], std_threshold: float = 2.0) -> tuple[int, int, int, int] | None:
    """Bbox of pixels that vary over time. Static pixels are burned overlays.

    Returns (x0, y0, x1, y1) or None if the whole frame is static.
    """

    if len(frames) < 2:
        return None
    stack = np.stack([f.mean(axis=-1) if f.ndim == 3 else f for f in frames], axis=0).astype(np.float32)
    per_pixel_std = stack.std(axis=0)
    dynamic = per_pixel_std > std_threshold
    if not dynamic.any():
        return None
    ys = np.where(dynamic.any(axis=1))[0]
    xs = np.where(dynamic.any(axis=0))[0]
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    return (x0, y0, x1, y1)


def _static_pixel_mask(frames: list[np.ndarray], std_threshold: float = 2.0) -> np.ndarray | None:
    """Per-pixel boolean mask of pixels that never change over time.

    These are burned-in overlays: patient name, hospital, machine params,
    depth-ruler tick marks, unit labels. Returns None if fewer than 2 frames.
    The mask is 2D (H x W); apply to the (cropped) frames to black out overlays.
    """

    if len(frames) < 2:
        return None
    stack = np.stack([f.mean(axis=-1) if f.ndim == 3 else f for f in frames], axis=0).astype(np.float32)
    per_pixel_std = stack.std(axis=0)
    return per_pixel_std <= std_threshold


def _blackout_top_strip(frame: np.ndarray, rows: int) -> np.ndarray:
    """Zero the top ``rows`` pixels. Used as a still-frame fallback for burned overlays."""

    if rows <= 0 or rows >= frame.shape[0]:
        return frame
    out = frame.copy()
    out[:rows] = 0
    return out


def _content_roi_bbox(frame: np.ndarray, brightness_threshold: int = 8, margin_ignore_px: int = 8) -> tuple[int, int, int, int] | None:
    """For single-frame stills: bbox of pixels brighter than a threshold, ignoring outer margin."""

    gray = frame.mean(axis=-1) if frame.ndim == 3 else frame
    h, w = gray.shape
    inner = np.zeros_like(gray, dtype=bool)
    m = min(margin_ignore_px, h // 4, w // 4)
    inner[m:h - m, m:w - m] = gray[m:h - m, m:w - m] > brightness_threshold
    if not inner.any():
        return None
    ys = np.where(inner.any(axis=1))[0]
    xs = np.where(inner.any(axis=0))[0]
    return (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1)


def _apply_bbox(frames: list[np.ndarray], bbox: tuple[int, int, int, int]) -> list[np.ndarray]:
    x0, y0, x1, y1 = bbox
    return [f[y0:y1, x0:x1] for f in frames]


def _apply_static_mask(frames: list[np.ndarray], mask: np.ndarray) -> list[np.ndarray]:
    """Zero pixels marked static in ``mask`` on every frame (broadcast over channels)."""

    if mask.ndim != 2:
        raise DicomAdapterError(f"Expected 2D mask, got shape {mask.shape}")
    out: list[np.ndarray] = []
    for f in frames:
        g = f.copy()
        if g.ndim == 3:
            g[mask] = 0
        else:
            g[mask] = 0
        out.append(g)
    return out


# --------------------------------------------------------------------------- #
# Video encoding                                                              #
# --------------------------------------------------------------------------- #


def write_cine_mp4(frames: list[np.ndarray], fps: float, out_path: Path, *, crf: int = 23) -> None:
    """Encode RGB frames to an H.264 MP4 (yuv420p, baseline profile)."""

    if not HAS_PYAV:
        raise DicomAdapterError(
            "PyAV is required for MP4 export. Install with: pip install av"
        )
    if not frames:
        raise DicomAdapterError("write_cine_mp4 called with no frames.")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    w += w % 2
    h += h % 2

    from fractions import Fraction
    rate = Fraction(max(1, int(round(fps * 1000))), 1000)

    container = av.open(str(out_path), mode="w")
    try:
        stream = container.add_stream("libx264", rate=rate)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": str(int(crf)), "preset": "medium", "profile": "baseline"}
        for frame in frames:
            padded = np.zeros((h, w, 3), dtype=np.uint8)
            padded[: frame.shape[0], : frame.shape[1]] = frame[..., :3]
            av_frame = av.VideoFrame.from_ndarray(padded, format="rgb24")
            for packet in stream.encode(av_frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    finally:
        container.close()


# --------------------------------------------------------------------------- #
# Keyframe sampling                                                           #
# --------------------------------------------------------------------------- #


def uniform_frame_indices(n_frames: int, n_samples: int) -> list[int]:
    if n_samples <= 0 or n_frames <= 0:
        return []
    if n_samples >= n_frames:
        return list(range(n_frames))
    if n_samples == 1:
        return [n_frames // 2]
    return [round(i * (n_frames - 1) / (n_samples - 1)) for i in range(n_samples)]


def _draw_frame_label(image: Image.Image, label: str) -> Image.Image:
    """Draw a compact frame label so grid reading order is explicit."""

    from PIL import ImageDraw

    out = image.copy()
    draw = ImageDraw.Draw(out)
    x0, y0 = 3, 3
    x1, y1 = x0 + max(44, len(label) * 7), y0 + 16
    draw.rectangle((x0, y0, x1, y1), fill=(0, 0, 0))
    draw.text((x0 + 3, y0 + 2), label, fill=(255, 255, 255))
    return out


def build_keyframe_grid(frames: list[np.ndarray], *, cols: int = 4, rows: int = 4) -> tuple[Image.Image, list[int]]:
    """Compatibility helper: uniformly sample one grid from the cine."""

    n = cols * rows
    idx = uniform_frame_indices(len(frames), n)
    picked = [frames[i] for i in idx]
    h, w = picked[0].shape[:2]
    grid = Image.new("RGB", (w * cols, h * rows), color=(0, 0, 0))
    for k, frame in enumerate(picked):
        r = k // cols
        c = k % cols
        cell = Image.fromarray(frame[..., :3].astype(np.uint8))
        cell = _draw_frame_label(cell, f"f{idx[k]}")
        grid.paste(cell, (c * w, r * h))
    return grid, idx


def build_full_frame_grids(
    frames: list[np.ndarray],
    *,
    cols: int = 4,
    rows: int = 4,
) -> list[tuple[Image.Image, list[int]]]:
    """Pack all frames into one or more grids without dropping frames."""

    if not frames:
        return []
    frames_per_grid = cols * rows
    h, w = frames[0].shape[:2]
    grids: list[tuple[Image.Image, list[int]]] = []
    for start in range(0, len(frames), frames_per_grid):
        end = min(start + frames_per_grid, len(frames))
        frame_indices = list(range(start, end))
        grid = Image.new("RGB", (w * cols, h * rows), color=(0, 0, 0))
        for pos, frame_index in enumerate(frame_indices):
            r = pos // cols
            c = pos % cols
            cell = Image.fromarray(frames[frame_index][..., :3].astype(np.uint8))
            cell = _draw_frame_label(cell, f"f{frame_index}")
            grid.paste(cell, (c * w, r * h))
        grids.append((grid, frame_indices))
    return grids


def build_adjacent_pair_image(
    frames: list[np.ndarray],
    first_index: int,
    *,
    direction: Literal["horizontal", "vertical"] = "horizontal",
) -> Image.Image:
    """Build one image containing frame[i] and frame[i+1]."""

    if first_index < 0 or first_index >= len(frames) - 1:
        raise DicomAdapterError(f"Invalid adjacent pair index {first_index} for {len(frames)} frames.")
    first = Image.fromarray(frames[first_index][..., :3].astype(np.uint8))
    second = Image.fromarray(frames[first_index + 1][..., :3].astype(np.uint8))
    first = _draw_frame_label(first, f"f{first_index}")
    second = _draw_frame_label(second, f"f{first_index + 1}")
    if direction == "horizontal":
        pair = Image.new("RGB", (first.width + second.width, max(first.height, second.height)), color=(0, 0, 0))
        pair.paste(first, (0, 0))
        pair.paste(second, (first.width, 0))
        return pair
    pair = Image.new("RGB", (max(first.width, second.width), first.height + second.height), color=(0, 0, 0))
    pair.paste(first, (0, 0))
    pair.paste(second, (0, first.height))
    return pair


# --------------------------------------------------------------------------- #
# Captioning                                                                  #
# --------------------------------------------------------------------------- #


def caption_for_still(mode: USMode) -> str:
    base = {
        USMode.PW_DOPPLER: (
            "Static PW (pulsed-wave) Doppler spectrum. The horizontal axis is time and the "
            "vertical axis is blood-flow velocity (cm/s); the image is not a 2D anatomical view."
        ),
        USMode.CW_DOPPLER: (
            "Static CW (continuous-wave) Doppler spectrum. Horizontal axis is time, vertical axis "
            "is blood-flow velocity (cm/s)."
        ),
        USMode.M_MODE: (
            "M-mode trace. Horizontal axis is time; vertical axis is depth along a single scan line. "
            "Read horizontally to see wall motion over the cardiac cycle."
        ),
        USMode.B_MODE_WITH_DOPPLER: (
            "Dual-panel echocardiographic frame: 2D B-mode image on one side, PW/CW Doppler "
            "spectrum (time vs. velocity) on the other."
        ),
        USMode.B_MODE_WITH_M_MODE: (
            "Dual-panel frame: 2D B-mode image with an M-mode trace along a scan line."
        ),
        USMode.COLOR_DOPPLER: (
            "2D B-mode ultrasound frame with a colour-flow Doppler overlay."
        ),
        USMode.B_MODE: (
            "Static 2D B-mode ultrasound frame."
        ),
        USMode.UNKNOWN: "Static ultrasound frame.",
    }
    return base.get(mode, base[USMode.UNKNOWN])


def caption_for_cine(mode: USMode, fps: float | None, n_frames: int, duration_s: float | None) -> str:
    fps_txt = f"{fps:.1f} fps" if fps else "unknown fps"
    dur_txt = f"{duration_s:.2f}s" if duration_s else "unknown duration"
    base = {
        USMode.B_MODE: "Cardiac ultrasound cine (2D B-mode).",
        USMode.COLOR_DOPPLER: "Cardiac ultrasound cine with colour-flow Doppler overlay.",
        USMode.B_MODE_WITH_DOPPLER: "Cine of a dual-panel B-mode + Doppler spectrum echocardiographic view.",
        USMode.B_MODE_WITH_M_MODE: "Cine of a B-mode + M-mode dual-panel view.",
        USMode.M_MODE: "M-mode ultrasound cine.",
        USMode.PW_DOPPLER: "PW Doppler cine.",
        USMode.CW_DOPPLER: "CW Doppler cine.",
        USMode.UNKNOWN: "Ultrasound cine.",
    }
    core = base.get(mode, base[USMode.UNKNOWN])
    return f"{core} {n_frames} frames at {fps_txt} ({dur_txt}); represented as an MP4 video_url by default."


# --------------------------------------------------------------------------- #
# Per-DICOM processing                                                        #
# --------------------------------------------------------------------------- #


_VENDOR_STILL_BLACKOUT: dict[str, tuple[int, int]] = {
    # Rows to blackout at the top / bottom of a single-frame US still for each
    # vendor's typical burned-in UI. Numbers come from inspecting sample frames
    # (screen fraction * typical image height for that vendor's export size).
    # Fall through order: longest prefix first, so specific model families beat
    # the corporate umbrella.
    "GE VINGMED ULTRASOUND": (40, 15),
    "GE HEALTHCARE": (40, 15),
    "GE MEDICAL SYSTEMS": (40, 15),
    "PHILIPS MEDICAL SYSTEMS": (60, 25),
    "PHILIPS": (60, 25),
    "SIEMENS ULTRASOUND": (55, 20),
    "SIEMENS HEALTHINEERS": (55, 20),
    "SIEMENS": (55, 20),
    "TOSHIBA": (50, 20),
    "CANON MEDICAL SYSTEMS": (50, 20),
    "MINDRAY": (55, 20),
    "SAMSUNG MEDISON": (55, 20),
    "HITACHI": (55, 20),
}

_DEFAULT_STILL_BLACKOUT: tuple[int, int] = (40, 15)


def vendor_still_blackout_rows(ds: Dataset) -> tuple[int, int]:
    """Look up (top_rows, bottom_rows) blackout defaults for a US vendor.

    We match ``Manufacturer`` first (its wording is the most stable across
    vendors), then fall back to ``ManufacturerModelName``. Prefix match is
    case-insensitive.
    """

    for source_attr in ("Manufacturer", "ManufacturerModelName"):
        value = str(getattr(ds, source_attr, "") or "").upper().strip()
        if not value:
            continue
        for prefix, rows in _VENDOR_STILL_BLACKOUT.items():
            if value.startswith(prefix):
                return rows
    return _DEFAULT_STILL_BLACKOUT


def process_us_dicom(
    ds: FileDataset,
    path: Path,
    out_dir: Path,
    *,
    prefix: str,
    export_video: bool = True,
    export_keyframe_grid: bool = False,
    export_adjacent_pairs: bool = False,
    keyframe_grid_cols: int = 4,
    keyframe_grid_rows: int = 4,
    adjacent_pair_direction: Literal["horizontal", "vertical"] = "horizontal",
    apply_deidentification: bool = True,
    still_top_blackout_rows: int | None = None,
    still_bottom_blackout_rows: int | None = None,
) -> USRecord:
    """Process ONE US DICOM into either an image record or a video record.

    De-identification strategy (when ``apply_deidentification=True``):

    * Multi-frame cines use temporal-std analysis: pixels whose value never
      changes across frames are burned overlays (patient info, hospital,
      machine parameters, depth ruler). We (a) crop to the dynamic bounding
      box and (b) blackout every static pixel inside that bbox. Together
      these eliminate both border burn-ins and text overlays that overlap
      the fan sector's horizontal extent.
    * Single-frame stills can't use temporal std, so we fall back to a
      content-brightness bbox plus an unconditional top-strip blackout.
      GE / Philips / Siemens / Canon / Mindray each burn patient text
      in slightly different UI heights, so the default row counts are
      picked from ``Manufacturer`` / ``ManufacturerModelName`` via
      ``vendor_still_blackout_rows`` unless the caller overrides them.
    """

    if not is_ultrasound(ds):
        raise DicomAdapterError(f"process_us_dicom called on non-US file: {path}")

    default_top, default_bottom = vendor_still_blackout_rows(ds)
    if still_top_blackout_rows is None:
        still_top_blackout_rows = default_top
    if still_bottom_blackout_rows is None:
        still_bottom_blackout_rows = default_bottom

    mode = classify_us_mode(ds)
    fps = get_us_fps(ds)
    frames = _extract_us_frames_rgb(ds, path)
    n_frames = len(frames)

    bbox: tuple[int, int, int, int] | None = None
    static_masked = False
    if apply_deidentification:
        if n_frames > 1:
            bbox = _dynamic_roi_bbox(frames)
            if bbox is not None:
                frames = _apply_bbox(frames, bbox)
            mask = _static_pixel_mask(frames)
            if mask is not None:
                frames = _apply_static_mask(frames, mask)
                static_masked = True
        else:
            bbox = _content_roi_bbox(frames[0])
            if bbox is not None:
                frames = _apply_bbox(frames, bbox)
            frames = [_blackout_top_strip(frames[0], still_top_blackout_rows)]
            if still_bottom_blackout_rows > 0 and frames[0].shape[0] > still_bottom_blackout_rows:
                frames[0][-still_bottom_blackout_rows:] = 0

    out_dir.mkdir(parents=True, exist_ok=True)
    metadata = _safe_metadata(ds)
    metadata["us_mode"] = mode.value
    metadata["us_region_data_types"] = _region_types(ds)
    metadata["us_color_data_present"] = bool(
        int(getattr(ds, "UltrasoundColorDataPresent", 0) or 0)
    )
    metadata["us_deidentification"] = {
        "applied": apply_deidentification,
        "bbox_xyxy": list(bbox) if bbox else None,
        "static_pixel_mask_applied": static_masked,
        "still_top_blackout_rows": still_top_blackout_rows if n_frames == 1 else 0,
        "still_bottom_blackout_rows": still_bottom_blackout_rows if n_frames == 1 else 0,
        "vendor_manufacturer": str(getattr(ds, "Manufacturer", "") or "").strip(),
        "vendor_default_blackout": list(vendor_still_blackout_rows(ds)),
    }

    if n_frames == 1:
        img = Image.fromarray(frames[0][..., :3].astype(np.uint8))
        out_path = out_dir / f"{prefix}.png"
        img.save(out_path)
        return USRecord(
            kind="image",
            source_path=str(path),
            output_path=str(out_path),
            caption=caption_for_still(mode),
            mode=mode.value,
            num_frames=1,
            metadata=metadata,
            roi_bbox_xyxy=list(bbox) if bbox else None,
        )

    fps_effective = fps or 25.0
    duration = n_frames / fps_effective
    out_video = out_dir / f"{prefix}.mp4"
    grid_path: str | None = None
    grid_paths: list[str] = []
    keyframe_paths: list[str] = []
    adjacent_pair_paths: list[str] = []
    grid_frame_indices: list[list[int]] = []

    if export_video:
        write_cine_mp4(frames, fps=fps_effective, out_path=out_video)

    if export_keyframe_grid:
        for grid_index, (grid, frame_indices) in enumerate(
            build_full_frame_grids(frames, cols=keyframe_grid_cols, rows=keyframe_grid_rows)
        ):
            grid_path_p = out_dir / f"{prefix}_grid{grid_index:03d}.png"
            grid.save(grid_path_p)
            grid_paths.append(str(grid_path_p))
            grid_frame_indices.append(frame_indices)
        grid_path = grid_paths[0] if grid_paths else None

    if export_adjacent_pairs:
        for pair_index in range(max(0, n_frames - 1)):
            pair = build_adjacent_pair_image(frames, pair_index, direction=adjacent_pair_direction)
            pair_path = out_dir / f"{prefix}_pair{pair_index:04d}_f{pair_index:04d}_f{pair_index + 1:04d}.png"
            pair.save(pair_path)
            adjacent_pair_paths.append(str(pair_path))

    metadata["us_full_grid"] = {
        "enabled": export_keyframe_grid,
        "cols": keyframe_grid_cols,
        "rows": keyframe_grid_rows,
        "frames_per_grid": keyframe_grid_cols * keyframe_grid_rows,
        "num_grids": len(grid_paths),
        "frame_indices": grid_frame_indices,
    }
    metadata["us_adjacent_pairs"] = {
        "enabled": export_adjacent_pairs,
        "direction": adjacent_pair_direction,
        "num_pairs": len(adjacent_pair_paths),
    }
    metadata["us_video"] = {
        "enabled": export_video,
        "output_path": str(out_video) if export_video else None,
    }

    return USRecord(
        kind="video",
        source_path=str(path),
        output_path=str(out_video) if export_video else "",
        caption=caption_for_cine(mode, fps_effective, n_frames, duration),
        mode=mode.value,
        num_frames=n_frames,
        fps=fps_effective,
        duration_s=duration,
        keyframe_grid_path=grid_path,
        keyframe_grid_paths=grid_paths,
        keyframe_paths=keyframe_paths,
        adjacent_pair_paths=adjacent_pair_paths,
        metadata=metadata,
        roi_bbox_xyxy=list(bbox) if bbox else None,
    )


# --------------------------------------------------------------------------- #
# Batch entry                                                                 #
# --------------------------------------------------------------------------- #


def process_us_paths(
    paths: Iterable[str | os.PathLike[str]],
    out_dir: str | os.PathLike[str],
    *,
    export_video: bool = True,
    export_keyframe_grid: bool = False,
    export_adjacent_pairs: bool = False,
    keyframe_grid_cols: int = 4,
    keyframe_grid_rows: int = 4,
    adjacent_pair_direction: Literal["horizontal", "vertical"] = "horizontal",
    apply_deidentification: bool = True,
    force: bool = False,
    manifest_name: str = "manifest.json",
) -> tuple[list[USRecord], dict[str, Any]]:
    """Process many US DICOMs, writing artefacts under ``out_dir``."""

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    records: list[USRecord] = []
    errors: list[dict[str, str]] = []

    for i, p in enumerate(sorted(str(x) for x in paths)):
        path = Path(p)
        try:
            ds = _read_dicom(path, force=force)
        except Exception as exc:  # noqa: BLE001
            errors.append({"path": str(path), "error": f"read: {exc}"})
            continue
        if not is_ultrasound(ds):
            errors.append({"path": str(path), "error": "not ultrasound"})
            continue
        try:
            record = process_us_dicom(
                ds,
                path,
                out,
                prefix=f"us_{i:03d}",
                export_video=export_video,
                export_keyframe_grid=export_keyframe_grid,
                export_adjacent_pairs=export_adjacent_pairs,
                keyframe_grid_cols=keyframe_grid_cols,
                keyframe_grid_rows=keyframe_grid_rows,
                adjacent_pair_direction=adjacent_pair_direction,
                apply_deidentification=apply_deidentification,
            )
            records.append(record)
        except Exception as exc:  # noqa: BLE001
            errors.append({"path": str(path), "error": f"process: {exc}"})

    manifest = {
        "num_inputs": len(list(paths)) if hasattr(paths, "__len__") else None,
        "num_records": len(records),
        "num_images": sum(1 for r in records if r.kind == "image"),
        "num_videos": sum(1 for r in records if r.kind == "video"),
        "num_grid_images": sum(len(r.keyframe_grid_paths) for r in records),
        "num_adjacent_pair_images": sum(len(r.adjacent_pair_paths) for r in records),
        "video_export_enabled": export_video,
        "adjacent_pair_export_enabled": export_adjacent_pairs,
        "modes_seen": sorted({r.mode for r in records}),
        "total_source_frames": sum(r.num_frames for r in records),
        "errors": errors,
        "records": [r.to_dict() for r in records],
    }
    with open(out / manifest_name, "w", encoding="utf-8") as h:
        json.dump(manifest, h, indent=2, ensure_ascii=False)
    return records, manifest


def collect_us_dicom_paths(root: str | os.PathLike[str]) -> list[Path]:
    from backend.parsers.dicom.adapter import _collect_dicom_paths  # local import to keep module small
    all_paths = _collect_dicom_paths(root)
    us_paths: list[Path] = []
    for p in all_paths:
        try:
            ds = _read_dicom(p, force=False)
        except Exception:  # noqa: BLE001
            continue
        if is_ultrasound(ds):
            us_paths.append(p)
    return us_paths


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Convert US DICOMs into video-first multimodal records.")
    ap.add_argument("input", help="US DICOM file or directory containing US DICOMs")
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--no-video", action="store_true", help="skip MP4 export for multi-frame US DICOMs")
    ap.add_argument("--enable-grid", action="store_true", help="export full-frame grid PNGs for multi-frame US DICOMs")
    ap.add_argument("--adjacent-pairs", action="store_true", help="export all adjacent frame-pair images")
    ap.add_argument("--grid-cols", type=int, default=4, help="grid columns for full-frame grids")
    ap.add_argument("--grid-rows", type=int, default=4, help="grid rows for full-frame grids")
    ap.add_argument("--pair-direction", choices=["horizontal", "vertical"], default="horizontal")
    ap.add_argument("--no-deid", action="store_true", help="skip auto-crop de-identification")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    root = Path(args.input)
    if root.is_file():
        paths: list[Path] = [root]
    else:
        paths = collect_us_dicom_paths(root)

    records, manifest = process_us_paths(
        paths,
        args.output_dir,
        export_video=not args.no_video,
        export_keyframe_grid=args.enable_grid,
        export_adjacent_pairs=args.adjacent_pairs,
        keyframe_grid_cols=args.grid_cols,
        keyframe_grid_rows=args.grid_rows,
        adjacent_pair_direction=args.pair_direction,
        apply_deidentification=not args.no_deid,
        force=args.force,
    )
    print(json.dumps({k: v for k, v in manifest.items() if k != "records"}, indent=2, ensure_ascii=False))
    print(f"Wrote {len(records)} records to {args.output_dir}")
