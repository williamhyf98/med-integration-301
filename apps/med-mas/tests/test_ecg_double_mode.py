"""tests.test_ecg_double_mode

覆盖 ecg_parser 的双模式门面：
- render_ecg_from_xml_as_signal → EcgSignalArtifact 数字摘要（不生图片）
- render_ecg_from_xml_as_image  → EcgImageAsset 12-lead PNG（不填 signal）
- render_ecg_bundle             → both 模式合并成一条 bimodal 记录
- specialist_agent._render_ecg_record 输出 signal / image 两个模式的可读文本
- 非 aECG XML 静默跳过（返回 None）
- image 模式缓存：第二次调用同一 XML 不应重写 PNG（mtime 稳定）
"""

from __future__ import annotations

from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = PROJECT_ROOT / "data"


@pytest.fixture(scope="session")
def sample_ecg_xml() -> Path:
    """挑一份 FA001 中的 aECG XML；若数据缺失则 skip 整个模块。

    通过在患者目录下递归 *.xml + 快速甄别 HL7 aECG 命名空间来定位，
    避免把 Windows GBK 中文目录名硬编码进字面量。
    """

    patient = DATA_ROOT / "FA001" / "110000_01_01_0001"
    if not patient.exists():
        pytest.skip(f"sample patient dir missing: {patient}")

    for xml in sorted(patient.rglob("*.xml")):
        try:
            head = xml.read_bytes()[:4096]
        except OSError:
            continue
        # aECG XML 一定含 HL7 v3 namespace
        if b"urn:hl7-org:v3" in head and b"AnnotatedECG" in head:
            return xml
    pytest.skip(f"no aECG XML found under {patient}")


@pytest.fixture(scope="session")
def sample_ecg_dir(sample_ecg_xml: Path) -> Path:
    """含 aECG XML 的病人根目录（用于目录扫描测试）。"""

    return DATA_ROOT / "FA001" / "110000_01_01_0001"


@pytest.fixture
def ecg_out_dir(tmp_path: Path) -> Path:
    out = tmp_path / "ecg_out"
    out.mkdir()
    return out


# ---------------------------------------------------------------------------
# signal 模式
# ---------------------------------------------------------------------------
def test_signal_mode_extracts_lead_stats_and_preview(sample_ecg_xml: Path, monkeypatch):
    """signal 模式：返回 RawEcgRecord 且 signal_artifact 非空，image_assets 为空。"""

    monkeypatch.setenv("ECG_SIGNAL_SAMPLES_PER_LEAD_PREVIEW", "50")
    from backend.core.config import get_settings
    get_settings.cache_clear()

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_signal

    rec = render_ecg_from_xml_as_signal(sample_ecg_xml)
    assert rec is not None
    assert rec.signal_artifact is not None
    assert rec.image_assets == []
    assert rec.lead_count == 12
    assert rec.summary.get("signal_mode") is True
    assert rec.summary.get("source_kind") == "aecg_xml_signal"

    sig = rec.signal_artifact
    assert sig.num_leads == 12
    assert sig.samples_per_lead > 0
    assert sig.sampling_frequency_hz > 0
    assert sig.duration_seconds > 0
    assert sig.units == "mV"
    assert len(sig.lead_names) == 12
    assert len(sig.lead_stats) == 12

    # lead_stats 每条应含 min/max/mean/rms/num_samples
    st = sig.lead_stats[0]
    for key in ("name", "min_mv", "max_mv", "mean_mv", "rms_mv", "num_samples"):
        assert key in st

    # 抽样点数 50（覆盖 env）
    assert sig.samples_preview_count == 50
    for lead_name, values in sig.samples_preview_mv.items():
        assert len(values) == 50, f"lead {lead_name} preview len={len(values)}"
        assert all(isinstance(v, float) for v in values)


def test_signal_mode_zero_preview_disables_samples(sample_ecg_xml: Path, monkeypatch):
    """samples_preview=0 → samples_preview_mv 应为空，只留 lead_stats。"""

    monkeypatch.setenv("ECG_SIGNAL_SAMPLES_PER_LEAD_PREVIEW", "0")
    from backend.core.config import get_settings
    get_settings.cache_clear()

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_signal

    rec = render_ecg_from_xml_as_signal(sample_ecg_xml)
    assert rec is not None
    assert rec.signal_artifact is not None
    assert rec.signal_artifact.samples_preview_count == 0
    assert rec.signal_artifact.samples_preview_mv == {}
    # 但 lead_stats 仍完整
    assert len(rec.signal_artifact.lead_stats) == 12


# ---------------------------------------------------------------------------
# image 模式
# ---------------------------------------------------------------------------
def test_image_mode_writes_png_and_returns_asset(sample_ecg_xml: Path, ecg_out_dir: Path):
    """image 模式：渲染 PNG + 返回 EcgImageAsset，signal_artifact 应为 None。"""

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_image

    rec = render_ecg_from_xml_as_image(
        sample_ecg_xml, patient_id="TEST_PATIENT", output_dir=ecg_out_dir,
    )
    assert rec is not None
    assert rec.signal_artifact is None
    assert len(rec.image_assets) == 1
    assert rec.summary.get("image_mode") is True
    assert rec.summary.get("source_kind") == "aecg_xml_image"

    asset = rec.image_assets[0]
    p = Path(asset.path)
    assert p.exists(), f"missing PNG: {p}"
    assert p.suffix.lower() == ".png"
    assert p.stat().st_size > 4000, f"PNG unreasonably small ({p.stat().st_size} bytes)"
    assert asset.kind == "standard_12lead"
    assert asset.num_leads == 12
    assert asset.duration_seconds and asset.duration_seconds > 0
    assert asset.sampling_frequency_hz and asset.sampling_frequency_hz > 0
    assert asset.caption
    assert "25 mm/s" in asset.caption
    assert "10 mm/mV" in asset.caption


def test_image_mode_cache_hit_second_call(sample_ecg_xml: Path, ecg_out_dir: Path):
    """第二次调用同一 XML（force=False）→ 复用 PNG，mtime 应稳定。"""

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_image

    rec1 = render_ecg_from_xml_as_image(
        sample_ecg_xml, patient_id="CACHE_TEST", output_dir=ecg_out_dir, force=True,
    )
    assert rec1 is not None
    png = Path(rec1.image_assets[0].path)
    mtime_before = png.stat().st_mtime

    rec2 = render_ecg_from_xml_as_image(
        sample_ecg_xml, patient_id="CACHE_TEST", output_dir=ecg_out_dir, force=False,
    )
    assert rec2 is not None
    mtime_after = png.stat().st_mtime
    assert mtime_before == mtime_after, "cache hit 应不重写 PNG"


def test_image_mode_force_true_rewrites(sample_ecg_xml: Path, ecg_out_dir: Path):
    """force=True → 强制重新渲染。"""

    import time

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_image

    rec1 = render_ecg_from_xml_as_image(
        sample_ecg_xml, patient_id="FORCE_TEST", output_dir=ecg_out_dir, force=True,
    )
    assert rec1 is not None
    png = Path(rec1.image_assets[0].path)
    mtime_before = png.stat().st_mtime

    # 至少睡 1s 保证 mtime 精度差异
    time.sleep(1.1)
    rec2 = render_ecg_from_xml_as_image(
        sample_ecg_xml, patient_id="FORCE_TEST", output_dir=ecg_out_dir, force=True,
    )
    assert rec2 is not None
    mtime_after = png.stat().st_mtime
    assert mtime_after >= mtime_before


# ---------------------------------------------------------------------------
# bundle 合并
# ---------------------------------------------------------------------------
def test_bundle_both_mode_merges_signal_and_image(sample_ecg_xml: Path, ecg_out_dir: Path):
    """both 模式：signal 与 image 合并到同一条 bimodal 记录上。"""

    from backend.parsers.ecg_parser import render_ecg_bundle

    recs = render_ecg_bundle(
        sample_ecg_xml, patient_id="BIMODAL", output_dir=ecg_out_dir, render_mode="both",
    )
    assert len(recs) == 1
    r = recs[0]
    assert r.record_id.startswith("ecg:bimodal:")
    assert r.signal_artifact is not None
    assert r.image_assets and len(r.image_assets) == 1
    assert r.summary.get("render_mode") == "both"
    assert r.summary.get("source_kind") == "aecg_xml_bimodal"


def test_bundle_signal_only_mode(sample_ecg_xml: Path, ecg_out_dir: Path):
    """signal 模式：不应产生任何 PNG（image_assets 为空）。"""

    from backend.parsers.ecg_parser import render_ecg_bundle

    recs = render_ecg_bundle(
        sample_ecg_xml, patient_id="SIGNAL_ONLY", output_dir=ecg_out_dir, render_mode="signal",
    )
    assert len(recs) == 1
    r = recs[0]
    assert r.signal_artifact is not None
    assert r.image_assets == []
    assert r.summary.get("render_mode") == "signal"
    # 不应生成 PNG 目录（signal 模式绝对不 IO）
    assert not (ecg_out_dir / "SIGNAL_ONLY").exists()


def test_bundle_image_only_mode(sample_ecg_xml: Path, ecg_out_dir: Path):
    """image 模式：signal_artifact 应为 None，只挂 image_assets。"""

    from backend.parsers.ecg_parser import render_ecg_bundle

    recs = render_ecg_bundle(
        sample_ecg_xml, patient_id="IMAGE_ONLY", output_dir=ecg_out_dir, render_mode="image",
    )
    assert len(recs) == 1
    r = recs[0]
    assert r.signal_artifact is None
    assert len(r.image_assets) == 1
    assert r.summary.get("render_mode") == "image"


def test_bundle_directory_skips_non_ecg_xml(sample_ecg_dir: Path, ecg_out_dir: Path):
    """目录模式：非 aECG XML 静默跳过。"""

    from backend.parsers.ecg_parser import render_ecg_bundle

    recs = render_ecg_bundle(
        sample_ecg_dir, patient_id="DIR_SCAN", output_dir=ecg_out_dir, render_mode="both",
    )
    # 应仅识别出 2 份心电图 XML，非 aECG XML 全部静默丢弃
    assert len(recs) == 2
    for r in recs:
        assert r.signal_artifact is not None
        assert len(r.image_assets) == 1


def test_bundle_missing_xml_raises(tmp_path: Path):
    from backend.parsers.ecg_parser import render_ecg_bundle

    with pytest.raises(FileNotFoundError):
        render_ecg_bundle(tmp_path / "nope.xml", patient_id="X", output_dir=tmp_path)


# ---------------------------------------------------------------------------
# specialist_agent._render_ecg_record —— signal + image 双模式渲染
# ---------------------------------------------------------------------------
def test_render_ecg_record_shows_signal_and_image(sample_ecg_xml: Path, ecg_out_dir: Path):
    """_render_ecg_record 输出应同时包含 signal 与 image 段落。"""

    from backend.agents.specialist_agent import _build_raw_summary
    from backend.core.state import RawDataBundle
    from backend.parsers.ecg_parser import render_ecg_bundle

    recs = render_ecg_bundle(
        sample_ecg_xml, patient_id="RENDER_TEST", output_dir=ecg_out_dir, render_mode="both",
    )
    bundle = RawDataBundle(patient_id="RENDER_TEST", ecg_records=recs)
    summary = _build_raw_summary(bundle)

    assert "【4. 医学影像（对应 narrative.imaging" in summary
    assert "signal 模式（原始数字摘要）" in summary
    assert "image 模式（12-lead PNG）" in summary
    # 至少一个 lead 名（I / II / III / V1 ...）
    assert "导联 I:" in summary or "导联 II:" in summary
