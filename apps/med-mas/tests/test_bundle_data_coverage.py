"""tests.test_bundle_data_coverage

对比赛数据"每例缺失不同"场景的鲁棒性回归。
覆盖 12 种数据组合，验证 :func:`scripts.run_from_data._build_bundle_from_dirs`
在任何非空组合下都能产出非空 bundle（xml_documents + dicom_series + ecg_records
之和 >= 1），且各分类文件都真的进入了对应字段。

不要测试 workflow 端到端（那需要 vLLM），只测 bundle 组装层的分派。
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

# 需要的可选依赖：跑不了直接 skip 单个测（不影响其他）
pypdf = pytest.importorskip("pypdf")
fitz = pytest.importorskip("fitz")


# ---------------------------------------------------------------------------
# helpers to synthesize files
# ---------------------------------------------------------------------------
def _write_text_pdf(path: Path, text: str = "医院检查报告：血常规 白细胞 8.5 x10^9/L 正常。"*20) -> None:
    """写一份含文本层的 PDF。"""

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 100), text[:4000], fontsize=10)
    doc.save(str(path))
    doc.close()


def _write_blank_pdf(path: Path) -> None:
    """写一份无文本层的空白 PDF（走 render 路径）。"""

    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    with open(path, "wb") as f:
        w.write(f)


def _write_png(path: Path, size=(200, 200)) -> None:
    from PIL import Image
    Image.new("RGB", size, (128, 128, 128)).save(path, format="PNG")


def _write_txt(path: Path, content: str = "临床记录：患者主诉胸痛，持续 3 小时。BP 158/95, HR 92。"*10) -> None:
    path.write_text(content, encoding="utf-8")


def _write_cda_xml(path: Path) -> None:
    """写一份最小 HL7 v3 CDA 兼容 XML（能被 hl7_xml_parser 接受）。"""

    xml = """<?xml version="1.0" encoding="UTF-8"?>
<ClinicalDocument xmlns="urn:hl7-org:v3">
  <title>入院记录</title>
  <recordTarget>
    <patientRole>
      <id extension="110000_01_01_0001"/>
      <patient>
        <name>test_patient</name>
        <administrativeGenderCode code="F"/>
      </patient>
    </patientRole>
  </recordTarget>
  <component>
    <structuredBody>
      <component>
        <section>
          <title>主诉</title>
          <text>胸痛 3 小时。</text>
        </section>
      </component>
    </structuredBody>
  </component>
</ClinicalDocument>
"""
    path.write_text(xml, encoding="utf-8")


# ---------------------------------------------------------------------------
# combinations: each fixture builds a case_dir; each test verifies bundle
# ---------------------------------------------------------------------------
def _bundle_counts(bundle) -> dict:
    return {
        "xml": len(bundle.xml_documents),
        "dicom": len(bundle.dicom_series),
        "ecg": len(bundle.ecg_records),
        "total": len(bundle.xml_documents) + len(bundle.dicom_series) + len(bundle.ecg_records),
        "modalities": sorted({s.modality for s in bundle.dicom_series}),
        "doc_types": sorted({d.doc_type for d in bundle.xml_documents}),
    }


def _run_bundle(tmp_path, case_id="test_case"):
    from scripts.run_from_data import _build_bundle_from_dirs
    return _build_bundle_from_dirs(patient_id=case_id, root=tmp_path)


# 1) 只有 XML CDA
def test_case_only_xml(tmp_path):
    (tmp_path / "文书资料").mkdir()
    _write_cda_xml(tmp_path / "文书资料" / "admit.xml")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1
    assert c["total"] >= 1


# 2) 只有 PDF（文本层）
def test_case_only_pdf_text(tmp_path):
    (tmp_path / "文书资料").mkdir()
    _write_text_pdf(tmp_path / "文书资料" / "report.pdf")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1  # 文本路径归 xml
    assert "pdf" in c["doc_types"]


# 3) 只有 PDF（扫描版 → render → dicom_series modality="PDF"）
def test_case_only_pdf_scanned(tmp_path):
    (tmp_path / "文书资料").mkdir()
    _write_blank_pdf(tmp_path / "文书资料" / "scan.pdf")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert "PDF" in c["modalities"]
    assert c["total"] >= 1


# 4) 只有 PNG/JPG/BMP
def test_case_only_raster(tmp_path):
    (tmp_path / "医学影像" / "手机拍照").mkdir(parents=True)
    _write_png(tmp_path / "医学影像" / "手机拍照" / "a.png")
    _write_png(tmp_path / "医学影像" / "手机拍照" / "b.jpg")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert "OTHER" in c["modalities"]
    assert c["total"] >= 1


# 5) 只有 TXT
def test_case_only_txt(tmp_path):
    (tmp_path / "文书资料").mkdir()
    _write_txt(tmp_path / "文书资料" / "护理记录.txt")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1
    assert "text" in c["doc_types"]


# 6) 只有 MD
def test_case_only_md(tmp_path):
    (tmp_path / "文书资料").mkdir()
    (tmp_path / "文书资料" / "case.md").write_text(
        "# 患者信息\n\n姓名：李四\n\n## 主诉\n胸痛 2 小时。"*5, encoding="utf-8",
    )
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1


# 7) XML + PDF 混合
def test_case_xml_plus_pdf(tmp_path):
    (tmp_path / "文书资料").mkdir()
    _write_cda_xml(tmp_path / "文书资料" / "a.xml")
    _write_text_pdf(tmp_path / "文书资料" / "b.pdf")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 2  # 1 CDA + 1 pdf_text


# 8) XML + Raster 混合
def test_case_xml_plus_raster(tmp_path):
    (tmp_path / "文书资料").mkdir()
    (tmp_path / "医学影像" / "眼底").mkdir(parents=True)
    _write_cda_xml(tmp_path / "文书资料" / "a.xml")
    _write_png(tmp_path / "医学影像" / "眼底" / "fundus.png")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1
    assert "OTHER" in c["modalities"]


# 9) 平铺 flat 目录（无子目录，所有文件挤在 root）—— 之前的 bug 场景
def test_case_flat_root_xml(tmp_path):
    """XML 文件直接放在 root，没有 文书资料 子目录。"""

    _write_cda_xml(tmp_path / "admit.xml")
    _write_cda_xml(tmp_path / "lab.xml")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 2, f"flat root xml files not picked up: {c}"


def test_case_flat_root_pdf(tmp_path):
    _write_text_pdf(tmp_path / "report.pdf")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["total"] >= 1


def test_case_flat_root_mixed(tmp_path):
    """Flat root 同时含 XML + PDF + TXT + PNG，四类都要被抓到。"""

    _write_cda_xml(tmp_path / "note.xml")
    _write_text_pdf(tmp_path / "lab.pdf")
    _write_txt(tmp_path / "shift.txt")
    _write_png(tmp_path / "photo.png")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    # XML CDA + PDF文本 + TXT → 3 xml_documents
    # PNG → 1 raster series
    assert c["xml"] >= 3, f"flat root mixed: expected >=3 xml, got {c}"
    assert "OTHER" in c["modalities"]


# 10) 完全空目录：明确应该 total==0（供上层 raise 400）
def test_case_empty_dir(tmp_path):
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["total"] == 0


# 11) 目录名乱起（不符合任何关键字），但含 XML
def test_case_random_dir_name(tmp_path):
    (tmp_path / "wtf_random_folder_name").mkdir()
    _write_cda_xml(tmp_path / "wtf_random_folder_name" / "a.xml")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 1, f"随意命名的目录含 xml 也应被抓到: {c}"


# 12) 全部格式一起来（XML + DCM 缺 + aECG 缺 + PDF + PNG + TXT）
def test_case_maximal_no_dicom(tmp_path):
    (tmp_path / "文书资料").mkdir()
    (tmp_path / "检验报告").mkdir()
    (tmp_path / "医学影像" / "杂图").mkdir(parents=True)
    _write_cda_xml(tmp_path / "文书资料" / "a.xml")
    _write_text_pdf(tmp_path / "检验报告" / "b.pdf")
    _write_txt(tmp_path / "文书资料" / "note.txt")
    _write_png(tmp_path / "医学影像" / "杂图" / "x.png")
    b = _run_bundle(tmp_path)
    c = _bundle_counts(b)
    assert c["xml"] >= 3        # CDA + pdf_text + text
    assert "OTHER" in c["modalities"]
