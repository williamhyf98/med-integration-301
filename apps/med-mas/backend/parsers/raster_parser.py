"""
backend.parsers.raster_parser
-----------------------------

普通位图（PNG/JPG/JPEG/BMP）智能解析器。参考
:mod:`backend.parsers.wsi_parser` 的门面组织。

用途
~~~~
比赛数据里医学影像目录下可能夹带非 DICOM 的普通位图（截图、手机拍照、
术中照片、扫描件等）。本门面把它们打包成 :class:`RawDicomSeries(modality="OTHER")`
让 :mod:`backend.agents.vision_specialist_agent` 通吃走 VLM 判读。

速度护栏
~~~~~~~~
- 单文件 > ``max_bytes_full_res``（默认 4 MB）时降采样到
  ``max_side_downsample`` px（默认 1024），落到 ``data/derived/raster/`` 缓存
- 单目录最多 ``max_files_per_series`` 张（默认 16）供 VLM，多余的截断
- caption 里明确"non-DICOM raster image, source folder: ..."让 VLM 谨慎判读

不做的事
~~~~~~~~
- 不做特征提取 / 病灶检测（交给 VLM）
- 不改文件本体；缩放只落到 derived 缓存
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from backend.core.state import DicomImageAsset, RawDicomSeries
from backend.utils.logger import get_logger

logger = get_logger(__name__)


RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
RASTER_MODALITY = "OTHER"
RASTER_MANIFEST_NAME = "manifest.json"

# 硬护栏
_MAX_BYTES_FULL_RES = 4 * 1024 * 1024
_MAX_SIDE_DOWNSAMPLE = 1024
_MAX_FILES_PER_SERIES = 16


# ---------------------------------------------------------------------------
# 门面：一个目录 → 1 条 RawDicomSeries(modality="OTHER") 或 [] 若无位图
# ---------------------------------------------------------------------------
def convert_raster_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
    body_part_hint: Optional[str] = None,
) -> List[RawDicomSeries]:
    """扫描目录下所有 PNG/JPG/BMP，打包为 RawDicomSeries。

    Parameters
    ----------
    dir_path:
        含 raster 文件的目录（可递归）
    patient_id:
        病人标识；用于组织输出缓存目录
    output_dir:
        覆盖默认输出根目录（默认 ``data/derived/raster``）
    force:
        True 时强制重生成缩略图
    body_part_hint:
        可选：从目录名/文件名推断出的部位（例如"腹部""胸部"），
        直接作为 :attr:`RawDicomSeries.body_part`

    Returns
    -------
    List[RawDicomSeries]:
        若无位图返回 []；否则返回 1 条 series（modality="OTHER"，
        image_assets 已填好本地 PNG/JPG 路径供 vision_specialist 直接读）
    """

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        return []

    raster_files = sorted(
        p for p in d.rglob("*")
        if p.is_file() and p.suffix.lower() in RASTER_SUFFIXES and not p.name.startswith(".")
    )
    if not raster_files:
        return []

    # 单目录最多送 N 张（多了 VLM 处理慢，且质量也吃不消）
    if len(raster_files) > _MAX_FILES_PER_SERIES:
        logger.info(
            "raster_parser.truncated",
            extra={
                "dir": str(d),
                "n_files": len(raster_files),
                "kept": _MAX_FILES_PER_SERIES,
            },
        )
        raster_files = raster_files[:_MAX_FILES_PER_SERIES]

    out_root = Path(output_dir) if output_dir else Path("data/derived/raster")
    src_hash = hashlib.sha1(str(d.resolve()).encode("utf-8")).hexdigest()[:8]
    patient_out = out_root / _safe_dirname(patient_id) / f"raster_src_{src_hash}"
    manifest_path = patient_out / RASTER_MANIFEST_NAME

    # 缓存命中：直接读回（缩略图路径不重生成）
    cached_paths: Dict[str, str] = {}
    if manifest_path.exists() and not force:
        try:
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
            cached_paths = {
                item["source"]: item["prepared_path"]
                for item in cached.get("items", [])
                if item.get("prepared_path") and Path(item["prepared_path"]).exists()
            }
        except Exception:
            cached_paths = {}

    prepared: List[Dict[str, Any]] = []
    for fp in raster_files:
        src_key = str(fp.resolve())
        if src_key in cached_paths:
            prepared.append({"source": src_key, "prepared_path": cached_paths[src_key]})
            continue
        try:
            prep_path = _prepare_for_vlm(fp, patient_out, force=force)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "raster_parser.prepare failed",
                extra={"path": str(fp), "exc": str(exc)[:200]},
            )
            prep_path = str(fp)  # 兜底：直接用原路径
        prepared.append({"source": src_key, "prepared_path": prep_path})

    # 写 manifest（覆盖）
    try:
        patient_out.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps({
                "source_dir": str(d),
                "n_files": len(prepared),
                "items": prepared,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "raster_parser.manifest write failed",
            extra={"exc": str(exc)[:200]},
        )

    # 组一条 RawDicomSeries
    sid = f"raster_{src_hash}"
    body_part = body_part_hint or _guess_body_part(d.name)
    image_assets: List[DicomImageAsset] = []
    for item in prepared:
        src = Path(item["source"])
        prep = item["prepared_path"]
        image_assets.append(
            DicomImageAsset(
                path=prep,
                kind="still",
                caption=(
                    f"Non-DICOM raster image '{src.name}' from folder '{d.name}'."
                    f"{' Body part hint: ' + body_part + '.' if body_part else ''}"
                    " This is a plain photo/screenshot/scanned image; interpret cautiously."
                ),
                modality_category=_guess_modality_category(d.name),
                source_dicom_path=str(src),
            )
        )

    series = RawDicomSeries(
        series_id=sid,
        modality=RASTER_MODALITY,
        body_part=body_part,
        meta={
            "instance_count": len(image_assets),
            "raster_source_dir": str(d),
            "n_files_total": len(raster_files),
        },
        source_path=str(d),
        series_description=f"Raster images ({len(image_assets)}) from {d.name}",
        image_assets=image_assets,
    )
    logger.info(
        "raster_parser.bundle → series",
        extra={
            "dir": str(d),
            "series_id": sid,
            "n_images": len(image_assets),
            "body_part": body_part,
        },
    )
    return [series]


# ---------------------------------------------------------------------------
# 内部：VLM 前置准备（大图降采样、EXIF orientation 修正）
# ---------------------------------------------------------------------------
def _prepare_for_vlm(fp: Path, out_dir: Path, *, force: bool) -> str:
    """若文件太大则降采样到 max_side px 落到缓存；否则原样返回。"""

    size = fp.stat().st_size
    if size <= _MAX_BYTES_FULL_RES:
        return str(fp)

    from PIL import Image, ImageOps

    out_dir.mkdir(parents=True, exist_ok=True)
    stem_hash = hashlib.sha1(str(fp.resolve()).encode("utf-8")).hexdigest()[:8]
    out_path = out_dir / f"{fp.stem}_{stem_hash}_{_MAX_SIDE_DOWNSAMPLE}.png"
    if out_path.exists() and not force:
        return str(out_path)

    with Image.open(fp) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((_MAX_SIDE_DOWNSAMPLE, _MAX_SIDE_DOWNSAMPLE))
        im.convert("RGB").save(out_path, format="PNG", optimize=True)
    return str(out_path)


# ---------------------------------------------------------------------------
# 内部：从目录名/文件名智能猜测 body_part 与 modality_category
# ---------------------------------------------------------------------------
_BODY_KEYWORDS = {
    "胸": "Chest", "肺": "Chest", "chest": "Chest",
    "腹": "Abdomen", "腹部": "Abdomen", "abdomen": "Abdomen",
    "心": "Cardiac", "heart": "Cardiac", "cardiac": "Cardiac",
    "脑": "Head", "头": "Head", "颅": "Head", "brain": "Head",
    "四肢": "Extremity", "手": "Hand", "足": "Foot", "膝": "Knee",
    "脊柱": "Spine", "spine": "Spine",
    "盆": "Pelvis", "pelvis": "Pelvis",
    # 眼底比"眼"更专，必须先匹配
    "眼底": "Fundus", "fundus": "Fundus",
    "眼": "Eye",
    "皮肤": "Skin", "皮": "Skin",
    "病理": "Pathology",
}

_MODALITY_KEYWORDS = {
    "x光": "X-ray", "x线": "X-ray", "x-ray": "X-ray", "xray": "X-ray", "dr": "X-ray",
    "cr": "X-ray", "dx": "X-ray", "拍片": "X-ray",
    "ct": "CT",
    "mri": "MRI", "mr": "MRI", "磁共振": "MRI",
    "超声": "ultrasound", "b超": "ultrasound", "us": "ultrasound",
    "眼底": "fundus", "fundus": "fundus",
    "皮肤镜": "dermatology", "皮镜": "dermatology",
    "内镜": "endoscopy", "胃镜": "endoscopy", "肠镜": "endoscopy",
    "术中": "intraoperative", "手术": "intraoperative",
}


def _guess_body_part(dir_name: str) -> Optional[str]:
    low = dir_name.lower()
    for key, bp in _BODY_KEYWORDS.items():
        if key in dir_name or key.lower() in low:
            return bp
    return None


def _guess_modality_category(dir_name: str) -> str:
    low = dir_name.lower()
    for key, mc in _MODALITY_KEYWORDS.items():
        if key in low:
            return mc
    return "other"


def _safe_dirname(name: str) -> str:
    return "".join(c if c.isalnum() or c in {"-", "_", "."} else "_" for c in str(name)) or "unknown"


__all__ = [
    "convert_raster_bundle",
    "RASTER_SUFFIXES",
    "RASTER_MODALITY",
    "RASTER_MANIFEST_NAME",
]
