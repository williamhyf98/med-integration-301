"""
backend.parsers.pdf_parser
--------------------------

PDF 智能双路径解析器。参考 :mod:`backend.parsers.dicom_parser` 和
:mod:`backend.parsers.wsi_parser` 的门面组织。

速度优先策略
~~~~~~~~~~~~
- **主路径**：`pypdf` 抽文本层（10-50 ms/页），若抽出 >= ``min_text_chars_for_text_path``
  个字符，走文本路径 → 组成 :class:`RawXmlDocument` 塞进 workflow
  （specialist_agent 会像看 CDA 一样读取，无需 VLM）
- **降级路径**：文本抽取失败/为空/太少（扫描版 PDF），走 pymupdf render
  每页 PNG（150 dpi 默认，可调）→ :class:`RawDicomSeries(modality="PDF")` 
  → vision_specialist_agent 判读

两条路径都做了速度护栏：
- 文本路径：最多抽 ``max_pages_text`` 页（默认 50），单页最长
  ``max_chars_per_page``（默认 8000）
- render 路径：最多 render ``max_pages_render`` 页（默认 20），dpi 
  ``render_dpi`` 默认 150，单页 PNG 约 200-500 KB

缓存：render 后的 PNG 落到 ``data/derived/pdf/<patient_id>/pdf_src_<sha1>/``，
命中 ``manifest.json`` 直接读回。
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from backend.core.state import DicomImageAsset, RawDicomSeries, RawXmlDocument
from backend.utils.logger import get_logger

logger = get_logger(__name__)


PDF_MODALITY = "PDF"
PDF_MANIFEST_NAME = "manifest.json"
PDF_SUFFIXES = {".pdf"}

# 智能路由阈值：文本层字符数 >= 此值才走文本路径；否则视为扫描版走 render
_MIN_TEXT_CHARS_FOR_TEXT_PATH = 200

# 硬护栏
_MAX_PAGES_TEXT = 50
_MAX_CHARS_PER_PAGE = 8000
_MAX_PAGES_RENDER = 20
_DEFAULT_RENDER_DPI = 150


# ---------------------------------------------------------------------------
# 单文件门面：智能路由
# ---------------------------------------------------------------------------
def parse_pdf_smart(
    pdf_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """智能解析单个 PDF：文本路径优先，扫描版 fallback 到 render。

    Returns
    -------
    dict:
        {
          "path": "text" | "render" | "empty" | "failed",
          "xml_document": Optional[RawXmlDocument],   # 文本路径产物
          "dicom_series": Optional[RawDicomSeries],   # render 路径产物
          "text_len": int,
          "n_pages": int,
          "reason": str,
        }
    """

    p = Path(pdf_path)
    if not p.is_file():
        return {"path": "failed", "reason": f"not a file: {p}"}

    # 1) 尝试抽文本层
    try:
        text, n_pages_text, n_pages_total = _extract_text_layer(
            p, max_pages=_MAX_PAGES_TEXT, max_chars_per_page=_MAX_CHARS_PER_PAGE,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "pdf_parser.text_extract failed",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        text = ""
        n_pages_text = 0
        n_pages_total = 0

    text_len = len(text.strip())

    if text_len >= _MIN_TEXT_CHARS_FOR_TEXT_PATH:
        # 文本路径：极快。把文本拆成 page-sized "observation" entries，
        # 复用 specialist_agent._render_document 的 CDA 通路（title + sections + entries）
        page_entries = _split_text_into_page_entries(text)
        doc_id = f"pdf_{hashlib.sha1(str(p.resolve()).encode('utf-8')).hexdigest()[:12]}"
        doc = RawXmlDocument(
            doc_id=doc_id,
            doc_type="pdf",
            parsed={
                "title": f"PDF：{p.stem}",
                "doc_type": "pdf",
                "sections": [{
                    "title": f"PDF 全文（{n_pages_text}/{n_pages_total} 页含文本层）",
                    "code": None,
                    "code_display": None,
                    "text": None,
                    "entries": page_entries,
                }],
                "n_sections": 1,
                "n_entries": len(page_entries),
                "source_path": str(p),
                "_pdf_kind": "text_layer",
                "_n_pages_extracted": n_pages_text,
                "_n_pages_total": n_pages_total,
                "_text_len": text_len,
            },
            source_path=str(p),
        )
        return {
            "path": "text",
            "xml_document": doc,
            "dicom_series": None,
            "text_len": text_len,
            "n_pages": n_pages_total,
            "reason": f"extracted {text_len} chars from {n_pages_text}/{n_pages_total} pages",
        }

    # 2) fallback：render 每页 PNG，走 VLM
    try:
        series = _render_pages_to_series(
            p,
            patient_id=patient_id,
            output_dir=output_dir,
            force=force,
            max_pages=_MAX_PAGES_RENDER,
            dpi=_DEFAULT_RENDER_DPI,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "pdf_parser.render_fallback failed",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        return {
            "path": "failed",
            "xml_document": None,
            "dicom_series": None,
            "text_len": text_len,
            "n_pages": n_pages_total,
            "reason": f"text-layer too short ({text_len} chars) and render failed: {exc}",
        }

    if series is None or not series.image_assets:
        return {
            "path": "empty",
            "xml_document": None,
            "dicom_series": None,
            "text_len": text_len,
            "n_pages": n_pages_total,
            "reason": "no text and no renderable pages",
        }

    return {
        "path": "render",
        "xml_document": None,
        "dicom_series": series,
        "text_len": text_len,
        "n_pages": n_pages_total,
        "reason": f"scanned PDF → rendered {len(series.image_assets)} pages @ {_DEFAULT_RENDER_DPI} dpi",
    }


# ---------------------------------------------------------------------------
# 目录门面：批量处理一个目录下所有 PDF
# ---------------------------------------------------------------------------
def convert_pdf_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    force: bool = False,
) -> Dict[str, List[Any]]:
    """扫描目录下所有 PDF，智能路由每份。

    Returns
    -------
    dict:
        {
          "xml_documents": [RawXmlDocument, ...],   # 文本路径产物
          "dicom_series":  [RawDicomSeries, ...],   # render 路径产物
        }
    """

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        return {"xml_documents": [], "dicom_series": []}

    pdfs = sorted(
        p for p in d.rglob("*")
        if p.is_file() and p.suffix.lower() in PDF_SUFFIXES and not p.name.startswith(".")
    )
    if not pdfs:
        return {"xml_documents": [], "dicom_series": []}

    xml_docs: List[RawXmlDocument] = []
    series_list: List[RawDicomSeries] = []
    for p in pdfs:
        result = parse_pdf_smart(
            p, patient_id=patient_id, output_dir=output_dir, force=force,
        )
        if result.get("xml_document") is not None:
            xml_docs.append(result["xml_document"])
        if result.get("dicom_series") is not None:
            series_list.append(result["dicom_series"])
        logger.info(
            "pdf_parser.route",
            extra={
                "path": str(p),
                "route": result.get("path"),
                "text_len": result.get("text_len"),
                "n_pages": result.get("n_pages"),
                "reason": result.get("reason"),
            },
        )

    return {"xml_documents": xml_docs, "dicom_series": series_list}


# ---------------------------------------------------------------------------
# 内部：文本层抽取（pypdf）
# ---------------------------------------------------------------------------
def _extract_text_layer(
    path: Path, *, max_pages: int, max_chars_per_page: int,
) -> tuple[str, int, int]:
    """返回 (合并文本, 有文本的页数, 总页数)。"""

    import pypdf  # type: ignore

    reader = pypdf.PdfReader(str(path))
    n_total = len(reader.pages)
    parts: List[str] = []
    n_with_text = 0
    for i, page in enumerate(reader.pages[:max_pages]):
        try:
            t = page.extract_text() or ""
        except Exception:
            continue
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t).strip()
        if not t:
            continue
        if len(t) > max_chars_per_page:
            t = t[:max_chars_per_page] + "…"
        parts.append(f"[Page {i + 1}]\n{t}")
        n_with_text += 1

    return "\n\n".join(parts), n_with_text, n_total


def _split_text_into_page_entries(text: str) -> List[Dict[str, Any]]:
    """把 '[Page N]\\n...' 结构文本拆成 CDA-style observation entries。

    每页一条 observation：code_display="Page N"，value=页内文本；供
    specialist_agent._render_document 通吃。
    """

    entries: List[Dict[str, Any]] = []
    # 按 [Page N] 边界拆
    parts = re.split(r"\[Page (\d+)\]\n?", text)
    # split 结果形如 ['', '1', '页1文本', '2', '页2文本', ...]
    i = 1
    while i + 1 < len(parts):
        page_no = parts[i].strip()
        body = parts[i + 1].strip()
        if body:
            entries.append({
                "kind": "observation",
                "code_display": f"Page {page_no}",
                "code": f"pdf_page_{page_no}",
                "value": body,
                "value_type": "ST",
            })
        i += 2
    # 若没有 [Page N] 结构（罕见），整体作为一条
    if not entries and text.strip():
        entries.append({
            "kind": "observation",
            "code_display": "PDF Full Text",
            "code": "pdf_full",
            "value": text.strip(),
            "value_type": "ST",
        })
    return entries


# ---------------------------------------------------------------------------
# 内部：render fallback（pymupdf）
# ---------------------------------------------------------------------------
def _render_pages_to_series(
    path: Path,
    *,
    patient_id: str,
    output_dir: Optional[Union[str, Path]],
    force: bool,
    max_pages: int,
    dpi: int,
) -> Optional[RawDicomSeries]:
    """把 PDF 每页 render 成 PNG，返回一条 RawDicomSeries(modality=PDF)。"""

    try:
        import fitz  # type: ignore  # PyMuPDF
    except ImportError:
        logger.error(
            "pdf_parser.render requires pymupdf; install with 'pip install pymupdf'"
        )
        return None

    out_root = Path(output_dir) if output_dir else Path("data/derived/pdf")
    src_hash = hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:8]
    patient_out = out_root / _safe_dirname(patient_id) / f"pdf_src_{src_hash}"
    manifest_path = patient_out / PDF_MANIFEST_NAME

    # 缓存命中
    manifest: Optional[Dict[str, Any]] = None
    if manifest_path.exists() and not force:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            logger.info(
                "pdf_parser.render cache hit",
                extra={"patient_id": patient_id, "manifest": str(manifest_path)},
            )
        except Exception:
            manifest = None

    image_paths: List[str] = []
    n_pages_total = 0
    if manifest is not None:
        image_paths = manifest.get("image_paths") or []
        n_pages_total = manifest.get("n_pages_total") or 0

    if not image_paths:
        patient_out.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(str(path))
        try:
            n_pages_total = doc.page_count
            for i in range(min(max_pages, n_pages_total)):
                page = doc.load_page(i)
                pix = page.get_pixmap(dpi=dpi)
                out_png = patient_out / f"page_{i + 1:03d}.png"
                pix.save(str(out_png))
                image_paths.append(str(out_png))
        finally:
            doc.close()

        manifest_body = {
            "source_path": str(path),
            "n_pages_total": n_pages_total,
            "n_pages_rendered": len(image_paths),
            "dpi": dpi,
            "image_paths": image_paths,
        }
        try:
            manifest_path.write_text(
                json.dumps(manifest_body, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "pdf_parser.render manifest write failed",
                extra={"exc": str(exc)[:200]},
            )

    if not image_paths:
        return None

    # 组一条 RawDicomSeries(modality="PDF")
    sid = f"pdf_{hashlib.sha1(str(path.resolve()).encode('utf-8')).hexdigest()[:12]}"
    image_assets: List[DicomImageAsset] = []
    for i, ip in enumerate(image_paths):
        image_assets.append(
            DicomImageAsset(
                path=ip,
                kind="still",
                caption=(
                    f"PDF page {i + 1}/{n_pages_total} of '{path.stem}' "
                    f"(rendered from scanned PDF, {dpi} dpi)."
                ),
                modality_category="document",
                source_dicom_path=str(path),
            )
        )

    return RawDicomSeries(
        series_id=sid,
        modality=PDF_MODALITY,
        body_part="Document",
        meta={
            "instance_count": len(image_assets),
            "pdf_source": path.name,
            "n_pages_total": n_pages_total,
            "n_pages_rendered": len(image_assets),
            "render_dpi": dpi,
        },
        source_path=str(path.parent),
        series_description=f"PDF: {path.stem}",
        image_assets=image_assets,
    )


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _safe_dirname(name: str) -> str:
    return "".join(c if c.isalnum() or c in {"-", "_", "."} else "_" for c in str(name)) or "unknown"


__all__ = [
    "parse_pdf_smart",
    "convert_pdf_bundle",
    "PDF_MODALITY",
    "PDF_MANIFEST_NAME",
    "PDF_SUFFIXES",
]
