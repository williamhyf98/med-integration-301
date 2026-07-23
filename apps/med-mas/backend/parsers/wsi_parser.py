"""
backend.parsers.wsi_parser
--------------------------

WSI 门面（Facade）。参考 :mod:`backend.parsers.dicom_parser` 的
``convert_bundle`` 设计，对上层（Orchestrator / diagnosis_service）提供
统一的入口：

    convert_wsi_bundle(dir_path, patient_id) -> List[RawDicomSeries]

内部行为
~~~~~~~~
- 调 :func:`backend.parsers.wsi.export_wsi_images` 生成缩略图 + level 缩略图
  + associated 图 + ``metadata.json``
- 落盘目录：``<WsiProcessingSettings.output_dir>/<patient_id>/wsi_src_<sha1>/``
  （sha1 前 8 位为源目录路径的哈希，避免同一 patient 多次调用互相覆盖）
- 缓存命中：目录下 ``metadata.json`` 已存在且 ``force=False`` → 直接读回
- 结果映射：每张 WSI → 1 条 :class:`RawDicomSeries`
  （``modality="WSI"``），image_assets 指向 Image/*.png（thumbnail + 各
  level 缩略图 + associated 图），供 vision_specialist 判读

不做的事
~~~~~~~~
- 不切 tile / 不导出原分辨率（体量大，首版避免 OOM）
- 不做染色/病灶检测（交给 VLM）
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from backend.core.config import get_settings
from backend.core.state import DicomImageAsset, RawDicomSeries
from backend.parsers.wsi import export_wsi_images
from backend.utils.logger import get_logger

logger = get_logger(__name__)


WSI_MODALITY = "WSI"
WSI_MANIFEST_NAME = "metadata.json"


# ---------------------------------------------------------------------------
# 门面：convert_wsi_bundle
# ---------------------------------------------------------------------------
def convert_wsi_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
) -> List[RawDicomSeries]:
    """把一个含 .svs/.ndpi 的目录转成 RawDicomSeries 列表。

    Parameters
    ----------
    dir_path:
        含 WSI 文件的目录（可递归含子目录）。若目录里 **没有** .svs/.ndpi
        直接返回空列表（不 raise），便于上层无脑调用。
    patient_id:
        病人标识；用于组织输出目录。
    output_dir:
        覆盖默认输出根目录（默认 ``data/derived/wsi``）。
    force:
        True 时强制重跑 export_wsi_images（跳过缓存）。

    Returns
    -------
    List[RawDicomSeries]:
        每张 WSI 一条 series，``modality="WSI"``；image_assets 指向已
        落盘的 PNG（首张 thumbnail 优先），供 vision_specialist_agent
        直接消费。
    """

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        raise FileNotFoundError(f"directory not found: {d}")

    # 快速探测：目录里有 WSI 才走 adapter，否则直接返回
    has_wsi = any(
        p.suffix.lower() in (".svs", ".ndpi")
        for p in d.rglob("*") if p.is_file()
    )
    if not has_wsi:
        return []

    settings = get_settings().wsi
    out_root = Path(output_dir or settings.output_dir)

    # 同一 patient_id 若从多个源目录调用（少见但可能），按源路径 sha1 隔离缓存
    src_hash = hashlib.sha1(str(d.resolve()).encode("utf-8")).hexdigest()[:8]
    patient_out = out_root / _safe_dirname(patient_id) / f"wsi_src_{src_hash}"
    manifest_path = patient_out / WSI_MANIFEST_NAME

    manifest: Optional[Dict[str, Any]] = None
    if manifest_path.exists() and not force:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            logger.info(
                "wsi_parser.convert_bundle cache hit",
                extra={"patient_id": patient_id, "manifest": str(manifest_path)},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "wsi_parser.convert_bundle cache read failed, regenerating",
                extra={"exc": str(exc)[:200]},
            )
            manifest = None

    if manifest is None:
        patient_out.mkdir(parents=True, exist_ok=True)
        try:
            manifest = export_wsi_images(
                d,
                patient_out,
                thumbnail_max_size=settings.thumbnail_max_size,
                level_thumbnail_max_size=settings.level_thumbnail_max_size,
                export_level_thumbnails=settings.export_level_thumbnails,
                export_original_levels=False,     # 首版永不导原分辨率
                export_associated_images=settings.export_associated_images,
                metadata_name=WSI_MANIFEST_NAME,
            )
            logger.info(
                "wsi_parser.convert_bundle done",
                extra={
                    "patient_id": patient_id,
                    "input_dir": str(d),
                    "output_dir": str(patient_out),
                    "num_input_slides": manifest.get("num_input_slides"),
                    "num_output_slides": manifest.get("num_output_slides"),
                    "n_errors": len(manifest.get("errors", [])),
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "wsi_parser.convert_bundle failed",
                extra={"patient_id": patient_id, "exc": str(exc)[:400]},
            )
            return []

    return _build_series_from_manifest(d, manifest)


# ---------------------------------------------------------------------------
# 内部：manifest → List[RawDicomSeries]
# ---------------------------------------------------------------------------
def _build_series_from_manifest(
    source_dir: Path,
    manifest: Dict[str, Any],
) -> List[RawDicomSeries]:
    """把 export_wsi_images 的 records 转成 RawDicomSeries 列表。"""

    records = manifest.get("records") or []
    if not records:
        return []

    series_list: List[RawDicomSeries] = []
    for rec in records:
        src_path = rec.get("source_path") or ""
        thumbnail_path = rec.get("thumbnail_path")
        wsi_fmt = rec.get("format") or "WSI"
        levels = rec.get("levels") or []
        associated = rec.get("associated_images") or []
        props = rec.get("properties") or {}

        # 稳定 series_id：sha1(source_path) 前 12 位，前缀 wsi_
        sid = f"wsi_{hashlib.sha1(src_path.encode('utf-8')).hexdigest()[:12]}"

        # 组织 image_assets：thumbnail 优先 + 每 level 缩略图 + associated 图
        image_assets: List[DicomImageAsset] = []
        stem = Path(src_path).stem

        if thumbnail_path:
            image_assets.append(
                DicomImageAsset(
                    path=str(thumbnail_path),
                    kind="still",
                    caption=(
                        f"Whole-slide image thumbnail ({wsi_fmt}, source: {stem})."
                    ),
                    modality_category="pathology",
                    source_dicom_path=src_path,
                )
            )

        for lvl in levels:
            preview = lvl.get("preview_path")
            if not preview:
                continue
            downsample = lvl.get("downsample")
            level_idx = lvl.get("level")
            if isinstance(downsample, (int, float)):
                cap = (
                    f"WSI level {level_idx} preview "
                    f"(downsample={float(downsample):.1f}x, source: {stem})."
                )
            else:
                cap = f"WSI level {level_idx} preview (source: {stem})."
            image_assets.append(
                DicomImageAsset(
                    path=str(preview),
                    kind="still",
                    caption=cap,
                    modality_category="pathology",
                    source_dicom_path=src_path,
                )
            )

        for assoc in associated:
            p = assoc.get("path")
            name = assoc.get("name") or "associated"
            if not p:
                continue
            image_assets.append(
                DicomImageAsset(
                    path=str(p),
                    kind="still",
                    caption=(
                        f"WSI associated image '{name}' (source: {stem})."
                    ),
                    modality_category="pathology",
                    source_dicom_path=src_path,
                )
            )

        meta: Dict[str, Any] = {
            "instance_count": len(image_assets),
            "wsi_format": wsi_fmt,
            "level_count": rec.get("level_count"),
            "dimensions": rec.get("dimensions"),
            "file_size_bytes": rec.get("file_size_bytes"),
        }
        # 只挑最有用的 openslide properties，避免 meta 爆炸
        for k in ("openslide.vendor", "openslide.mpp-x", "openslide.mpp-y",
                  "openslide.objective-power"):
            if k in props:
                meta[k] = props[k]

        series_list.append(
            RawDicomSeries(
                series_id=sid,
                modality=WSI_MODALITY,
                body_part="Pathology",
                meta=meta,
                source_path=str(source_dir),
                series_description=f"WSI ({wsi_fmt}) {stem}",
                manufacturer=props.get("openslide.vendor"),
                image_assets=image_assets,
            )
        )

    logger.info(
        "wsi_parser.bundle → series",
        extra={
            "n_records": len(records),
            "n_series": len(series_list),
            "n_images_total": sum(len(s.image_assets) for s in series_list),
        },
    )
    return series_list


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _safe_dirname(name: str) -> str:
    """把 patient_id 转为文件系统安全的目录名（与 dicom_parser 一致）。"""

    return "".join(c if c.isalnum() or c in {"-", "_", "."} else "_" for c in str(name)) or "unknown"


__all__ = ["convert_wsi_bundle", "WSI_MODALITY", "WSI_MANIFEST_NAME"]
