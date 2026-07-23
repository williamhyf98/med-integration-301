"""HL7 AnnotatedECG XML 适配器（由 med-mas 二次封装同事贡献的脚本）。

Overview
--------
The FA001 ECG XML files are HL7 aECG-style documents. Each lead stores integer
samples in a ``digits`` element plus ``origin`` and ``scale`` values. The
physical signal is:

    value_uV = origin_uV + digits * scale_uV

This adapter provides three primitives:

* :func:`parse_ecg_xml`               - HL7 aECG XML → :class:`EcgLead` list +
                                          metadata dict（含 sample_interval_s，
                                          num_leads，采样率，波形样点等）
* :func:`render_standard_12lead_ecg`  - :class:`EcgLead` list → 标准 12-lead
                                          ECG 图片 (I/aVR/V1/V4 三行 + long lead II)
* :func:`convert_ecg_xml`             - 完整流水线：遍历 XML 树 → PNG + manifest.json

外部稳定入口在 :mod:`backend.parsers.ecg`，业务代码不建议直接 import 本文件。

铁律
~~~~
- 本模块只做**IO/图像/纯 XML**，不感知 :class:`RawEcgRecord`
- 输出 PNG 使用 25 mm/s × 10 mm/mV 标准约定
- 输入非 aECG XML 抛 ``ValueError("No ECG lead sequences found ...")``；
  上层门面（:func:`backend.parsers.ecg_parser.render_ecg_from_xml_as_image`）
  会捕获后转为 warn log 并返回 None
"""

from __future__ import annotations

import argparse
import json
import math
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont


HL7_NS = {"h": "urn:hl7-org:v3"}
IMAGE_SUFFIX = ".png"
LEAD_CODE_PREFIX = "MDC_ECG_LEAD_"
STANDARD_LAYOUT = [
    ["I", "AVR", "V1", "V4"],
    ["II", "AVL", "V2", "V5"],
    ["III", "AVF", "V3", "V6"],
]


@dataclass(frozen=True)
class EcgLead:
    name: str
    samples_mv: list[float]
    origin_uv: float
    scale_uv: float
    unit: str


@dataclass(frozen=True)
class EcgXmlRecord:
    source_path: str
    output_path: str
    metadata_path: str
    num_leads: int
    samples_per_lead: int
    sampling_frequency_hz: float
    duration_s: float


def parse_ecg_xml(path: str | os.PathLike[str]) -> tuple[list[EcgLead], dict[str, object]]:
    """Parse an HL7 AnnotatedECG XML file into lead waveforms in mV."""

    xml_path = Path(path)
    root = ET.parse(xml_path).getroot()
    sample_interval_s = _sample_interval_seconds(root)

    leads: list[EcgLead] = []
    for sequence in root.findall(".//h:sequence", HL7_NS):
        code = sequence.find("h:code", HL7_NS)
        digits = sequence.find("h:value/h:digits", HL7_NS)
        if code is None or digits is None or not digits.text:
            continue

        raw_code = code.attrib.get("code", "")
        if not raw_code.startswith(LEAD_CODE_PREFIX):
            continue

        lead_name = raw_code.removeprefix(LEAD_CODE_PREFIX)
        origin_node = sequence.find("h:value/h:origin", HL7_NS)
        scale_node = sequence.find("h:value/h:scale", HL7_NS)
        origin_uv = _float_attr(origin_node, "value", default=0.0)
        scale_uv = _float_attr(scale_node, "value", default=1.0)
        unit = scale_node.attrib.get("unit", "uV") if scale_node is not None else "uV"

        integer_samples = [int(value) for value in digits.text.split()]
        samples_mv = [(origin_uv + value * scale_uv) / 1000.0 for value in integer_samples]
        leads.append(
            EcgLead(
                name=lead_name,
                samples_mv=samples_mv,
                origin_uv=origin_uv,
                scale_uv=scale_uv,
                unit=unit,
            )
        )

    if not leads:
        raise ValueError(f"No ECG lead sequences found in XML: {xml_path}")

    samples_per_lead = max(len(lead.samples_mv) for lead in leads)
    sampling_frequency = 1.0 / sample_interval_s if sample_interval_s > 0 else 0.0
    metadata: dict[str, object] = {
        "source_path": str(xml_path),
        "format": "HL7 AnnotatedECG XML",
        "num_leads": len(leads),
        "lead_names": [lead.name for lead in leads],
        "samples_per_lead": samples_per_lead,
        "sample_interval_s": sample_interval_s,
        "sampling_frequency_hz": sampling_frequency,
        "duration_s": samples_per_lead * sample_interval_s,
        "units": "mV",
        "conversion": "mV = (origin_uV + digit * scale_uV) / 1000",
        "lead_calibration": {
            lead.name: {
                "origin_uv": lead.origin_uv,
                "scale_uv": lead.scale_uv,
                "source_unit": lead.unit,
            }
            for lead in leads
        },
    }
    return leads, metadata


def render_standard_12lead_ecg(
    leads: list[EcgLead],
    output_path: str | os.PathLike[str],
    *,
    sample_interval_s: float,
    px_per_mm: int = 4,
    speed_mm_per_s: float = 25.0,
    gain_mm_per_mv: float = 10.0,
    segment_seconds: float = 2.5,
) -> None:
    """Render a 3x4 ECG plus long lead II rhythm strip."""

    lead_map = {lead.name.upper(): lead for lead in leads}
    required = {lead for row in STANDARD_LAYOUT for lead in row}
    missing = sorted(required - set(lead_map))
    if missing:
        raise ValueError(f"Missing leads for standard layout: {missing}")

    px_per_s = speed_mm_per_s * px_per_mm
    px_per_mv = gain_mm_per_mv * px_per_mm
    segment_width = int(round(segment_seconds * px_per_s))
    row_height = 32 * px_per_mm
    left_margin = 18 * px_per_mm
    top_margin = 10 * px_per_mm
    right_margin = 8 * px_per_mm
    bottom_margin = 8 * px_per_mm
    label_gap = 5 * px_per_mm

    width = left_margin + 4 * segment_width + right_margin
    height = top_margin + 4 * row_height + bottom_margin
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()

    _draw_ecg_grid(draw, width, height, px_per_mm)

    for row_index, row in enumerate(STANDARD_LAYOUT):
        baseline_y = top_margin + row_index * row_height + row_height // 2
        for col_index, lead_name in enumerate(row):
            x0 = left_margin + col_index * segment_width
            start_sample = int(round(col_index * segment_seconds / sample_interval_s))
            end_sample = start_sample + int(round(segment_seconds / sample_interval_s))
            samples = lead_map[lead_name].samples_mv[start_sample:end_sample]
            draw.text((x0 + 2, baseline_y - label_gap), _display_lead_name(lead_name), fill=(0, 0, 0), font=font)
            _draw_waveform(draw, samples, x0, baseline_y, sample_interval_s, px_per_s, px_per_mv)

    # Long lead II rhythm strip across the full 10 seconds.
    baseline_y = top_margin + 3 * row_height + row_height // 2
    long_samples = lead_map["II"].samples_mv
    draw.text((left_margin + 2, baseline_y - label_gap), "II", fill=(0, 0, 0), font=font)
    _draw_waveform(draw, long_samples, left_margin, baseline_y, sample_interval_s, px_per_s, px_per_mv)

    # Calibration pulse: 1 mV high, 200 ms wide.
    cal_x = 4 * px_per_mm
    cal_y = top_margin + row_height // 2
    cal_w = int(round(0.2 * px_per_s))
    cal_h = int(round(1.0 * px_per_mv))
    draw.line(
        [
            (cal_x, cal_y),
            (cal_x, cal_y - cal_h),
            (cal_x + cal_w, cal_y - cal_h),
            (cal_x + cal_w, cal_y),
        ],
        fill=(0, 0, 0),
        width=2,
    )
    draw.text((cal_x, cal_y + 4), "25 mm/s  10 mm/mV", fill=(0, 0, 0), font=font)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)


def convert_ecg_xml(
    xml_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str],
    *,
    metadata_name: str = "metadata.json",
    source_root: str | os.PathLike[str] | None = None,
) -> dict[str, object]:
    """Convert ECG XML files to PNGs while mirroring the input directory tree."""

    paths = _collect_xml_paths(xml_input)
    if not paths:
        raise FileNotFoundError(f"No XML files found in: {xml_input}")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    root = Path(source_root).resolve(strict=False) if source_root is not None else _source_tree_root(xml_input)
    records: list[dict[str, object]] = []
    records_by_image_dir: dict[Path, list[dict[str, object]]] = {}
    errors: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []

    for index, path in enumerate(paths):
        try:
            leads, metadata = parse_ecg_xml(path)
            sample_interval_s = float(metadata["sample_interval_s"])
            relative_parent = _relative_parent_for_output(path, root)
            image_dir = out / relative_parent / "Image"
            output_path = image_dir / f"{path.stem}_ecg{IMAGE_SUFFIX}"
            render_standard_12lead_ecg(leads, output_path, sample_interval_s=sample_interval_s)
            record = {
                "source_path": str(path),
                "output_path": str(output_path),
                "relative_source_dir": str(relative_parent),
                "image_index": index,
                **metadata,
            }
            records.append(record)
            records_by_image_dir.setdefault(image_dir, []).append(record)
        except ValueError as exc:
            if "No ECG lead sequences found" in str(exc):
                skipped.append({"source_path": str(path), "reason": "not_ecg_xml"})
            else:
                errors.append({"source_path": str(path), "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            errors.append({"source_path": str(path), "error": str(exc)})

    image_metadata_outputs: dict[str, dict[str, object]] = {}
    for image_dir, rows in records_by_image_dir.items():
        payload = {
            "kind": "image",
            "directory": str(image_dir),
            "num_images": len(rows),
            "images": rows,
        }
        image_dir.mkdir(parents=True, exist_ok=True)
        image_metadata_path = image_dir / metadata_name
        with open(image_metadata_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        image_metadata_outputs[str(image_dir)] = {
            "metadata_path": str(image_metadata_path),
            "num_images": len(rows),
        }

    manifest = {
        "input": _input_summary(xml_input),
        "source_root": str(root),
        "output_dir": str(out),
        "layout": "mirror_tree",
        "num_input_xml": len(paths),
        "num_output_images": len(records),
        "num_skipped_non_ecg_xml": len(skipped),
        "image_metadata_outputs": image_metadata_outputs,
        "records": records,
        "skipped": skipped,
        "errors": errors,
        "notes": [
            "XML is parsed as HL7 AnnotatedECG/aECG.",
            "Output directories mirror the input directory tree below source_root.",
            "ECG image uses 25 mm/s and 10 mm/mV rendering conventions.",
        ],
    }
    metadata_path = out / metadata_name
    with open(metadata_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
    manifest["metadata_path"] = str(metadata_path)
    return manifest


def _draw_ecg_grid(draw: ImageDraw.ImageDraw, width: int, height: int, px_per_mm: int) -> None:
    small = px_per_mm
    large = 5 * px_per_mm
    small_color = (255, 220, 220)
    large_color = (240, 150, 150)
    for x in range(0, width, small):
        color = large_color if x % large == 0 else small_color
        draw.line([(x, 0), (x, height)], fill=color, width=1)
    for y in range(0, height, small):
        color = large_color if y % large == 0 else small_color
        draw.line([(0, y), (width, y)], fill=color, width=1)


def _draw_waveform(
    draw: ImageDraw.ImageDraw,
    samples_mv: list[float],
    x0: int,
    baseline_y: int,
    sample_interval_s: float,
    px_per_s: float,
    px_per_mv: float,
) -> None:
    if len(samples_mv) < 2:
        return
    points = [
        (
            int(round(x0 + index * sample_interval_s * px_per_s)),
            int(round(baseline_y - value_mv * px_per_mv)),
        )
        for index, value_mv in enumerate(samples_mv)
    ]
    # Clip pathological points to keep rendering stable.
    clipped = [(x, max(-10000, min(10000, y))) for x, y in points if math.isfinite(y)]
    if len(clipped) >= 2:
        draw.line(clipped, fill=(0, 0, 0), width=2, joint="curve")


def _sample_interval_seconds(root: ET.Element) -> float:
    increment = root.find('.//h:code[@code="TIME_ABSOLUTE"]/../h:value/h:increment', HL7_NS)
    if increment is not None:
        value = _float_attr(increment, "value", default=0.002)
        unit = increment.attrib.get("unit", "s").lower()
        if unit in {"ms", "millisecond", "milliseconds"}:
            return value / 1000.0
        return value
    return 0.002


def _float_attr(node: ET.Element | None, name: str, *, default: float) -> float:
    if node is None:
        return default
    try:
        return float(node.attrib.get(name, default))
    except (TypeError, ValueError):
        return default


def _display_lead_name(name: str) -> str:
    mapping = {"AVR": "aVR", "AVL": "aVL", "AVF": "aVF"}
    return mapping.get(name.upper(), name)


def _collect_xml_paths(xml_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> list[Path]:
    if isinstance(xml_input, (str, os.PathLike)):
        root = Path(xml_input)
        if root.is_file() and root.suffix.lower() == ".xml":
            return [root]
        if root.is_dir():
            return sorted(path for path in root.rglob("*.xml") if path.is_file())
        return []
    return sorted(Path(path) for path in xml_input if Path(path).is_file() and Path(path).suffix.lower() == ".xml")


def _source_tree_root(xml_input: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> Path:
    if isinstance(xml_input, (str, os.PathLike)):
        root = Path(xml_input).resolve(strict=False)
        return root if root.is_dir() else root.parent

    paths = [Path(path).resolve(strict=False) for path in xml_input]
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


def _input_summary(xml_input: object) -> object:
    if isinstance(xml_input, (str, os.PathLike)):
        return str(xml_input)
    return [str(path) for path in xml_input]


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert HL7 AnnotatedECG XML files to ECG waveform PNGs.")
    parser.add_argument("xml_input", help="XML file or directory containing ECG XML files")
    parser.add_argument("--output-dir", required=True, help="Directory for ECG PNGs and metadata.json")
    parser.add_argument("--source-root", default=None, help="Root used to mirror relative input paths")
    args = parser.parse_args()

    manifest = convert_ecg_xml(args.xml_input, args.output_dir, source_root=args.source_root)
    print(json.dumps({k: v for k, v in manifest.items() if k != "records"}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()


__all__ = [
    "EcgLead",
    "EcgXmlRecord",
    "HL7_NS",
    "LEAD_CODE_PREFIX",
    "STANDARD_LAYOUT",
    "parse_ecg_xml",
    "render_standard_12lead_ecg",
    "convert_ecg_xml",
]
