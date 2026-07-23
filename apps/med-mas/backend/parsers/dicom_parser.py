"""
backend.parsers.dicom_parser
----------------------------

DICOM 门面（Facade）。对外保持旧签名不变：

    parse_file(path)      -> Optional[Dict[str, Any]]     # 单文件元数据字典
    parse_directory(dir)  -> List[RawDicomSeries]         # 目录 → series 列表

内部行为
~~~~~~~~
- **仅元数据**：``parse_file`` / 旧 ``parse_directory`` 只用 ``pydicom.dcmread(stop_before_pixels=True)``
- **含图片资产**：新入口 ``convert_bundle`` 走 :mod:`backend.parsers.dicom`
  子包（同事的多模态适配器）产出 PNG + manifest，并按 :class:`DicomProcessingSettings`
  的预算做上下文裁剪。所有资产落到 ``<output_dir>/<patient_id>/<sop_uid>.png``
  形式，按 SOPInstanceUID 稳定命名，天然缓存。

铁律
~~~~
- 视频（``us_export_video``）默认 **打开**；超声多帧同时导出 MP4 与
  keyframe grid PNG，MP4 供 vLLM 多模态判读、grid 作静态兜底
- 图片本体永远不进 :class:`PatientState`；只存 :class:`DicomImageAsset.path`
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import pydicom
from pydicom.errors import InvalidDicomError

from backend.core.config import get_settings
from backend.core.state import (
    DicomImageAsset,
    DicomVideoAsset,
    RawDicomSeries,
)
from backend.utils.logger import get_logger

logger = get_logger(__name__)


# 可提取的常用 DICOM 元数据字段。允许缺失。
_META_FIELDS = (
    "Modality",
    "StudyDescription",
    "SeriesDescription",
    "BodyPartExamined",
    "StudyDate",
    "SeriesDate",
    "AcquisitionDate",
    "StudyTime",
    "Manufacturer",
    "ManufacturerModelName",
    "InstitutionName",
    "SliceThickness",
    "KVP",
    "PixelSpacing",
    "Rows",
    "Columns",
    "SamplesPerPixel",
    "PhotometricInterpretation",
)


# ---------------------------------------------------------------------------
# 旧公开 API（保留向后兼容）
# ---------------------------------------------------------------------------
def parse_file(path: Union[str, Path]) -> Optional[Dict[str, Any]]:
    """解析单个 DICOM 文件，返回元数据字典或 None。"""

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"DICOM file not found: {p}")

    try:
        ds = pydicom.dcmread(str(p), stop_before_pixels=True, force=False)
    except InvalidDicomError as exc:
        logger.warning(
            "dicom_parser.invalid",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "dicom_parser.read failed",
            extra={"path": str(p), "exc_type": type(exc).__name__, "exc": str(exc)[:200]},
        )
        return None

    series_uid = _safe_str(ds.get("SeriesInstanceUID"))
    if not series_uid:
        series_uid = f"path:{p.parent.name}/{ds.get('SeriesNumber', 'na')}"

    meta: Dict[str, Any] = {}
    for name in _META_FIELDS:
        v = ds.get(name)
        if v is not None and v != "":
            meta[name] = _safe_str(v) if hasattr(v, "value") else _to_jsonable(v)

    meta.setdefault("StudyInstanceUID", _safe_str(ds.get("StudyInstanceUID")))
    meta.setdefault("SOPInstanceUID", _safe_str(ds.get("SOPInstanceUID")))
    meta.setdefault("SeriesNumber", _safe_str(ds.get("SeriesNumber")))

    modality = _safe_str(ds.get("Modality")) or "UNKNOWN"
    body_part = _safe_str(ds.get("BodyPartExamined"))

    return {
        "series_uid": series_uid,
        "modality": modality,
        "body_part": body_part,
        "meta": meta,
        "path": str(p),
        "study_uid": meta.get("StudyInstanceUID"),
        "series_description": meta.get("SeriesDescription"),
        "manufacturer": meta.get("Manufacturer"),
    }


def parse_directory(dir_path: Union[str, Path]) -> List[RawDicomSeries]:
    """遍历目录中所有 .dcm 文件，按 SeriesInstanceUID 分组，返回 series 列表。

    ⚠️ 此入口 **只返回元数据**，不生成图片资产。若需要图片，请调用
    :func:`convert_bundle`（推荐由 Orchestrator 使用）。
    """

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        raise FileNotFoundError(f"directory not found: {d}")
    grouped: Dict[str, Dict[str, Any]] = {}
    grouped_paths: Dict[str, List[str]] = defaultdict(list)
    n_files = 0
    n_dropped = 0

    for path in sorted(d.rglob("*.dcm")):
        n_files += 1
        parsed = parse_file(path)
        if parsed is None:
            n_dropped += 1
            continue
        uid = parsed["series_uid"]
        grouped_paths[uid].append(parsed["path"])
        if uid not in grouped:
            grouped[uid] = parsed

    series_list: List[RawDicomSeries] = []
    for uid, first in grouped.items():
        meta = dict(first["meta"])
        meta["instance_count"] = len(grouped_paths[uid])
        series_list.append(
            RawDicomSeries(
                series_id=uid,
                modality=first["modality"],
                body_part=first.get("body_part"),
                meta=meta,
                source_path=str(d),
                study_uid=first.get("study_uid"),
                series_description=first.get("series_description"),
                manufacturer=first.get("manufacturer"),
            )
        )

    logger.info(
        "dicom_parser.directory done",
        extra={
            "dir": str(d),
            "n_files": n_files,
            "n_dropped": n_dropped,
            "n_series": len(series_list),
            "modalities": sorted({s.modality for s in series_list}),
        },
    )
    return series_list


# ---------------------------------------------------------------------------
# 新入口：convert_bundle —— 元数据 + 图片资产 + 元信息 caption
# ---------------------------------------------------------------------------
def convert_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
) -> List[RawDicomSeries]:
    """把一个病人 DICOM 目录 → 完整 RawDicomSeries 列表（含 image_assets）。

    - 输出目录默认取 :attr:`DicomProcessingSettings.output_dir`；每病人一个子目录
    - 走同事的 :func:`backend.parsers.dicom.dicom_to_multimodal_bundle`
      + :func:`prepare_bundle_for_context` 按 vLLM 上下文预算裁剪
    - 视频默认 **启用**（``us_export_video=true``）；超声多帧同时导出 MP4
      与 keyframe grid PNG
    - 图片按 series 分组挂到 :class:`RawDicomSeries.image_assets`
    - **缓存**：若目标目录已存在 ``multimodal_manifest.json`` 且 ``force=False``，
      直接读回不重复转换

    Parameters
    ----------
    dir_path:
        病人的 DICOM 根目录（例如 ``data/FA001/110000_01_01_0001/医学影像``）
    patient_id:
        病人标识；用于组织输出目录
    output_dir:
        覆盖默认输出根目录
    force:
        True 时强制重新转换（跳过缓存）
    """

    from backend.parsers.dicom import (
        DicomAdapterError,
        dicom_to_multimodal_bundle,
        prepare_bundle_for_context,
    )

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        raise FileNotFoundError(f"directory not found: {d}")

    settings = get_settings().dicom
    out_root = Path(output_dir or settings.output_dir)

    # 同一 patient_id 若来自多个源目录（例如 X光/ 与 超声影像/ 分别调用），
    # 需要区分缓存；把 src_dir 的绝对路径 sha1 前缀作为子目录后缀。
    src_hash = hashlib.sha1(str(d.resolve()).encode("utf-8")).hexdigest()[:8]
    patient_out = out_root / _safe_dirname(patient_id) / f"src_{src_hash}"
    manifest_path = patient_out / "multimodal_manifest.json"

    # 缓存命中：直接读回
    if manifest_path.exists() and not force:
        import json
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            logger.info(
                "dicom_parser.convert_bundle cache hit",
                extra={"patient_id": patient_id, "manifest": str(manifest_path)},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "dicom_parser.convert_bundle cache read failed, regenerating",
                extra={"exc": str(exc)[:200]},
            )
            manifest = None
    else:
        manifest = None

    if manifest is None:
        patient_out.mkdir(parents=True, exist_ok=True)
        try:
            manifest = dicom_to_multimodal_bundle(
                d,
                patient_out,
                us_export_video=settings.us_export_video,
                us_export_keyframe_grid=settings.us_export_grid,
                us_export_adjacent_pairs=False,
                us_grid_cols=settings.us_grid_cols,
                us_grid_rows=settings.us_grid_rows,
                max_frames_per_non_us=settings.max_frames_per_non_us,
            )
            logger.info(
                "dicom_parser.convert_bundle done",
                extra={
                    "patient_id": patient_id,
                    "input_dir": str(d),
                    "output_dir": str(patient_out),
                    "num_us_records": manifest.get("num_us_records"),
                    "num_non_us_records": manifest.get("num_non_us_records"),
                    "num_images": manifest.get("num_images"),
                    "n_errors": len(manifest.get("errors", [])),
                },
            )
        except DicomAdapterError as exc:
            logger.error(
                "dicom_parser.convert_bundle failed",
                extra={"patient_id": patient_id, "exc": str(exc)[:400]},
            )
            return []

    # 预算裁剪（当前只影响单张 resize，不抽 series）
    try:
        prepared = prepare_bundle_for_context(
            manifest,
            max_context_tokens=settings.max_context_tokens,
            reserved_text_tokens=settings.reserved_text_tokens,
            reserved_output_tokens=settings.reserved_output_tokens,
            safety_margin_tokens=settings.safety_margin_tokens,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "dicom_parser.prepare_bundle failed",
            extra={"exc_type": type(exc).__name__, "exc": str(exc)[:200]},
        )
        prepared = None

    # 把 manifest.records 按 SeriesInstanceUID 分组 → RawDicomSeries
    return _build_series_from_manifest(d, manifest, prepared)


# ---------------------------------------------------------------------------
# 内部：manifest → List[RawDicomSeries]
# ---------------------------------------------------------------------------
def _build_series_from_manifest(
    source_dir: Path,
    manifest: Dict[str, Any],
    prepared: Optional[Any],
) -> List[RawDicomSeries]:
    """把 dicom_to_multimodal_bundle 的 records 按 source_path 反查 DICOM
    元数据，并按 SeriesInstanceUID 分组成 :class:`RawDicomSeries`。"""

    records = manifest.get("records", [])
    if not records:
        return []

    # 预备：对 prepared 中的 image 记录建立 path → prepared_size 索引
    prepared_size_by_path: Dict[str, Any] = {}
    if prepared is not None:
        for r in getattr(prepared, "image_records", []) or []:
            path = r.get("output_path")
            if path:
                prepared_size_by_path[path] = r.get("prepared_size")

    # 按 source_path 分组 records
    records_by_source: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        src = r.get("source_path")
        if src:
            records_by_source[src].append(r)

    # 逐个 DICOM 源文件读一次元数据 → 组 series
    series_map: Dict[str, RawDicomSeries] = {}
    dropped_records = 0
    for src, rs in records_by_source.items():
        first_meta = parse_file(src)
        if first_meta is None:
            dropped_records += len(rs)
            continue
        series_uid = first_meta["series_uid"]

        # 构造/累加 series
        if series_uid not in series_map:
            meta = dict(first_meta["meta"])
            meta.setdefault("instance_count", 0)
            series_map[series_uid] = RawDicomSeries(
                series_id=series_uid,
                modality=first_meta["modality"],
                body_part=first_meta.get("body_part"),
                meta=meta,
                source_path=str(source_dir),
                study_uid=first_meta.get("study_uid"),
                series_description=first_meta.get("series_description"),
                manufacturer=first_meta.get("manufacturer"),
            )

        ser = series_map[series_uid]

        # 把这个源文件所有的 records 转成 image/video assets
        for r in rs:
            kind = r.get("kind")
            output_path = r.get("output_path")
            if not output_path:
                continue

            if kind == "video":
                # 当前默认关闭；若有历史记录仍能读回
                ser.video_assets.append(
                    DicomVideoAsset(
                        path=output_path,
                        caption=r.get("caption"),
                        num_frames=int(r.get("num_frames") or 0),
                        fps=r.get("fps"),
                        frames_to_sample=r.get("frames_to_sample"),
                        source_dicom_path=src,
                    )
                )
                continue

            # kind == "image"
            us_mode = r.get("mode") if r.get("mode") not in {None, "ultrasound"} else None
            asset = DicomImageAsset(
                path=output_path,
                kind=_infer_image_kind(r),
                caption=r.get("caption"),
                frame_index=r.get("frame_index"),
                modality_category=r.get("modality_category") or _modality_to_category(ser.modality),
                us_mode=us_mode,
                window_name=r.get("window"),
                size=prepared_size_by_path.get(output_path),
                source_dicom_path=src,
            )
            ser.image_assets.append(asset)

            # 额外：US Grid 图（同事的 US 记录里可能带 keyframe_grid_paths）
            for grid_path in r.get("keyframe_grid_paths") or []:
                ser.image_assets.append(
                    DicomImageAsset(
                        path=grid_path,
                        kind="grid",
                        caption=(
                            f"Ultrasound cine keyframe grid ({ser.series_id[:20]}...). "
                            "Read frames left-to-right, top-to-bottom."
                        ),
                        modality_category="ultrasound",
                        us_mode=us_mode,
                        source_dicom_path=src,
                    )
                )

        # 更新 instance_count（累加 image + video 的总条数）
        ser.meta["instance_count"] = len(ser.image_assets) + len(ser.video_assets)

    series_list = list(series_map.values())
    logger.info(
        "dicom_parser.bundle → series",
        extra={
            "n_records_in": len(records),
            "n_series": len(series_list),
            "n_images_total": sum(len(s.image_assets) for s in series_list),
            "n_videos_total": sum(len(s.video_assets) for s in series_list),
            "dropped_records": dropped_records,
        },
    )
    return series_list


def _infer_image_kind(record: Dict[str, Any]) -> str:
    """从 record 里推断 image kind: still / grid / keyframe。"""

    path = (record.get("output_path") or "").lower()
    if "grid" in path:
        return "grid"
    if "keyframe" in path:
        return "keyframe"
    return "still"


def _modality_to_category(modality: str) -> str:
    m = (modality or "").upper()
    if m == "US":
        return "ultrasound"
    if m in {"CR", "DX", "DR", "RF", "XA"}:
        return "X-ray"
    if m == "MG":
        return "mammography"
    if m == "CT":
        return "CT"
    if m in {"MR", "MRI"}:
        return "MRI"
    if m in {"PT", "PET"}:
        return "PET"
    if m == "NM":
        return "nuclear_medicine"
    if m in {"ECG", "WAVEFORM"}:
        return "ECG"
    return "other"


def _safe_dirname(name: str) -> str:
    """把 patient_id 转为文件系统安全的目录名。"""

    return "".join(c if c.isalnum() or c in {"-", "_", "."} else "_" for c in str(name)) or "unknown"


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _safe_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    try:
        s = str(value).strip()
        return s if s else None
    except Exception:  # noqa: BLE001
        return None


def _to_jsonable(v: Any) -> Any:
    """把 pydicom 特殊类型（DA/TM/MultiValue 等）转为 JSON 可序列化基础类型。"""

    try:
        if hasattr(v, "value"):
            v = v.value
        if isinstance(v, (bytes, bytearray)):
            return f"<{len(v)} bytes>"
        if isinstance(v, (list, tuple)):
            return [_to_jsonable(x) for x in v]
        if isinstance(v, (int, float, bool)):
            return v
        return str(v)
    except Exception:  # noqa: BLE001
        return repr(v)


__all__ = ["parse_file", "parse_directory", "convert_bundle"]
