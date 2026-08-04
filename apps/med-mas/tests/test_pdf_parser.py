"""tests.test_pdf_parser

PDF 智能双路径门面单元测试。核心验证：
- 空/损坏 PDF → path="empty"/"failed"，不崩
- 有文本层 PDF → path="text"，产出 RawXmlDocument（title / sections / entries）
- 无文本层 PDF（合成的空白扫描版）→ path="render"，产出 RawDicomSeries(modality="PDF")
- convert_pdf_bundle 目录批量
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

pypdf = pytest.importorskip("pypdf")
fitz = pytest.importorskip("fitz")  # pymupdf


def _make_text_pdf(text: str = "Hello World from a text-layer PDF for testing."*20) -> bytes:
    """用 reportlab 构造含文本层的最小 PDF。若 reportlab 不装则 fallback pypdf writer。"""

    try:
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.setFont("Helvetica", 12)
        y = 800
        for line in text.split(". "):
            c.drawString(50, y, line)
            y -= 15
            if y < 50:
                c.showPage()
                y = 800
        c.save()
        return buf.getvalue()
    except ImportError:
        # fallback: 用 pymupdf 直接生成
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 100), text, fontsize=12)
        buf = doc.tobytes()
        doc.close()
        return buf


def _make_blank_pdf() -> bytes:
    """构造一份完全空白（无文本层）的 PDF。"""

    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_parse_pdf_smart_text_path(tmp_path):
    """有文本层的 PDF → path='text' + xml_document。"""

    from backend.parsers.pdf_parser import parse_pdf_smart

    pdf = tmp_path / "text.pdf"
    pdf.write_bytes(_make_text_pdf())

    result = parse_pdf_smart(pdf, patient_id="test_text")
    assert result["path"] == "text", f"expected text path, got {result}"
    assert result["xml_document"] is not None
    assert result["dicom_series"] is None
    doc = result["xml_document"]
    assert doc.doc_type == "pdf"
    assert "PDF" in doc.parsed["title"]
    assert len(doc.parsed["sections"]) == 1
    entries = doc.parsed["sections"][0]["entries"]
    assert len(entries) >= 1
    assert all(e["kind"] == "observation" for e in entries)
    assert all(len(str(e.get("value") or "")) > 0 for e in entries)


def test_parse_pdf_smart_render_fallback(tmp_path):
    """无文本层的空白 PDF → path='render' + dicom_series(modality=PDF)。"""

    from backend.parsers.pdf_parser import parse_pdf_smart

    pdf = tmp_path / "blank.pdf"
    pdf.write_bytes(_make_blank_pdf())

    result = parse_pdf_smart(
        pdf,
        patient_id="test_render",
        output_dir=tmp_path / "out",
    )
    # 空白 PDF：文本抽不出，走 render fallback；render 出一张空白 PNG
    assert result["path"] == "render", f"expected render fallback, got {result}"
    assert result["dicom_series"] is not None
    assert result["xml_document"] is None
    series = result["dicom_series"]
    assert series.modality == "PDF"
    assert series.body_part == "Document"
    assert len(series.image_assets) >= 1
    for asset in series.image_assets:
        assert Path(asset.path).exists()
        assert asset.modality_category == "document"


def test_parse_pdf_smart_nonexistent(tmp_path):
    """不存在的文件：path='failed'，不崩。"""

    from backend.parsers.pdf_parser import parse_pdf_smart

    result = parse_pdf_smart(tmp_path / "nope.pdf", patient_id="test_ne")
    assert result["path"] == "failed"


def test_convert_pdf_bundle(tmp_path):
    """目录批量：混合有文本 + 空白 PDF，都能被正确路由。"""

    from backend.parsers.pdf_parser import convert_pdf_bundle

    (tmp_path / "a.pdf").write_bytes(_make_text_pdf("Text PDF A with more content. "*30))
    (tmp_path / "b.pdf").write_bytes(_make_blank_pdf())

    out = convert_pdf_bundle(
        tmp_path,
        patient_id="test_bundle",
        output_dir=tmp_path / "out",
    )
    # a.pdf 走文本路径 → xml_documents 有 1 条
    # b.pdf 走 render 路径 → dicom_series 有 1 条
    assert len(out["xml_documents"]) == 1
    assert len(out["dicom_series"]) == 1


def test_pdf_modality_specialty():
    """PDF modality → general specialty。"""

    from backend.agents.vision_specialist_agent import _modality_to_specialty

    assert _modality_to_specialty("PDF") == "general"
    assert _modality_to_specialty("OTHER") == "general"


def test_pdf_render_cache(tmp_path):
    """第二次调用命中 manifest.json 缓存，不重复 render。"""

    from backend.parsers.pdf_parser import parse_pdf_smart

    pdf = tmp_path / "blank.pdf"
    pdf.write_bytes(_make_blank_pdf())
    out_dir = tmp_path / "out"

    r1 = parse_pdf_smart(pdf, patient_id="cache", output_dir=out_dir)
    assert r1["path"] == "render"
    png_path = Path(r1["dicom_series"].image_assets[0].path)
    mtime_1 = png_path.stat().st_mtime

    r2 = parse_pdf_smart(pdf, patient_id="cache", output_dir=out_dir)
    assert r2["path"] == "render"
    png_path_2 = Path(r2["dicom_series"].image_assets[0].path)
    # 相同路径且未被重写
    assert png_path == png_path_2
    assert png_path_2.stat().st_mtime == mtime_1
