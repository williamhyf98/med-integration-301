"""tests.test_raster_parser

PNG/JPG/BMP → RawDicomSeries(modality="OTHER") 门面测试。
"""

from __future__ import annotations

from pathlib import Path

import pytest

Image = pytest.importorskip("PIL.Image", reason="Pillow required")


def _make_png(path: Path, size=(100, 100), color=(200, 100, 50)) -> None:
    from PIL import Image
    Image.new("RGB", size, color).save(path, format="PNG")


def test_convert_raster_bundle_empty_dir(tmp_path):
    from backend.parsers.raster_parser import convert_raster_bundle

    result = convert_raster_bundle(tmp_path, patient_id="empty")
    assert result == []


def test_convert_raster_bundle_basic(tmp_path):
    """3 张 PNG → 1 条 series，image_assets 长度 3。"""

    from backend.parsers.raster_parser import convert_raster_bundle

    _make_png(tmp_path / "a.png")
    _make_png(tmp_path / "b.jpg", color=(50, 200, 100))
    _make_png(tmp_path / "c.bmp", color=(100, 50, 200))

    result = convert_raster_bundle(
        tmp_path, patient_id="basic", output_dir=tmp_path / "out",
    )
    assert len(result) == 1
    series = result[0]
    assert series.modality == "OTHER"
    assert len(series.image_assets) == 3
    for a in series.image_assets:
        assert Path(a.path).exists()
        assert a.caption and "Non-DICOM raster" in a.caption
        assert a.source_dicom_path


def test_convert_raster_bundle_truncated(tmp_path):
    """超过 max_files_per_series (16) 应截断。"""

    from backend.parsers.raster_parser import (
        _MAX_FILES_PER_SERIES,
        convert_raster_bundle,
    )

    for i in range(_MAX_FILES_PER_SERIES + 5):
        _make_png(tmp_path / f"img_{i:03d}.png")

    result = convert_raster_bundle(
        tmp_path, patient_id="trunc", output_dir=tmp_path / "out",
    )
    assert len(result) == 1
    assert len(result[0].image_assets) == _MAX_FILES_PER_SERIES


def test_convert_raster_bundle_downsample_large(tmp_path):
    """大图（>4MB）应被降采样到 <=1024 px。"""

    from backend.parsers.raster_parser import (
        _MAX_SIDE_DOWNSAMPLE,
        convert_raster_bundle,
    )
    from PIL import Image
    import os

    # 构造一张 >4 MB 的图：用随机噪声 PNG（solid color 会被 PNG 压得极小）
    big = tmp_path / "big.png"
    Image.frombytes(
        "RGB", (3000, 3000),
        os.urandom(3000 * 3000 * 3),
    ).save(big, format="PNG")
    assert big.stat().st_size > 4 * 1024 * 1024

    result = convert_raster_bundle(
        tmp_path, patient_id="downsample", output_dir=tmp_path / "out",
    )
    assert len(result) == 1
    a = result[0].image_assets[0]
    prep = Path(a.path)
    assert prep != big  # 应指向缓存里的降采样版本
    from PIL import Image as _Image
    with _Image.open(prep) as im:
        w, h = im.size
    assert max(w, h) == _MAX_SIDE_DOWNSAMPLE


def test_convert_raster_bundle_body_part_hint(tmp_path):
    """body_part_hint 覆盖默认智能猜测。"""

    from backend.parsers.raster_parser import convert_raster_bundle

    _make_png(tmp_path / "x.png")
    result = convert_raster_bundle(
        tmp_path, patient_id="bp", output_dir=tmp_path / "out",
        body_part_hint="Chest",
    )
    assert result[0].body_part == "Chest"


def test_guess_body_part_and_modality():
    from backend.parsers.raster_parser import _guess_body_part, _guess_modality_category

    assert _guess_body_part("胸片") == "Chest"
    assert _guess_body_part("眼底彩照") == "Fundus"
    assert _guess_body_part("random_folder") is None

    assert _guess_modality_category("X光片") == "X-ray"
    assert _guess_modality_category("眼底图像") == "fundus"
    assert _guess_modality_category("random") == "other"
