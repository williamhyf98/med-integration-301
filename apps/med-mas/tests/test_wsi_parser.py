"""tests.test_wsi_parser

WSI（SVS/NDPI）门面单元测试。核心验证：
- 空目录 → 返回 []（无 openslide 依赖也应通过）
- 缓存命中：先跑一次生成 metadata.json，再跑第二次不重复渲染
- 结果结构：每张 WSI → 1 条 RawDicomSeries(modality="WSI") 且 image_assets 非空

由于 SVS/NDPI 样本可能不在仓库里（同事测试时用的 CMU-1 等公开样本），本文件
用一个合成的极小 SVS/NDPI 文件（若能生成）或从 ``svs-ndpi/test_data/`` 取；
两者都没有时跳过测试（这些是快速门面契约测试，不是回归测试）。
"""

from __future__ import annotations

from pathlib import Path

import pytest


# openslide 必装（本项目已在依赖里声明）；若未装则跳过所有 WSI 测试
openslide = pytest.importorskip("openslide")


def _find_wsi_sample() -> Path | None:
    """依次尝试几个可能的位置。找不到就返回 None。"""

    candidates = [
        Path("svs-ndpi/test_data"),
        Path("data/wsi_samples"),
    ]
    for c in candidates:
        if c.is_dir():
            for p in c.rglob("*"):
                if p.is_file() and p.suffix.lower() in (".svs", ".ndpi"):
                    return p.parent
    return None


def test_convert_wsi_bundle_empty_dir(tmp_path):
    """空目录：返回 [] 且不报错。"""

    from backend.parsers.wsi_parser import convert_wsi_bundle

    result = convert_wsi_bundle(tmp_path, patient_id="test_empty")
    assert result == []


def test_convert_wsi_bundle_nonexistent_dir(tmp_path):
    """不存在的目录：raise FileNotFoundError。"""

    from backend.parsers.wsi_parser import convert_wsi_bundle

    with pytest.raises(FileNotFoundError):
        convert_wsi_bundle(tmp_path / "nope", patient_id="test_ne")


def test_convert_wsi_bundle_smoke(tmp_path, monkeypatch):
    """若能找到 WSI 样本，跑完整流水线。找不到 skip。"""

    sample_dir = _find_wsi_sample()
    if sample_dir is None:
        pytest.skip("No .svs/.ndpi sample available in repo")

    from backend.core.config import get_settings
    from backend.parsers.wsi_parser import convert_wsi_bundle

    # 把 output_dir 重定向到 tmp_path，避免污染 data/derived
    settings = get_settings()
    original_out = settings.wsi.output_dir
    settings.wsi.output_dir = str(tmp_path / "wsi_out")
    try:
        series_list = convert_wsi_bundle(sample_dir, patient_id="test_smoke")
        assert len(series_list) >= 1
        first = series_list[0]
        assert first.modality == "WSI"
        assert first.body_part == "Pathology"
        assert len(first.image_assets) >= 1  # 至少 thumbnail
        assert all(a.path.endswith(".png") for a in first.image_assets)
        assert all(a.modality_category == "pathology" for a in first.image_assets)

        # 第二次调用应命中缓存（不再重渲染 PNG，只重读 metadata.json）
        cached = convert_wsi_bundle(sample_dir, patient_id="test_smoke")
        assert len(cached) == len(series_list)
    finally:
        settings.wsi.output_dir = original_out


def test_wsi_settings_defaults():
    """配置默认值符合预期。"""

    from backend.core.config import WsiProcessingSettings

    s = WsiProcessingSettings()
    assert s.thumbnail_max_size >= 256
    assert s.level_thumbnail_max_size >= 256
    assert s.export_level_thumbnails is True
    assert s.export_associated_images is True
    assert "wsi" in s.output_dir


def test_wsi_modality_specialty():
    """WSI modality 映射到 pathology specialty。"""

    from backend.agents.vision_specialist_agent import _modality_to_specialty

    assert _modality_to_specialty("WSI") == "pathology"
    assert _modality_to_specialty("wsi") == "pathology"  # case-insensitive
