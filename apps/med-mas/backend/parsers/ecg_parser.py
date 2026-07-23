"""
backend.parsers.ecg_parser
--------------------------

心电图解析（门面）。对标 ARCHITECTURE.md §四：``wfdb``。

同时兼容两种常见输入
~~~~~~~~~~~~~~~~~~~~
1. **wfdb 格式**：``.hea``（header）+ ``.dat``（信号）。
   由 ``wfdb.rdrecord`` 读取，能拿到采样率、导联数、信号统计。
2. **HL7 aECG XML**：中国部分医疗系统直接使用 XML 存储心电波形。
   本 parser 用 ``lxml`` 抽出 lead 数、采样率、时长等元数据；
   若走双模式函数则可另行输出 signal 数字摘要 + 12-lead PNG。

对外 API
~~~~~~~~
- :func:`parse_file`                  —— 单文件 → RawEcgRecord（仅元数据）
- :func:`parse_directory`             —— 目录扫描 → RawEcgRecord 列表
- :func:`render_ecg_from_xml_as_signal` —— **signal 模式**：解析 XML → 填
                                          :attr:`RawEcgRecord.signal_artifact`
- :func:`render_ecg_from_xml_as_image`  —— **image 模式**：渲染 12-lead PNG →
                                          填 :attr:`RawEcgRecord.image_assets`
- :func:`render_ecg_bundle`            —— 遍历目录 XML 按 EcgProcessingSettings
                                          的 render_mode 批量产出双模式记录

产出 :class:`backend.core.state.RawEcgRecord`。**不把完整波形塞进
State**；波形数据体量大，只保留统计摘要 + 每导联前 N 个样点做形态感知
（N 由 :attr:`EcgProcessingSettings.signal_samples_per_lead_preview` 控制）。
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from lxml import etree

from backend.core.config import get_settings
from backend.core.state import EcgImageAsset, EcgSignalArtifact, RawEcgRecord
from backend.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 公开 API
# ---------------------------------------------------------------------------
def parse_file(path: Union[str, Path]) -> Optional[RawEcgRecord]:
    """按文件扩展名自动选择 wfdb 或 aECG XML。"""

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"ECG file not found: {p}")

    suffix = p.suffix.lower()
    if suffix in {".hea", ".dat"}:
        return _parse_wfdb(p.with_suffix(""))  # rdrecord 期望不带扩展名
    if suffix == ".xml":
        return _parse_aecg_xml(p)

    logger.warning(
        "ecg_parser.unknown extension",
        extra={"path": str(p), "suffix": suffix},
    )
    return None


def parse_directory(
    dir_path: Union[str, Path],
    *,
    prefer_wfdb: bool = True,
) -> List[RawEcgRecord]:
    """扫描目录：优先解析 .hea 记录；若无则回退到 .xml aECG。"""

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        raise FileNotFoundError(f"directory not found: {d}")

    records: List[RawEcgRecord] = []
    seen_stems: set[str] = set()

    if prefer_wfdb:
        for hea in sorted(d.rglob("*.hea")):
            stem = str(hea.with_suffix(""))
            if stem in seen_stems:
                continue
            seen_stems.add(stem)
            rec = _parse_wfdb(hea.with_suffix(""))
            if rec is not None:
                records.append(rec)

    for xml in sorted(d.rglob("*.xml")):
        rec = _parse_aecg_xml(xml)
        if rec is not None:
            records.append(rec)

    logger.info(
        "ecg_parser.directory done",
        extra={
            "dir": str(d),
            "n_records": len(records),
            "sources": sorted({r.summary.get("source_kind", "unknown") for r in records}),
        },
    )
    return records


# ---------------------------------------------------------------------------
# wfdb 分支
# ---------------------------------------------------------------------------
def _parse_wfdb(record_stem: Path) -> Optional[RawEcgRecord]:
    try:
        import wfdb  # 延迟导入：某些环境 wfdb 可选
    except ImportError:
        logger.error("ecg_parser.wfdb module not installed")
        return None

    try:
        record = wfdb.rdrecord(str(record_stem))
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "ecg_parser.wfdb read failed",
            extra={
                "path": str(record_stem),
                "exc_type": type(exc).__name__,
                "exc": str(exc)[:200],
            },
        )
        return None

    sig_len = int(getattr(record, "sig_len", 0) or 0)
    fs = float(getattr(record, "fs", 0) or 0)
    n_sig = int(getattr(record, "n_sig", 0) or 0)
    duration = sig_len / fs if fs > 0 else None
    signals = getattr(record, "p_signal", None)

    lead_stats: List[Dict[str, Any]] = []
    if signals is not None and n_sig > 0:
        try:
            import numpy as np  # noqa: F401 — 保证运行时可用
            for i in range(min(n_sig, 12)):
                col = signals[:, i]
                col_clean = col[~_isnan(col)]
                if col_clean.size == 0:
                    continue
                lead_stats.append(
                    {
                        "lead": (record.sig_name or [f"lead{i}"])[i],
                        "min": float(col_clean.min()),
                        "max": float(col_clean.max()),
                        "mean": float(col_clean.mean()),
                    }
                )
        except Exception:  # noqa: BLE001
            logger.exception("ecg_parser.wfdb stats failed")

    summary = {
        "source_kind": "wfdb",
        "record_name": record_stem.name,
        "lead_names": list(getattr(record, "sig_name", []) or []),
        "lead_stats": lead_stats,
        "units": list(getattr(record, "units", []) or []),
    }

    record_id = f"ecg:wfdb:{record_stem.name}"
    logger.info(
        "ecg_parser.wfdb parsed",
        extra={
            "record_id": record_id,
            "sampling_rate_hz": fs,
            "lead_count": n_sig,
            "duration_seconds": duration,
        },
    )
    return RawEcgRecord(
        record_id=record_id,
        lead_count=n_sig or None,
        duration_seconds=duration,
        sampling_rate_hz=fs or None,
        summary=summary,
        source_path=str(record_stem) + ".hea",
    )


def _isnan(arr):
    try:
        import numpy as np
        return np.isnan(arr)
    except Exception:  # noqa: BLE001
        return [x != x for x in arr]  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# aECG XML 分支
# ---------------------------------------------------------------------------
_AECG_NS = {
    "hl7": "urn:hl7-org:v3",
}


def _parse_aecg_xml(path: Path) -> Optional[RawEcgRecord]:
    try:
        content = path.read_bytes()
    except OSError as exc:
        logger.warning("ecg_parser.aecg read failed", extra={"path": str(path), "exc": str(exc)[:200]})
        return None

    parser = etree.XMLParser(recover=True, huge_tree=False, resolve_entities=False)
    try:
        root = etree.fromstring(content, parser=parser)
    except etree.XMLSyntaxError as exc:
        logger.warning("ecg_parser.aecg xml syntax", extra={"path": str(path), "exc": str(exc)[:200]})
        return None
    if root is None:
        return None

    # 若不是心电波形文档，跳过（本函数被 parse_directory 通配 *.xml，需要甄别）
    if not _looks_like_aecg(root):
        return None

    ns = _AECG_NS if root.tag.startswith("{urn:hl7-org:v3}") else {}

    # 采样率：常见于 <increment value="0.002" unit="s"/> 类节点
    sampling_rate = _extract_sampling_rate(root, ns)
    # 时长：totalLength.value / effectiveTime
    duration = _extract_duration(root, ns)
    # 导联数：<sequence> 节点数（typical aECG 每个 lead 一个 sequence）
    lead_names, lead_count = _extract_leads(root, ns)

    digest = hashlib.sha1(content).hexdigest()[:16]
    record_id = f"ecg:aecg:sha1_{digest}"

    summary = {
        "source_kind": "aecg_xml",
        "lead_names": lead_names,
        "byte_size": len(content),
    }
    logger.info(
        "ecg_parser.aecg parsed",
        extra={
            "record_id": record_id,
            "path": str(path),
            "sampling_rate_hz": sampling_rate,
            "lead_count": lead_count,
            "duration_seconds": duration,
        },
    )
    return RawEcgRecord(
        record_id=record_id,
        lead_count=lead_count or None,
        duration_seconds=duration,
        sampling_rate_hz=sampling_rate,
        summary=summary,
        source_path=str(path),
    )


def _looks_like_aecg(root) -> bool:
    """粗略甄别：根节点为 aECG，或包含 SeriesTel/sequence 节点。"""

    tag = root.tag or ""
    if "AnnotatedECG" in tag or "aECG" in tag:
        return True
    # 有些实现根节点是 ClinicalDocument 但仍然含 waveform 章节；靠特征标签识别
    if root.find(".//{urn:hl7-org:v3}sequence") is not None:
        return True
    return False


def _extract_sampling_rate(root, ns: Dict[str, str]) -> Optional[float]:
    """从 <increment value=... unit=".../s.../ms"/> 反推 Hz。"""

    increments = root.findall(".//{urn:hl7-org:v3}increment") if not ns else root.findall(".//hl7:increment", ns)
    for inc in increments:
        val_str = inc.get("value")
        unit = (inc.get("unit") or "").lower()
        if not val_str:
            continue
        try:
            val = float(val_str)
        except ValueError:
            continue
        if val <= 0:
            continue
        if unit in {"s", "sec", "second"}:
            return 1.0 / val
        if unit in {"ms", "millisecond"}:
            return 1000.0 / val
        if unit in {"us", "microsecond"}:
            return 1_000_000.0 / val
    return None


def _extract_duration(root, ns: Dict[str, str]) -> Optional[float]:
    """从 <totalLength value=... unit="s"/> 或 <effectiveTime> width 拿时长。"""

    total = root.find(".//{urn:hl7-org:v3}totalLength") if not ns else root.find(".//hl7:totalLength", ns)
    if total is not None:
        val_str = total.get("value")
        unit = (total.get("unit") or "s").lower()
        if val_str:
            try:
                val = float(val_str)
                if unit in {"ms", "millisecond"}:
                    return val / 1000.0
                return val
            except ValueError:
                pass

    width = root.find(".//{urn:hl7-org:v3}width") if not ns else root.find(".//hl7:width", ns)
    if width is not None:
        val_str = width.get("value")
        unit = (width.get("unit") or "s").lower()
        if val_str:
            try:
                val = float(val_str)
                if unit in {"ms", "millisecond"}:
                    return val / 1000.0
                return val
            except ValueError:
                pass
    return None


def _extract_leads(root, ns: Dict[str, str]) -> tuple[List[str], int]:
    """从 <sequence>/<code code="LEAD_XX"/> 抽取导联名。"""

    if not ns:
        seqs = root.findall(".//{urn:hl7-org:v3}sequence")
    else:
        seqs = root.findall(".//hl7:sequence", ns)

    names: List[str] = []
    for seq in seqs:
        # code 通常是子节点或 sibling
        code = seq.find(".//{urn:hl7-org:v3}code") if not ns else seq.find(".//hl7:code", ns)
        if code is not None:
            v = code.get("code") or code.get("displayName")
            if v:
                names.append(v)
    # 去重保序
    seen: Dict[str, None] = {}
    for n in names:
        seen.setdefault(n, None)
    ordered = list(seen.keys())
    return ordered, len(ordered)


# ---------------------------------------------------------------------------
# 双模式（signal / image）—— 走同事 adapter
# ---------------------------------------------------------------------------
def render_ecg_from_xml_as_signal(
    xml_path: Union[str, Path],
    *,
    samples_preview: Optional[int] = None,
) -> Optional[RawEcgRecord]:
    """**signal 模式**：把 aECG XML 解析为 :class:`RawEcgRecord`，填
    :attr:`RawEcgRecord.signal_artifact`（不生成图片）。

    Parameters
    ----------
    xml_path:
        HL7 aECG XML 文件路径
    samples_preview:
        每导联抽样点数（覆盖 :attr:`EcgProcessingSettings.
        signal_samples_per_lead_preview`）；0 表示只给统计摘要

    Returns
    -------
    RawEcgRecord | None:
        非 aECG XML / 解析失败 → None（写 warn log）
    """

    p = Path(xml_path)
    if not p.exists():
        raise FileNotFoundError(f"ECG XML not found: {p}")

    settings = get_settings().ecg
    n_preview = (
        settings.signal_samples_per_lead_preview
        if samples_preview is None
        else int(samples_preview)
    )

    try:
        from backend.parsers.ecg import parse_ecg_xml
    except ImportError as exc:
        logger.error(
            "ecg_parser.signal adapter import failed",
            extra={"exc": str(exc)[:200]},
        )
        return None

    try:
        leads, meta = parse_ecg_xml(p)
    except ValueError as exc:
        # "No ECG lead sequences found" 意味着非 aECG XML；静默跳过
        logger.warning(
            "ecg_parser.signal not aECG XML",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        return None
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "ecg_parser.signal adapter crashed",
            extra={"path": str(p), "exc_type": type(exc).__name__},
        )
        return None

    # ---- 组装 EcgSignalArtifact -----------------------------------------
    lead_stats: List[Dict[str, Any]] = []
    samples_preview_mv: Dict[str, List[float]] = {}
    for lead in leads:
        vals = [v for v in lead.samples_mv if math.isfinite(v)]
        if vals:
            v_min = min(vals)
            v_max = max(vals)
            v_mean = sum(vals) / len(vals)
            v_rms = math.sqrt(sum(v * v for v in vals) / len(vals))
        else:
            v_min = v_max = v_mean = v_rms = 0.0
        lead_stats.append({
            "name": lead.name,
            "min_mv": round(v_min, 4),
            "max_mv": round(v_max, 4),
            "mean_mv": round(v_mean, 4),
            "rms_mv": round(v_rms, 4),
            "num_samples": len(lead.samples_mv),
        })
        if n_preview > 0:
            samples_preview_mv[lead.name] = [
                round(v, 4) for v in lead.samples_mv[:n_preview]
            ]

    sample_interval_s = float(meta.get("sample_interval_s") or 0.002)
    sampling_frequency_hz = float(meta.get("sampling_frequency_hz") or 0.0)
    duration_s = float(meta.get("duration_s") or 0.0)
    samples_per_lead = int(meta.get("samples_per_lead") or 0)
    lead_names = [str(x) for x in (meta.get("lead_names") or [])]

    artifact = EcgSignalArtifact(
        format=str(meta.get("format") or "HL7 AnnotatedECG XML"),
        num_leads=len(leads),
        samples_per_lead=samples_per_lead,
        sampling_frequency_hz=sampling_frequency_hz,
        duration_seconds=duration_s,
        sample_interval_seconds=sample_interval_s,
        units="mV",
        lead_names=lead_names,
        lead_stats=lead_stats,
        samples_preview_mv=samples_preview_mv,
        samples_preview_count=n_preview if n_preview > 0 else 0,
        source_xml_path=str(p),
    )

    # ---- 组装 RawEcgRecord ----------------------------------------------
    digest = hashlib.sha1(str(p.resolve()).encode("utf-8")).hexdigest()[:16]
    record_id = f"ecg:signal:{p.stem}:{digest[:8]}"
    summary = {
        "source_kind": "aecg_xml_signal",
        "lead_names": lead_names,
        "samples_per_lead": samples_per_lead,
        "signal_mode": True,
    }

    logger.info(
        "ecg_parser.signal built",
        extra={
            "record_id": record_id,
            "num_leads": len(leads),
            "sampling_hz": sampling_frequency_hz,
            "duration_s": duration_s,
            "samples_preview": n_preview,
            "path": str(p),
        },
    )
    return RawEcgRecord(
        record_id=record_id,
        lead_count=len(leads) or None,
        duration_seconds=duration_s or None,
        sampling_rate_hz=sampling_frequency_hz or None,
        summary=summary,
        source_path=str(p),
        signal_artifact=artifact,
        image_assets=[],
    )


def render_ecg_from_xml_as_image(
    xml_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
) -> Optional[RawEcgRecord]:
    """**image 模式**：渲染 aECG XML 为标准 12-lead PNG，填
    :attr:`RawEcgRecord.image_assets`（不填 signal_artifact）。

    输出路径固定为 ``<output_dir>/<patient_id_safe>/<xml_stem>_ecg.png``；
    ``output_dir`` 默认取 :attr:`EcgProcessingSettings.output_dir`。

    缓存
    ~~~~
    若目标 PNG 已存在且 ``force=False``：跳过渲染，仅重新解析 XML 元数据
    组 :class:`EcgImageAsset` 并返回。天然缓存。

    Parameters
    ----------
    xml_path:
        HL7 aECG XML 文件路径
    patient_id:
        病人标识；用于组织输出目录
    output_dir:
        覆盖默认输出根目录
    force:
        True 时强制重新渲染（跳过缓存）
    """

    p = Path(xml_path)
    if not p.exists():
        raise FileNotFoundError(f"ECG XML not found: {p}")

    settings = get_settings().ecg
    out_root = Path(output_dir or settings.output_dir)

    try:
        from backend.parsers.ecg import parse_ecg_xml, render_standard_12lead_ecg
    except ImportError as exc:
        logger.error(
            "ecg_parser.image adapter import failed",
            extra={"exc": str(exc)[:200]},
        )
        return None

    try:
        leads, meta = parse_ecg_xml(p)
    except ValueError as exc:
        logger.warning(
            "ecg_parser.image not aECG XML",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        return None
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "ecg_parser.image adapter crashed",
            extra={"path": str(p), "exc_type": type(exc).__name__},
        )
        return None

    sample_interval_s = float(meta.get("sample_interval_s") or 0.002)
    sampling_frequency_hz = float(meta.get("sampling_frequency_hz") or 0.0)
    duration_s = float(meta.get("duration_s") or 0.0)
    lead_names = [str(x) for x in (meta.get("lead_names") or [])]

    patient_out = out_root / _safe_dirname(patient_id)
    patient_out.mkdir(parents=True, exist_ok=True)
    output_path = patient_out / f"{p.stem}_ecg.png"

    if output_path.exists() and not force:
        logger.info(
            "ecg_parser.image cache hit",
            extra={"path": str(output_path)},
        )
    else:
        try:
            render_standard_12lead_ecg(
                leads,
                output_path,
                sample_interval_s=sample_interval_s,
                px_per_mm=settings.render_px_per_mm,
                speed_mm_per_s=settings.render_speed_mm_per_s,
                gain_mm_per_mv=settings.render_gain_mm_per_mv,
                segment_seconds=settings.render_segment_seconds,
            )
            logger.info(
                "ecg_parser.image rendered",
                extra={
                    "path": str(output_path),
                    "num_leads": len(leads),
                    "duration_s": duration_s,
                },
            )
        except ValueError as exc:
            # e.g. 缺 12 导联布局所需导联
            logger.warning(
                "ecg_parser.image render skipped",
                extra={"path": str(p), "exc": str(exc)[:200]},
            )
            return None
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "ecg_parser.image render crashed",
                extra={"path": str(p), "exc_type": type(exc).__name__},
            )
            return None

    caption = (
        f"Standard 12-lead ECG rendered from {p.name} "
        f"({settings.render_speed_mm_per_s:.0f} mm/s, "
        f"{settings.render_gain_mm_per_mv:.0f} mm/mV; "
        f"{sampling_frequency_hz:.0f} Hz, {duration_s:.1f}s)"
    )
    asset = EcgImageAsset(
        path=str(output_path),
        kind="standard_12lead",
        caption=caption,
        num_leads=len(leads),
        duration_seconds=duration_s or None,
        sampling_frequency_hz=sampling_frequency_hz or None,
        lead_names=lead_names,
        source_xml_path=str(p),
    )

    digest = hashlib.sha1(str(p.resolve()).encode("utf-8")).hexdigest()[:16]
    record_id = f"ecg:image:{p.stem}:{digest[:8]}"
    summary = {
        "source_kind": "aecg_xml_image",
        "lead_names": lead_names,
        "image_output_path": str(output_path),
        "image_mode": True,
    }
    return RawEcgRecord(
        record_id=record_id,
        lead_count=len(leads) or None,
        duration_seconds=duration_s or None,
        sampling_rate_hz=sampling_frequency_hz or None,
        summary=summary,
        source_path=str(p),
        signal_artifact=None,
        image_assets=[asset],
    )


def render_ecg_bundle(
    xml_input: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
    render_mode: Optional[str] = None,
) -> List[RawEcgRecord]:
    """遍历 XML 文件或目录，按 :attr:`EcgProcessingSettings.render_mode`
    批量产出 :class:`RawEcgRecord`。

    - 单文件 → 单条记录（若 both 模式则一条记录同时挂 signal + image）
    - 目录 → 递归所有 *.xml，跳过非 aECG XML

    每个 aECG XML 只产出一条 :class:`RawEcgRecord`，两个模式的数据同时
    挂在同一条记录上（``signal_artifact`` + ``image_assets``），便于团队
    在同一张卡片上做 A/B 对比。

    Parameters
    ----------
    xml_input:
        单个 .xml 文件路径或包含 .xml 的目录
    patient_id:
        病人标识；用于组织 image 输出目录
    output_dir:
        image 输出根目录，覆盖默认
    force:
        True 时强制重新渲染 image
    render_mode:
        signal / image / both；缺省取配置
    """

    p = Path(xml_input)
    if not p.exists():
        raise FileNotFoundError(f"ECG input not found: {p}")

    settings = get_settings().ecg
    mode = (render_mode or settings.render_mode or "both").lower()
    if mode not in {"signal", "image", "both"}:
        raise ValueError(f"invalid ECG render_mode: {mode}")

    if p.is_file():
        paths: List[Path] = [p] if p.suffix.lower() == ".xml" else []
    else:
        paths = sorted(x for x in p.rglob("*.xml") if x.is_file())

    if not paths:
        logger.warning("ecg_parser.bundle no xml found", extra={"path": str(p)})
        return []

    logger.info(
        "ecg_parser.bundle begin",
        extra={
            "n_xml": len(paths),
            "patient_id": patient_id,
            "mode": mode,
            "output_dir": str(output_dir or settings.output_dir),
        },
    )

    records: List[RawEcgRecord] = []
    for xml in paths:
        signal_rec = None
        image_rec = None
        if mode in {"signal", "both"}:
            signal_rec = render_ecg_from_xml_as_signal(xml)
        if mode in {"image", "both"}:
            image_rec = render_ecg_from_xml_as_image(
                xml, patient_id=patient_id, output_dir=output_dir, force=force,
            )

        if signal_rec is None and image_rec is None:
            continue

        merged = _merge_signal_and_image(signal_rec, image_rec, mode=mode)
        if merged is not None:
            records.append(merged)

    logger.info(
        "ecg_parser.bundle done",
        extra={
            "patient_id": patient_id,
            "n_records": len(records),
            "n_with_signal": sum(1 for r in records if r.signal_artifact is not None),
            "n_with_images": sum(1 for r in records if r.image_assets),
        },
    )
    return records


def _merge_signal_and_image(
    signal_rec: Optional[RawEcgRecord],
    image_rec: Optional[RawEcgRecord],
    *,
    mode: str,
) -> Optional[RawEcgRecord]:
    """把同一份 XML 的 signal / image 两个记录合并成一条。"""

    if signal_rec is not None and image_rec is not None:
        # both 模式：以 signal_rec 为基底，把 image_assets 挂过去
        return signal_rec.model_copy(update={
            "record_id": _bimodal_record_id(signal_rec.source_path),
            "image_assets": list(image_rec.image_assets),
            "summary": {
                **signal_rec.summary,
                "source_kind": "aecg_xml_bimodal",
                "image_output_path": image_rec.summary.get("image_output_path"),
                "image_mode": True,
                "render_mode": mode,
            },
        })
    if signal_rec is not None:
        return signal_rec.model_copy(update={
            "summary": {**signal_rec.summary, "render_mode": mode},
        })
    if image_rec is not None:
        return image_rec.model_copy(update={
            "summary": {**image_rec.summary, "render_mode": mode},
        })
    return None


def _bimodal_record_id(source_path: Optional[str]) -> str:
    if not source_path:
        return "ecg:bimodal:unknown"
    p = Path(source_path)
    digest = hashlib.sha1(str(p.resolve()).encode("utf-8")).hexdigest()[:8]
    return f"ecg:bimodal:{p.stem}:{digest}"


def _safe_dirname(name: str) -> str:
    """把 patient_id 转为文件系统安全的目录名。"""

    return "".join(c if c.isalnum() or c in {"-", "_", "."} else "_" for c in str(name)) or "unknown"


__all__ = [
    "parse_file",
    "parse_directory",
    "render_ecg_from_xml_as_signal",
    "render_ecg_from_xml_as_image",
    "render_ecg_bundle",
]
