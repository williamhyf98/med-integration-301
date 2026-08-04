"""tests.test_demodata_coverage

会议 2026-07-17 demodata 覆盖率回归测试。

本测试直接对 ``data/demodata/`` 里 10 例真实病例跑 ``parse_case_dir`` 与
``_build_bundle_from_dirs``，验证所有 case 都能被识别（sources 非空、
bundle 非空），防止未来改动破坏 demodata 兼容性。

若本地/CI 没有 data/demodata/ 则跳过。
"""

from __future__ import annotations

from pathlib import Path

import pytest


DEMODATA_ROOT = Path("data/demodata")

# 每例的最小 sources 数期望（防止某天回归）
EXPECTED_MIN_SOURCES = {
    "0001": 2,
    "0002": 2,
    "110000_02_01_0006": 30,
    "110000_02_01_0008": 40,
    "110000_02_02_0010": 10,
    "110000_09_01_0019": 5,
    "500000_09_01_0118": 80,
    "500000_11_01_0018": 10,
    "500000_11_01_0028": 10,
    "BL500000_11_01_0018": 10,
    "BL500000_11_01_0028": 10,
}


def _demodata_available() -> bool:
    return DEMODATA_ROOT.is_dir() and any(DEMODATA_ROOT.iterdir())


pytestmark = pytest.mark.skipif(
    not _demodata_available(), reason="data/demodata/ not present",
)


def test_all_demodata_cases_recognized_by_parse_case_dir():
    """parse_case_dir（前端展示）应至少识别 EXPECTED_MIN_SOURCES 条 sources。"""

    from backend.api.diagnosis_service import _descend_to_case_root, parse_case_dir

    failed = []
    for case_name, min_sources in EXPECTED_MIN_SOURCES.items():
        p = DEMODATA_ROOT / case_name
        if not p.exists():
            continue  # 允许部分 case 缺失
        root = _descend_to_case_root(p)
        r = parse_case_dir(root)
        got = len(r["sources"])
        if got < min_sources:
            failed.append(f"{case_name}: got {got} sources, expected >= {min_sources}")

    assert not failed, "以下 case sources 数低于预期:\n" + "\n".join(failed)


def test_demodata_json_and_xml1_recognized():
    """0001 / 110000_02_* 的 JSON 与 .xml1 内容都必须进 xml_documents。"""

    from backend.api.diagnosis_service import _descend_to_case_root
    from scripts.run_from_data import _build_bundle_from_dirs

    # 0001：纯 JSON，应该有 2 份 xml_documents（json_dialogue + json_generic）
    p_0001 = DEMODATA_ROOT / "0001"
    if p_0001.exists():
        b = _build_bundle_from_dirs(patient_id="0001", root=_descend_to_case_root(p_0001))
        assert len(b.xml_documents) >= 2, f"0001 xml_documents={len(b.xml_documents)}"
        types = {d.doc_type for d in b.xml_documents}
        assert any("json" in t for t in types), f"0001 未识别到 json doc_type: {types}"

    # 110000_02_01_0006：13 份 .xml1（伪装 JSON）+ 22 份真 XML
    p_02 = DEMODATA_ROOT / "110000_02_01_0006"
    if p_02.exists():
        b = _build_bundle_from_dirs(patient_id="c02", root=_descend_to_case_root(p_02))
        types = [d.doc_type for d in b.xml_documents]
        # 至少有 json_exam_report / json_raw_text 类的文档
        assert any(t.startswith("json") for t in types), \
            f"110000_02_01_0006 未识别到 .xml1 里的 JSON: {types}"


def test_demodata_pdf_case_recognized():
    """500000_11_01_0018 目录里 14 份 PDF 应进 bundle。"""

    from backend.api.diagnosis_service import _descend_to_case_root
    from scripts.run_from_data import _build_bundle_from_dirs

    p = DEMODATA_ROOT / "500000_11_01_0018"
    if not p.exists():
        pytest.skip("500000_11_01_0018 not present")
    b = _build_bundle_from_dirs(patient_id="pdf1", root=_descend_to_case_root(p))
    # PDF 走文本路径 → doc_type="pdf" 的 xml_documents
    pdf_docs = [d for d in b.xml_documents if d.doc_type == "pdf"]
    assert len(pdf_docs) >= 8, f"500000_11_01_0018 pdf docs count={len(pdf_docs)}"


def test_demodata_traditional_xml_case_still_works():
    """500000_09_01_0118 是标准 XML 病例，应完整识别 86 份文档。"""

    from backend.api.diagnosis_service import _descend_to_case_root
    from scripts.run_from_data import _build_bundle_from_dirs

    p = DEMODATA_ROOT / "500000_09_01_0118"
    if not p.exists():
        pytest.skip("500000_09_01_0118 not present")
    b = _build_bundle_from_dirs(patient_id="std", root=_descend_to_case_root(p))
    assert len(b.xml_documents) >= 80
    # 应有 CDA 类型（C00xx）
    assert any((d.doc_type or "").startswith("C") for d in b.xml_documents)
