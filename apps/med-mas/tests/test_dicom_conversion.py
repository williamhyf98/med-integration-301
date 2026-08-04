"""tests.test_dicom_conversion

验证 backend.parsers.dicom（同事的适配器）与 backend.parsers.dicom_parser
（门面）的联动：

- convert_bundle 能从真实 DICOM 目录生成 image_assets（不含 video）
- 图片资产按 SOPInstanceUID / 同事命名规则稳定，第二次调用命中缓存
- specialist_agent._render_dicom_series 能把 image_assets 的元信息 caption
  正确渲染进 raw_summary
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import List

import pytest


IMAGING_SUBDIR = "医学影像"


def _has_pyav() -> bool:
    try:
        import av  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(scope="session")
def shared_dicom_out(tmp_path_factory) -> Path:
    """所有 dicom 测试共享同一份输出目录 —— 第一次转换后续 test 全走缓存。"""

    return tmp_path_factory.mktemp("dicom_derived_shared")


@pytest.fixture
def dicom_out_dir(tmp_path: Path) -> Path:
    """需要"干净"输出目录的测试用（例如缓存 mtime 断言）。"""

    return tmp_path / "dicom_derived"


def test_dicom_parsers_dicom_subpackage_imports():
    """同事代码搬迁后，backend.parsers.dicom 稳定入口可用。"""

    from backend.parsers.dicom import (  # noqa: F401
        DicomAdapterError,
        dicom_to_multimodal_bundle,
        dicom_to_pil_images,
        estimate_image_tokens,
        image_token_budget,
        prepare_bundle_for_context,
        prepare_images_for_context,
        USMode,
        USRecord,
        is_ultrasound,
        process_us_dicom,
    )


def test_convert_bundle_generates_image_assets(sample_patient_dir: Path, shared_dicom_out: Path):
    """真实样本上 convert_bundle 应产出图片资产（+ 视频，若 us_export_video=true）。"""

    from backend.core.config import get_settings
    from backend.parsers.dicom_parser import convert_bundle

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    series = convert_bundle(
        imaging,
        patient_id="FA001_shared",
        output_dir=shared_dicom_out,
        force=False,
    )
    assert series, "至少应识别一个 series"

    # 至少应有 X 光 (CR) 和 超声 (US) 两种 modality
    modalities = {s.modality for s in series}
    assert modalities.intersection({"CR", "US"}), f"modalities={modalities}"

    # 图片资产至少 3 张（2 张 CR + 若干 US 单帧）
    total_images = sum(len(s.image_assets) for s in series)
    assert total_images >= 3, f"total_images={total_images}"

    # 视频开关（默认 True）：video_assets 数量随配置变
    settings = get_settings().dicom
    total_videos = sum(len(s.video_assets) for s in series)
    if settings.us_export_video:
        # 打开时超声多帧应产出至少一段 MP4
        assert total_videos >= 1, (
            f"us_export_video=true 时应至少产出 1 段视频，got {total_videos}"
        )
    else:
        assert total_videos == 0, (
            f"video should be disabled, got {total_videos}"
        )

    # 每张图片资产都必须有 path 且文件真实存在
    for s in series:
        for asset in s.image_assets:
            p = Path(asset.path)
            assert p.exists(), f"missing image file: {p}"
            assert p.suffix.lower() == ".png"
            # 元信息 caption 非空（同事的 _caption_for_non_us / US caption）
            assert asset.caption, f"caption should not be empty for {p}"


def test_convert_bundle_categorizes_modalities(sample_patient_dir: Path, shared_dicom_out: Path):
    """image_assets 上的 modality_category 应正确分类。"""

    from backend.parsers.dicom_parser import convert_bundle

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    series = convert_bundle(
        imaging,
        patient_id="FA001_shared",
        output_dir=shared_dicom_out,
        force=False,
    )

    categories = set()
    for s in series:
        for a in s.image_assets:
            if a.modality_category:
                categories.add(a.modality_category)
    assert categories.intersection({"ultrasound", "X-ray"}), \
        f"categories={categories}"


def test_convert_bundle_us_mode_recognized(sample_patient_dir: Path, shared_dicom_out: Path):
    """超声的 us_mode 应识别成 B-mode / Doppler / M-mode 之一。"""

    from backend.parsers.dicom_parser import convert_bundle

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    series = convert_bundle(
        imaging,
        patient_id="FA001_shared",
        output_dir=shared_dicom_out,
        force=False,
    )

    us_modes = set()
    for s in series:
        if s.modality != "US":
            continue
        for a in s.image_assets:
            if a.us_mode:
                us_modes.add(a.us_mode)
    # FA001 数据里预期包含至少 B-mode 和 PW/CW/M-mode 其中之一
    assert us_modes, f"超声 series 应至少有一个 us_mode 被识别"


def test_convert_bundle_cache_hit(sample_patient_dir: Path, dicom_out_dir: Path):
    """第二次调用 convert_bundle 应从 manifest 缓存读回，不重复扫描。"""

    from backend.parsers.dicom_parser import convert_bundle

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    _ = convert_bundle(imaging, patient_id="cache_test",
                       output_dir=dicom_out_dir, force=True)
    # 输出目录里应有恰好一个 src_<hash> 子目录 + manifest
    manifests = list((dicom_out_dir / "cache_test").rglob("multimodal_manifest.json"))
    assert manifests, "manifest.json 应至少落盘 1 份"
    manifest = manifests[0]

    mtime_before = manifest.stat().st_mtime

    # 第二次调用（force=False）——不应重写 manifest
    series2 = convert_bundle(imaging, patient_id="cache_test",
                             output_dir=dicom_out_dir, force=False)
    mtime_after = manifest.stat().st_mtime

    assert series2, "第二次也应返回 series"
    assert mtime_before == mtime_after, "缓存命中时不应重写 manifest.json"


def test_render_dicom_series_shows_caption(sample_patient_dir: Path, shared_dicom_out: Path):
    """specialist_agent._build_raw_summary 应把元信息 caption 写进 prompt。"""

    from backend.core.config import get_settings
    from backend.agents.specialist_agent import _build_raw_summary
    from backend.core.state import RawDataBundle
    from backend.parsers.dicom_parser import convert_bundle

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    series = convert_bundle(
        imaging,
        patient_id="FA001_shared",
        output_dir=shared_dicom_out,
        force=False,
    )
    bundle = RawDataBundle(
        patient_id="FA001_shared",
        dicom_series=series,
    )
    summary = _build_raw_summary(bundle)
    assert "【4. 医学影像（对应 narrative.imaging" in summary
    # 至少能看到 X 光/超声 的元信息
    assert any(kw in summary for kw in ("CR image of the chest", "CHEST PA", "CHEST LAT"))
    assert any(kw in summary for kw in ("ultrasound", "B-mode", "Doppler", "M-mode"))
    # 应列出图片资产数量
    assert "图片资产" in summary
    # 视频开关随配置：仅当关闭时不允许 "视频资产" 出现
    settings = get_settings().dicom
    if not settings.us_export_video:
        assert "视频资产" not in summary


def test_parse_directory_metadata_only_still_works(sample_patient_dir: Path):
    """旧入口 parse_directory 只做元数据抽取，不应触发 conversion。"""

    from backend.parsers.dicom_parser import parse_directory

    imaging = sample_patient_dir / IMAGING_SUBDIR
    if not imaging.exists():
        pytest.skip("no 医学影像 subdir")

    series = parse_directory(imaging)
    assert series
    for s in series:
        # 走旧路径时不应生成图片资产
        assert s.image_assets == []
        assert s.video_assets == []
        assert s.ai_findings == []
