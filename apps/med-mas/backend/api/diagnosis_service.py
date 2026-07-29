"""
backend.api.diagnosis_service
-----------------------------

前端 ``/api/diagnosis/*`` 6 个接口的业务逻辑层。对齐组长
``serve_vllm.py`` 中同名接口的返回契约。

职责边界
~~~~~~~~
- 病例目录扫描 / 上传落盘 / XML CDA 抽取 / DICOM 帧渲染
- workflow 桥接：把 case_id → RawDataBundle → 走完整 LangGraph →
  返回 :class:`SOAPReport`
- SQLite 持久化：每次 generate 后写 cases + reports 两张表

铁律
~~~~
- 本模块不直接注册 FastAPI endpoint；由 ``diagnosis_routes.py`` 组装
- 不写死 case 目录路径；一律通过 ``get_settings().app.data_root``
- 上传落盘目录一律通过 ``get_settings().app.uploads_dir``
- 路径穿越（``..``）在 :func:`_safe_case_dir` 与 :func:`_resolve_case_file`
  统一防守
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, UploadFile, status

from backend.core.config import get_settings
from backend.core.state import (
    DIAGNOSIS_SECTION_TITLES,
    ClinicalFeature,
    RawDataBundle,
    RawDicomSeries,
    RawEcgRecord,
    RawXmlDocument,
    initial_state,
)
from backend.core.storage import (
    CaseRecord,
    ReportRecord,
    clear_case_parsed_cache,
    get_case,
    get_report,
    list_cases,
    list_reports,
    update_case_parsed_cache,
    upsert_case,
    upsert_report,
)
from backend.core.workflow import build_workflow, run_workflow
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 常量：与组长 serve_vllm.py::CASE_CATEGORY_TYPE 一致
# ---------------------------------------------------------------------------
CASE_CATEGORY_TYPE: Dict[str, str] = {
    "文书资料": "medical_record",
    "检查报告": "exam_report",
    "检验报告": "lab_report",
    "医学影像": "medical_image",
}


_CDA_NOISE = {
    "无", "None", "", "-", "***", "false", "true", "已审核",
    "正常访问保密级别", "无备注信息",
}

_CASE_ID_RE = re.compile(r"^[\w\-.]+$")

# 扫描服务器病例目录时的黑名单：这些是 med-mas 自己的运行时子目录（不是病例）。
# 若 APP_DATA_ROOT 与 uploads_dir / derived 恰好在同一父目录（例如默认
# APP_DATA_ROOT=data 时 data/uploads/ 与 data/derived/ 都在下面），必须把
# 它们跳过，否则会被误当成"病例"落进 cases 表。
_RESERVED_SUBDIR_NAMES = {
    "uploads",       # 前端上传落盘目录
    "derived",       # DICOM/ECG 渲染产物目录（dicom/、ecg/）
    "med-mas.db",    # SQLite 主库
    "med-mas.db-wal",
    "med-mas.db-shm",
    "__pycache__",
    ".git",
    ".DS_Store",
}


# ---------------------------------------------------------------------------
# 目录扫描 / 病例注册
# ---------------------------------------------------------------------------
def _data_root() -> Path:
    """服务器端病例根目录。"""

    return Path(get_settings().app.data_root).resolve()


def _uploads_root() -> Path:
    """前端上传落盘根目录。"""

    p = Path(get_settings().app.uploads_dir).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def _safe_case_dir(case_id: str) -> Path:
    """定位 case 目录（server / upload / external 三种来源）；防路径穿越。

    查找优先级：
      1. ``upload_*`` 前缀 → ``uploads_dir/<case_id>``
      2. ``data_root/<case_id>``
      3. 兜底：从 SQLite ``cases.data_dir`` 读绝对路径（external path 场景，
         用户通过 "配置服务器路径" 扫描 ``/data/xxx`` 登记的 case）

    ⚠️ 返回的是**磁盘上直接对应 case_id 的目录**，不做"下钻找分类子目录"处理。
    需要拼 rel 或找分类目录的调用方应改用 :func:`_get_case_root`。
    """

    if not case_id or not _CASE_ID_RE.match(case_id):
        raise HTTPException(status_code=400, detail=f"Illegal case_id: {case_id!r}")

    # upload 病例：id 形如 upload_<uuid>
    if case_id.startswith("upload_"):
        p = _uploads_root() / case_id
        p = p.resolve()
        if p.exists() and p.is_dir():
            return p
    else:
        p = (_data_root() / case_id).resolve()
        if p.exists() and p.is_dir():
            return p

    # 兜底：从 SQLite 反查 data_dir 绝对路径（scan-path 登记的 external case）
    # NOTE: 这里是 sync 上下文（_safe_case_dir 是同步函数），只能用 sqlite3 直连；
    # 但 storage.get_case 是 async，需要另开 helper 或从调用方传入。为简单起见，
    # 我们在 storage 里同步开一次连接读单行。
    try:
        from backend.core.storage import _sync_get_case_data_dir
        ext = _sync_get_case_data_dir(case_id)
    except Exception:
        ext = None
    if ext:
        p = Path(ext).resolve()
        if p.exists() and p.is_dir():
            return p

    raise HTTPException(
        status_code=404, detail=f"case dir not found: {case_id}"
    )


def _descend_to_case_root(case_dir: Path, max_depth: int = 3) -> Path:
    """若当前层没有分类子目录（``文书资料/检查报告/检验报告/医学影像``）但
    只有一个子目录，就向下钻，最多 ``max_depth`` 层。

    动机
    ~~~~
    前端 ``<input webkitdirectory>`` 上传目录时 ``webkitRelativePath`` 会
    保留用户拖入的顶级文件夹名（例如拖 ``FA001/`` 就是 ``FA001/*``；拖
    ``FA001/110000_..._0001/`` 就是 ``110000_..._0001/*``）。上传后磁盘上
    可能是 ``upload_XXX/FA001/110000_..._0001/{4 类}``，而 :func:`parse_case_dir`
    只查 ``case_dir/{4 类}`` 一层，扫不到 → sources 为空 → 前端左中都空。

    此函数在解析前先自动往下钻若干层，直到找到含有分类子目录的层级；
    ``save_upload_case`` 里也会剥掉共同前缀（双保险）。
    """

    for _ in range(max_depth):
        if any((case_dir / c).is_dir() for c in CASE_CATEGORY_TYPE):
            return case_dir
        subs = [d for d in case_dir.iterdir() if d.is_dir() and not d.name.startswith(".")]
        if len(subs) == 1:
            case_dir = subs[0]
        else:
            break
    return case_dir


def _get_case_root(case_id: str) -> Path:
    """定位 case 的**病例根目录**（含 4 类子目录的那一层）。

    所有需要拼 rel 或找分类目录的接口（``parse_case_dir`` /
    ``_resolve_case_file`` / ``dicom-frame`` / ``source-view``）都应该用
    这个函数而不是 :func:`_safe_case_dir`，才能保证前端拿到的 rel 与后端
    ``source-view`` 拼 rel 时基于同一个 case root。
    """

    return _descend_to_case_root(_safe_case_dir(case_id))


def _resolve_case_file(case_id: str, rel: str) -> Path:
    """定位 case 内部文件；防路径穿越。

    以 :func:`_get_case_root` 为基准（即"下钻后"的 case root），保证与
    ``sample-case`` 返回的 rel 一致。
    """

    if not rel or ".." in rel:
        raise HTTPException(status_code=400, detail="Illegal rel path")
    case_dir = _get_case_root(case_id)
    target = (case_dir / rel).resolve()
    # 必须在 case_dir 内
    try:
        target.relative_to(case_dir)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="Path escapes case directory"
        )
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"file not found: {rel}")
    return target


async def scan_server_cases() -> List[Dict[str, Any]]:
    """扫描 APP_DATA_ROOT 下每个子目录 → 一个 case_id。

    返回列表格式与组长 serve_vllm.py 契约完全一致：``{case_id, categories}``。
    同时把新发现的 case 落到 SQLite（source_type=server）。
    """

    root = _data_root()
    if not root.exists():
        logger.warning("diagnosis.data_root missing", extra={"path": str(root)})
        return []

    results: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        if not _CASE_ID_RE.match(entry.name):
            continue
        # 跳过 med-mas 自己的运行时子目录（uploads/derived/DB 等）
        if entry.name in _RESERVED_SUBDIR_NAMES:
            continue
        # 病例目录至少要含一个 CASE_CATEGORY_TYPE 中的分类子目录，
        # 否则视为无关目录（比如 __pycache__ / node_modules / 用户自造）
        cats = [c for c in CASE_CATEGORY_TYPE if (entry / c).is_dir()]
        if not cats:
            continue
        file_count = _count_files(entry)
        results.append({
            "case_id": entry.name,
            "categories": cats,
            "file_count": file_count,
            "data_dir": str(entry),
        })
        # 落 SQLite（idempotent）
        await upsert_case(CaseRecord(
            case_id=entry.name,
            title=f"真实病例 {entry.name}",
            source_type="server",
            data_dir=str(entry),
            file_count=file_count,
        ))
    return results


# 允许扫描外部路径的白名单前缀（防止 traversal）
# 默认放开 /home 与 /mnt 与 /data；比赛场景服务器只要不扫 /etc /root /proc 就 OK
_EXTERNAL_SCAN_FORBIDDEN = (
    "/etc", "/root", "/proc", "/sys", "/dev", "/boot", "/lib", "/usr/lib",
    "/var/log", "/var/run",
)


async def scan_external_path(
    root_path: str, *, source_type: str = "server",
) -> Dict[str, Any]:
    """扫描指定服务器绝对路径下的子目录 → 每个直接子目录视为一个 case。

    与 :func:`scan_server_cases` 相比，可指定任意路径（比赛场景数据集可能
    在 ``/data/bench2026/`` 或 ``/mnt/exam_cases/``）。
    - 必须是绝对路径
    - 拒绝一些系统敏感目录（防止意外扫 /etc 之类）
    - 每个子目录至少要含 CASE_CATEGORY_TYPE 中的一个分类子目录才视为 case
    - 每例登记进 SQLite（source_type 参数决定 tag），后续 generate-plan
      可以照常用 case_id 触发

    Returns
    -------
    ``{"base": <resolved_path>, "cases": [{case_id, categories, file_count, data_dir}, ...],
       "warning": Optional[str]}``
    """

    if not root_path or not root_path.strip():
        return {"base": "", "cases": [], "warning": "路径为空"}
    raw = root_path.strip()
    p = Path(raw)
    if not p.is_absolute():
        return {"base": raw, "cases": [], "warning": "必须是绝对路径（例如 /home/xxx/data）"}
    try:
        p = p.resolve(strict=False)
    except OSError:
        return {"base": raw, "cases": [], "warning": "路径解析失败"}
    resolved = str(p)
    for bad in _EXTERNAL_SCAN_FORBIDDEN:
        if resolved == bad or resolved.startswith(bad + "/"):
            return {"base": resolved, "cases": [],
                    "warning": f"禁止扫描系统目录：{bad}"}
    if not p.exists():
        return {"base": resolved, "cases": [], "warning": f"路径不存在：{resolved}"}
    if not p.is_dir():
        return {"base": resolved, "cases": [], "warning": f"不是目录：{resolved}"}

    results: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for top_entry in sorted(p.iterdir()):
        if top_entry.name.startswith("."):
            continue
        if not top_entry.is_dir():
            continue
        if not _CASE_ID_RE.match(top_entry.name):
            skipped.append(top_entry.name)
            continue
        if top_entry.name in _RESERVED_SUBDIR_NAMES:
            continue
        # 关键：case_id 必须用**顶层目录名**（例如 FA001_01），保证多份
        # 副本的 case_id 唯一；data_dir 保存**下钻后**的真实 4 类根路径，
        # 供 workflow 直接读取。
        case_id = top_entry.name
        real_dir = top_entry
        cats = [c for c in CASE_CATEGORY_TYPE if (real_dir / c).is_dir()]
        # 若顶层没有 4 类子目录，尝试下钻一层（FA001_01/110000_.../{4类}）
        if not cats:
            for sub in top_entry.iterdir():
                if sub.is_dir() and any((sub / c).is_dir() for c in CASE_CATEGORY_TYPE):
                    real_dir = sub
                    cats = [c for c in CASE_CATEGORY_TYPE if (real_dir / c).is_dir()]
                    break
        if not cats:
            skipped.append(top_entry.name)
            continue
        file_count = _count_files(real_dir)
        results.append({
            "case_id": case_id,
            "categories": cats,
            "file_count": file_count,
            "data_dir": str(real_dir),
        })
        await upsert_case(CaseRecord(
            case_id=case_id,
            title=f"病例 {case_id}",
            source_type=source_type,
            data_dir=str(real_dir),
            file_count=file_count,
        ))

    warn = None
    if results and skipped:
        warn = f"跳过 {len(skipped)} 个无 4 类子目录的目录"
    elif not results:
        warn = f"未找到有效病例目录（要求含至少 1 类：{'/'.join(CASE_CATEGORY_TYPE.keys())}）"
    return {"base": resolved, "cases": results, "warning": warn}


async def scan_uploaded_cases() -> List[Dict[str, Any]]:
    """扫描 uploads_dir 下所有 upload_* 目录。"""

    root = _uploads_root()
    out: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if not entry.name.startswith("upload_") or not entry.is_dir():
            continue
        cats = [c for c in CASE_CATEGORY_TYPE if (entry / c).is_dir()]
        out.append({
            "case_id": entry.name,
            "categories": cats,
            "file_count": _count_files(entry),
            "data_dir": str(entry),
        })
    return out


def _count_files(root: Path) -> int:
    n = 0
    for _p, _dirs, files in os.walk(root):
        n += len([f for f in files if not f.startswith(".")])
    return n


# ---------------------------------------------------------------------------
# CDA XML 抽取（对齐组长 extract_cda_text 语义，简化版）
# ---------------------------------------------------------------------------
def extract_cda_text(data: bytes, max_items: int = 60, max_chars: int = 2400) -> str:
    """从 HL7 CDA XML 字节中提取可读临床文本。"""

    import xml.etree.ElementTree as ET

    def _localname(tag: str) -> str:
        return tag.split("}", 1)[1] if "}" in tag else tag

    def _clean(s: Optional[str]) -> str:
        return re.sub(r"\s+", " ", s or "").strip()

    try:
        root = ET.fromstring(data)
    except Exception:
        txt = data.decode("utf-8", errors="ignore")
        txt = re.sub(r"<[^>]+>", " ", txt)
        return _clean(txt)[:max_chars]

    lines: List[str] = []
    seen: set = set()

    def add(s: str) -> None:
        s = _clean(s)
        if not s or s in _CDA_NOISE or s in seen or s.isdigit():
            return
        if len(s) < 2 and not re.search(r"[0-9]", s):
            return
        seen.add(s)
        lines.append(s)

    for sec in root.iter():
        if _localname(sec.tag) != "section":
            continue
        for t in sec.iter():
            if _localname(t.tag) in ("text", "paragraph", "content", "caption"):
                add("".join(t.itertext()))
        pairs: List[str] = []
        for obs in sec.iter():
            if _localname(obs.tag) != "observation":
                continue
            name = None
            val = None
            unit = None
            for c in obs:
                lc = _localname(c.tag)
                if lc == "code":
                    name = c.get("displayName")
                if lc == "value":
                    val = (
                        c.get("value") if c.get("value") is not None
                        else "".join(c.itertext()).strip()
                    )
                    unit = c.get("unit")
            if val and _clean(val) not in _CDA_NOISE and name not in (
                None, "检验项目代码", "标本状态", "检验结果代码", "标本类别", "操作次数",
            ):
                pairs.append(f"{name}:{_clean(val)}{unit or ''}")
        if pairs:
            add("；".join(pairs[:40]))

    body = "\n".join(lines[:max_items])
    return body[:max_chars]


# ---------------------------------------------------------------------------
# PDF 文本抽取（比赛新格式支持，2026-07-16）
# ---------------------------------------------------------------------------
# 用 pypdf（纯 Python，无 C 依赖，安装最省事）。逐页 extract_text() → 归并去
# 空白 → 截断到 max_chars。若 PDF 是扫描图（无文本层），返回空串 + status="failed"
# 由上层降级为"（PDF 无文本层，需 OCR 支持）"提示。
def extract_pdf_text(data: bytes, max_pages: int = 20, max_chars: int = 4000) -> str:
    """从 PDF 字节抽取纯文本；扫描版 PDF（无文本层）返回空串。"""

    try:
        import pypdf  # type: ignore
    except ImportError:
        return "（后端未安装 pypdf，无法解析 PDF）"

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        return f"（PDF 解析失败：{exc}）"

    pages_out: List[str] = []
    for i, page in enumerate(reader.pages[:max_pages]):
        try:
            t = page.extract_text() or ""
        except Exception:
            continue
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t).strip()
        if t:
            pages_out.append(f"[Page {i + 1}]\n{t}")
    body = "\n\n".join(pages_out)
    return body[:max_chars]


def _case_label_from_filename(name: str) -> str:
    """110000_01_01_0001_X光检查_90662312.xml → X光检查"""

    stem = re.sub(r"\.[^.]+$", "", name)
    stem = re.sub(r"^\d+_\d+_\d+_\d+_", "", stem)  # 去 caseid 前缀
    stem = re.sub(r"_\d+$", "", stem)  # 去尾部流水号
    return stem or name


# ---------------------------------------------------------------------------
# 单例解析：case_dir → sources[] + summaries[]
# ---------------------------------------------------------------------------
def parse_case_dir(case_dir: Path) -> Dict[str, List[Dict[str, Any]]]:
    """解析一个病例目录为 sources + summaries。

    文件粒度：
    - 文书/检查/检验：每份 XML = 1 source
    - 医学影像：按子目录聚合（每个子目录 = 1 source，含子目录内 DICOM 列表）

    自动下钻
    ~~~~~~~~
    若传入的 ``case_dir`` 当前层没有分类子目录（``文书资料/检查报告/
    检验报告/医学影像``）但只有唯一子目录，会自动向下钻最多 3 层直到
    找到含分类子目录的层级 —— 兼容前端 ``webkitdirectory`` 上传时
    保留了顶级文件夹名的场景（例如用户拖入 ``FA001/`` 得到
    ``upload_XXX/FA001/110000_..._0001/{4 类}``）。
    """

    # 先下钻定位真正的病例根
    case_dir = _descend_to_case_root(case_dir)

    sources: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []
    sid = 0

    def _new_id() -> str:
        nonlocal sid
        sid += 1
        return f"cda_{sid}"

    # 1) 文书 / 检查 / 检验：逐文件解析
    #   支持后缀：
    #     .xml       → CDA 抽取
    #     .pdf       → pypdf 抽文本
    #     .txt/.md   → 编码嗅探读全文
    #     .json/.xml1 → json_parser（demodata 里的 .xml1 内容实际是 JSON，
    #                   数据发布方为防误开加的伪装后缀）
    for cat in ("文书资料", "检查报告", "检验报告"):
        d = case_dir / cat
        if not d.is_dir():
            continue
        stype = CASE_CATEGORY_TYPE[cat]
        for fp in sorted(d.iterdir()):
            if fp.name.startswith("."):
                continue
            suf = fp.suffix.lower()
            if suf not in (".xml", ".pdf", ".txt", ".md", ".markdown", ".json", ".xml1"):
                continue
            fid = _new_id()
            label = _case_label_from_filename(fp.name)
            try:
                raw = fp.read_bytes()
                if suf == ".pdf":
                    text = extract_pdf_text(raw)
                    st = "parsed" if text and not text.startswith("（") else "failed"
                elif suf in (".txt", ".md", ".markdown"):
                    # 纯文本文书：编码嗅探（utf-8/utf-8-sig/gbk/gb18030）
                    text = ""
                    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
                        try:
                            text = raw.decode(enc)
                            break
                        except UnicodeDecodeError:
                            continue
                    if not text:
                        text = raw.decode("utf-8", errors="replace")
                    st = "parsed" if text.strip() else "failed"
                elif suf in (".json", ".xml1"):
                    # JSON / .xml1（伪装 JSON）：走 json_parser 通用 flatten
                    from backend.parsers.json_parser import parse_json_file
                    doc = parse_json_file(fp)
                    if doc and doc.parsed.get("sections"):
                        # 拼所有 entry 的 value 成可读文本
                        lines = []
                        for sec in doc.parsed["sections"]:
                            for e in sec.get("entries") or []:
                                nm = e.get("code_display") or ""
                                v = e.get("value") or ""
                                if nm and v:
                                    lines.append(f"{nm}：{v}")
                                elif v:
                                    lines.append(str(v))
                        text = "\n".join(lines) if lines else "（JSON 解析后无内容）"
                        st = "parsed"
                    else:
                        text = "（JSON 解析失败）"
                        st = "failed"
                else:
                    text = extract_cda_text(raw)
                    st = "parsed"
            except Exception as exc:  # noqa: BLE001
                text = f"（解析失败：{exc}）"
                st = "failed"
            sources.append({
                "id": fid,
                "type": stype,
                "filename": fp.name,
                "status": st,
                "included": st == "parsed",
                "rel": f"{cat}/{fp.name}",
                "view_kind": "text",
            })
            summaries.append({
                "source_id": fid,
                "source_type": stype,
                "label": f"{cat}：{label}",
                "summary": text or "（未提取到正文）",
                "key_findings": [],
                "uncertainties": [] if st == "parsed" else ["解析失败或 PDF 无文本层（需 OCR）"],
                "confidence": "high" if st == "parsed" else "low",
            })

    # 2) 医学影像：按子目录聚合
    #    支持格式（2026-07-16 比赛通知扩展）：
    #      - .dcm/.dicom      → DICOM 序列，走 vision_specialist VLM
    #      - .xml (aECG)      → 心电波形，走 ecg_parser 现场渲染 12 导联
    #      - .png/.jpg/.bmp   → 普通医学图（截图/扫描/术中照），走 VLM
    #      - .svs/.ndpi       → 病理全景切片，先识别到但不深入（需 openslide）
    _IMG_RASTER = {".png", ".jpg", ".jpeg", ".bmp"}
    _PATHOLOGY = {".svs", ".ndpi"}
    img_dir = case_dir / "医学影像"
    if img_dir.is_dir():
        for sub in sorted(img_dir.iterdir()):
            if sub.name.startswith(".") or not sub.is_dir():
                continue
            files = [x for x in sorted(sub.iterdir()) if not x.name.startswith(".")]
            if not files:
                continue
            dcm = [x for x in files if x.suffix.lower() in (".dcm", ".dicom")]
            xml = [x for x in files if x.suffix.lower() == ".xml"]
            raster = [x for x in files if x.suffix.lower() in _IMG_RASTER]
            pathol = [x for x in files if x.suffix.lower() in _PATHOLOGY]
            is_ecg_xml = ("心电" in sub.name or "ecg" in sub.name.lower()) and bool(xml) and not dcm
            fid = _new_id()
            if dcm:
                summary = (
                    f"{sub.name}：DICOM 影像 {len(dcm)} 张/序列，可在前端"
                    f"「查看」中浏览。"
                )
                unc = []
                view_kind = "image_series"
                file_list = [
                    {"rel": f"医学影像/{sub.name}/{x.name}", "name": x.name}
                    for x in dcm
                ]
            elif is_ecg_xml:
                # aECG XML 波形：build_source_view 时会现场渲染 12-lead PNG
                summary = (
                    f"{sub.name}：aECG 心电波形 XML {len(xml)} 份，"
                    f"点击「查看波形」将现场渲染为 12 导联 PNG。"
                )
                unc = []
                view_kind = "image_series"
                file_list = [
                    {"rel": f"医学影像/{sub.name}/{x.name}", "name": x.name, "is_ecg_xml": True}
                    for x in xml
                ]
            elif raster:
                # 普通位图（PNG/JPG/BMP）：视为可查看的图像序列，VLM 直接判读
                summary = (
                    f"{sub.name}：普通医学图片 {len(raster)} 张（"
                    f"{'/'.join(sorted({x.suffix.lower().lstrip('.') for x in raster}))}），"
                    f"可在前端「查看」中浏览。"
                )
                unc = []
                view_kind = "image_series"
                file_list = [
                    {"rel": f"医学影像/{sub.name}/{x.name}", "name": x.name}
                    for x in raster
                ]
            elif pathol:
                # 病理全景切片（WSI）：走 wsi_parser 门面渲染 thumbnail + 各 level 缩略图
                # 输出落到 data/derived/wsi/<case_id>/wsi_src_<sha>/<slide_stem>_<fmt>/
                # 缓存命中直接读回，不重复渲染。渲染失败时降级为 raw 提示。
                pathol_files: List[Dict[str, Any]] = []
                pathol_summary_parts: List[str] = []
                try:
                    from backend.parsers.wsi_parser import convert_wsi_bundle
                    wsi_series = convert_wsi_bundle(sub, patient_id=case_dir.name)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "diagnosis.wsi_parse failed",
                        extra={"sub": str(sub), "exc": str(exc)[:200]},
                    )
                    wsi_series = []
                for series in wsi_series:
                    for asset in series.image_assets:
                        url = _png_to_static_url(Path(asset.path))
                        if not url:
                            continue
                        pathol_files.append({
                            "rel": f"医学影像/{sub.name}/{Path(asset.path).name}",
                            "name": Path(asset.path).name,
                            "url": url,
                            "modality": "WSI",
                            "series_desc": asset.caption,
                        })
                    pathol_summary_parts.append(
                        f"{series.meta.get('wsi_format', 'WSI')} {series.series_id[:8]}: "
                        f"{len(series.image_assets)} 张预览"
                    )
                if pathol_files:
                    summary = (
                        f"{sub.name}：病理全景切片 {len(pathol)} 份，已渲染 "
                        f"{len(pathol_files)} 张预览（thumbnail + 各 pyramid level 缩略图）。"
                    )
                    unc = []
                    view_kind = "image_series"
                    file_list = pathol_files
                else:
                    summary = (
                        f"{sub.name}：病理全景切片 {len(pathol)} 份（"
                        f"{'/'.join(sorted({x.suffix.lower().lstrip('.') for x in pathol}))}），"
                        f"渲染失败或环境未安装 openslide。"
                    )
                    unc = ["病理 WSI 渲染失败或依赖缺失"]
                    view_kind = "raw"
                    file_list = [
                        {"rel": f"医学影像/{sub.name}/{x.name}", "name": x.name}
                        for x in pathol
                    ]
            else:
                summary = (
                    f"{sub.name}：原始数据 {len(xml or files)} 份"
                    f"（波形/原始文件，首版未解析像素）。"
                )
                unc = ["原始波形/数据未解析（首版）"]
                view_kind = "raw"
                file_list = [
                    {"rel": f"医学影像/{sub.name}/{x.name}", "name": x.name}
                    for x in (xml or files)
                ]
            sources.append({
                "id": fid,
                "type": "medical_image",
                "filename": f"{sub.name}（{len(files)} 个文件）",
                "status": "parsed",
                "included": True,
                "degraded": summary if not (dcm or raster or (pathol and view_kind == "image_series")) else None,
                "rel": f"医学影像/{sub.name}",
                "view_kind": view_kind,
                "files": file_list,
            })
            summaries.append({
                "source_id": fid,
                "source_type": "medical_image",
                "label": f"医学影像：{sub.name}",
                "summary": summary,
                "key_findings": [],
                "uncertainties": unc,
                "confidence": "low",
            })

    # 3) 兜底：case_dir 里没有 4 类子目录（demodata/0001 这种平铺 JSON 场景）
    #    直接扫本层所有 .json/.xml1/.txt/.md/.pdf 当"文书资料"处理
    if not sources:
        _DOC_SUF = (".json", ".xml1", ".txt", ".md", ".markdown", ".pdf", ".xml")
        stype = CASE_CATEGORY_TYPE["文书资料"]
        for fp in sorted(case_dir.iterdir()):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            suf = fp.suffix.lower()
            if suf not in _DOC_SUF:
                continue
            fid = _new_id()
            label = _case_label_from_filename(fp.name)
            try:
                if suf in (".json", ".xml1"):
                    from backend.parsers.json_parser import parse_json_file
                    doc = parse_json_file(fp)
                    lines = []
                    for sec in (doc.parsed.get("sections") if doc else []) or []:
                        for e in sec.get("entries") or []:
                            nm = e.get("code_display") or ""
                            v = e.get("value") or ""
                            if nm and v:
                                lines.append(f"{nm}：{v}")
                            elif v:
                                lines.append(str(v))
                    text = "\n".join(lines) if lines else "（JSON 解析后无内容）"
                    st = "parsed" if lines else "failed"
                elif suf == ".pdf":
                    text = extract_pdf_text(fp.read_bytes())
                    st = "parsed" if text and not text.startswith("（") else "failed"
                elif suf in (".txt", ".md", ".markdown"):
                    raw = fp.read_bytes()
                    text = ""
                    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
                        try:
                            text = raw.decode(enc); break
                        except UnicodeDecodeError:
                            continue
                    if not text:
                        text = raw.decode("utf-8", errors="replace")
                    st = "parsed" if text.strip() else "failed"
                else:  # .xml
                    text = extract_cda_text(fp.read_bytes())
                    st = "parsed"
            except Exception as exc:  # noqa: BLE001
                text = f"（解析失败：{exc}）"
                st = "failed"
            sources.append({
                "id": fid, "type": stype, "filename": fp.name,
                "status": st, "included": st == "parsed",
                "rel": fp.name, "view_kind": "text",
            })
            summaries.append({
                "source_id": fid, "source_type": stype,
                "label": f"文书资料：{label}",
                "summary": text or "（未提取到正文）",
                "key_findings": [],
                "uncertainties": [] if st == "parsed" else ["解析失败"],
                "confidence": "high" if st == "parsed" else "low",
            })

    return {"sources": sources, "summaries": summaries}


def _case_dir_max_mtime(case_dir: Path) -> float:
    """扫 case_dir 内所有文件的最大 mtime；用于缓存失效判定。"""

    m = 0.0
    try:
        for root, _dirs, files in os.walk(case_dir):
            for f in files:
                if f.startswith("."):
                    continue
                try:
                    m = max(m, os.path.getmtime(os.path.join(root, f)))
                except OSError:
                    continue
    except OSError:
        return 0.0
    return m


async def parse_case_dir_cached(
    case_id: str, *, force: bool = False,
) -> Dict[str, List[Dict[str, Any]]]:
    """带 SQLite 缓存的 :func:`parse_case_dir`。

    - 命中条件：``cases.parsed_json`` 非空 且 ``cases.parsed_mtime >=``
      当前 case_dir 所有文件的最大 mtime → 直接反序列化 parsed_json 返回
    - 未命中或 ``force=True``：重跑 parse_case_dir + 写回缓存

    Parameters
    ----------
    case_id:
        必须已经在 cases 表登记；未登记调用方需先 upsert_case（见
        :func:`_ensure_case_registered`）。
    force:
        绕过缓存，强制重跑（用于"手动重新解析"接口）。
    """

    case_dir = _get_case_root(case_id)
    current_mtime = _case_dir_max_mtime(case_dir)

    if not force:
        rec = await get_case(case_id)
        if rec and rec.parsed_json and rec.parsed_mtime >= current_mtime > 0:
            try:
                cached = json.loads(rec.parsed_json)
                if isinstance(cached, dict) and "sources" in cached:
                    logger.info(
                        "diagnosis.parse_cache hit",
                        extra={
                            "case_id": case_id,
                            "cached_mtime": rec.parsed_mtime,
                            "current_mtime": current_mtime,
                            "n_sources": len(cached.get("sources") or []),
                        },
                    )
                    return cached
            except (ValueError, TypeError):
                logger.warning(
                    "diagnosis.parse_cache corrupt, ignore",
                    extra={"case_id": case_id},
                )

    # 未命中 / force：重跑（parse_case_dir 会遍历目录 + pydicom 读元数据，
    # 首次可能 200-500ms/例；卸载到线程池避免 block 40 例批量场景的 event loop）
    parsed = await asyncio.to_thread(parse_case_dir, case_dir)
    try:
        await update_case_parsed_cache(
            case_id,
            parsed_json=json.dumps(parsed, ensure_ascii=False),
            parsed_mtime=current_mtime,
        )
    except Exception:  # noqa: BLE001
        logger.exception("diagnosis.parse_cache write failed",
                          extra={"case_id": case_id})
    logger.info(
        "diagnosis.parse_cache miss -> rebuilt",
        extra={
            "case_id": case_id,
            "n_sources": len(parsed.get("sources") or []),
            "n_summaries": len(parsed.get("summaries") or []),
            "mtime": current_mtime,
        },
    )
    return parsed


# ---------------------------------------------------------------------------
# DICOM 帧渲染 / view
# ---------------------------------------------------------------------------
def dicom_meta(path: Path) -> Dict[str, Any]:
    """轻量 DICOM 元数据（不加载像素）。"""

    import pydicom

    ds = pydicom.dcmread(str(path), stop_before_pixels=True, force=True)

    def g(k: str, d: Any = None) -> Any:
        v = getattr(ds, k, d)
        return str(v) if v is not None else d

    return {
        "modality": g("Modality"),
        "frames": int(getattr(ds, "NumberOfFrames", 1) or 1),
        "rows": int(getattr(ds, "Rows", 0) or 0),
        "cols": int(getattr(ds, "Columns", 0) or 0),
        "body_part": g("BodyPartExamined"),
        "series_desc": g("SeriesDescription"),
        "study_desc": g("StudyDescription"),
    }


def dicom_to_png_bytes(path: Path, *, frame: int = 0, max_side: int = 1024) -> bytes:
    """把 DICOM 某帧渲染成 PNG bytes。"""

    import numpy as np
    import pydicom
    from PIL import Image

    try:
        from pydicom.pixels import convert_color_space  # pydicom >=3
    except ImportError:
        from pydicom.pixel_data_handlers.util import convert_color_space  # type: ignore

    ds = pydicom.dcmread(str(path), force=True)
    arr = ds.pixel_array
    nf = int(getattr(ds, "NumberOfFrames", 1) or 1)
    spp = int(getattr(ds, "SamplesPerPixel", 1) or 1)
    photo = getattr(ds, "PhotometricInterpretation", "") or ""
    ts = getattr(getattr(ds, "file_meta", None), "TransferSyntaxUID", None)
    compressed = bool(getattr(ts, "is_compressed", False))
    if nf > 1:
        arr = arr[max(0, min(frame, nf - 1))]
    if spp == 3 and "YBR" in photo and not compressed:
        try:
            arr = convert_color_space(arr, photo, "RGB")
        except Exception:  # noqa: BLE001
            pass
    if arr.dtype != np.uint8:
        a = arr.astype("float32")
        mn, mx = float(a.min()), float(a.max())
        a = (a - mn) / (mx - mn + 1e-6) * 255.0
        arr = a.astype("uint8")
    if photo == "MONOCHROME1":
        arr = 255 - arr
    img = Image.fromarray(arr)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _is_aecg_xml_dir(target: Path) -> bool:
    """判目录是否是 aECG XML 波形目录（含中文 '心电' 或英文 ecg，且只有 XML 无 DCM）。"""

    if not target.is_dir():
        return False
    name = target.name.lower()
    if not ("心电" in target.name or "ecg" in name):
        return False
    xml_count = 0
    dcm_count = 0
    for x in target.iterdir():
        if x.suffix.lower() == ".xml":
            xml_count += 1
        elif x.suffix.lower() in (".dcm", ".dicom"):
            dcm_count += 1
    return xml_count > 0 and dcm_count == 0


def _render_aecg_png(xml_path: Path, patient_id: str) -> Optional[Path]:
    """把 aECG XML 渲染为 PNG，返回输出路径（缓存命中直接返回不重跑）。"""

    from backend.parsers.ecg_parser import render_ecg_from_xml_as_image
    try:
        rec = render_ecg_from_xml_as_image(
            xml_path,
            patient_id=patient_id,
            output_dir=None,   # 用 EcgProcessingSettings.output_dir 默认（data/derived/ecg）
            force=False,       # 已有 PNG 就复用
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "diagnosis.aecg render failed",
            extra={"path": str(xml_path), "exc": str(exc)[:200]},
        )
        return None
    out = rec.summary.get("image_output_path") if rec and rec.summary else None
    return Path(out) if out else None


def _png_to_static_url(png_path: Path) -> Optional[str]:
    """把 data/derived/ecg/xxx.png 映射到 /static/derived/ecg/xxx.png（前端可访问）。"""

    if not png_path or not png_path.exists():
        return None
    try:
        derived_root = Path("data/derived").resolve()
        rel = png_path.resolve().relative_to(derived_root)
        return f"/static/derived/{rel.as_posix()}"
    except (ValueError, OSError):
        return None


def build_source_view(case_id: str, rel: str) -> Dict[str, Any]:
    """GET /api/diagnosis/source-view 的核心逻辑。"""

    target = _resolve_case_file(case_id, rel)
    _RASTER_EXT = {".png", ".jpg", ".jpeg", ".bmp"}
    if target.is_dir():
        # 分支 A：aECG XML 波形目录 → 现场渲染 12-lead PNG 返回 image_series
        if _is_aecg_xml_dir(target):
            files: List[Dict[str, Any]] = []
            for x in sorted(target.iterdir()):
                if x.suffix.lower() != ".xml" or x.name.startswith("."):
                    continue
                png = _render_aecg_png(x, patient_id=case_id)
                url = _png_to_static_url(png) if png else None
                item: Dict[str, Any] = {
                    "rel": f"{rel.rstrip('/')}/{x.name}",
                    "name": x.name,
                    "modality": "ECG",
                }
                if url:
                    item["url"] = url
                else:
                    item["error"] = "PNG 渲染失败"
                files.append(item)
            return {"kind": "image_series", "rel": rel, "files": files,
                    "note": "aECG XML → 12 导联 PNG（现场渲染）"}
        # 分支 B'：普通位图目录（PNG/JPG/BMP）→ 走 raster-image endpoint 直接返回
        raster_files = [
            x for x in sorted(target.iterdir())
            if not x.name.startswith(".") and x.suffix.lower() in _RASTER_EXT
        ]
        dcm_files = [
            x for x in sorted(target.iterdir())
            if not x.name.startswith(".") and x.suffix.lower() in (".dcm", ".dicom")
        ]
        if raster_files and not dcm_files:
            files = []
            for x in raster_files:
                frel = f"{rel.rstrip('/')}/{x.name}"
                item = {
                    "rel": frel,
                    "name": x.name,
                    "url": f"/api/diagnosis/raster-image?case_id={case_id}&rel={frel}",
                }
                files.append(item)
            return {"kind": "image_series", "rel": rel, "files": files,
                    "note": f"普通位图 {len(files)} 张（PNG/JPG/BMP）"}
        # 分支 B：普通 DICOM 目录
        files = []
        for x in dcm_files:
            frel = f"{rel.rstrip('/')}/{x.name}"
            item = {"rel": frel, "name": x.name}
            try:
                item.update(dicom_meta(x))
            except Exception as exc:  # noqa: BLE001
                item["error"] = str(exc)[:80]
            files.append(item)
        return {"kind": "image_series", "rel": rel, "files": files}

    low = target.name.lower()
    if low.endswith(".xml"):
        # 单个 aECG XML 文件：现场渲染 PNG 后返回 image_series（1 张图）
        if "心电原始波形" in rel or ("心电" in rel and "波形" in rel):
            png = _render_aecg_png(target, patient_id=case_id)
            url = _png_to_static_url(png) if png else None
            if url:
                return {
                    "kind": "image_series", "rel": rel,
                    "files": [{"rel": rel, "name": target.name, "modality": "ECG", "url": url}],
                    "note": "aECG XML → 12 导联 PNG（现场渲染）",
                }
            return {"kind": "raw", "rel": rel,
                    "note": "aECG XML 渲染失败", "size": target.stat().st_size}
        data = target.read_bytes()
        # 其他大 XML 不做全文抽取
        if len(data) > 400_000:
            return {
                "kind": "raw", "rel": rel,
                "note": "大体量 XML，未解析", "size": len(data),
            }
        # T3.5 (2026-07-17)：改走 hl7_xml_parser.render_document_text（含 CLUSTER
        # 展平），避免 extract_cda_text 只抽 code.displayName 导致化验项全变
        # "检验定量结果:value" 且无指标名/单位配对的问题。
        try:
            from backend.parsers.hl7_xml_parser import parse_bytes, render_document_text
            doc = parse_bytes(data, source_hint=str(target))
            full_text = render_document_text(doc, max_chars=80000)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "diagnosis.render_document_text failed, fallback to extract_cda_text",
                extra={"target": str(target), "exc": str(exc)[:200]},
            )
            full_text = extract_cda_text(data, max_items=500, max_chars=80000)
        return {
            "kind": "text",
            "rel": rel,
            "full_text": full_text,
        }
    if low.endswith((".dcm", ".dicom")):
        meta: Dict[str, Any] = {}
        try:
            meta = dicom_meta(target)
        except Exception as exc:  # noqa: BLE001
            meta = {"error": str(exc)[:80]}
        return {"kind": "image", "rel": rel, **meta}
    if target.suffix.lower() in _RASTER_EXT:
        # 单个普通位图（PNG/JPG/BMP）：直接返回 URL
        return {
            "kind": "image", "rel": rel,
            "url": f"/api/diagnosis/raster-image?case_id={case_id}&rel={rel}",
        }
    if target.suffix.lower() == ".pdf":
        # PDF：抽文本后作为 text kind 返回（前端已支持 kind=text 的 full_text 展示）
        try:
            text = extract_pdf_text(target.read_bytes(), max_pages=100, max_chars=80000)
        except Exception as exc:  # noqa: BLE001
            text = f"（PDF 解析失败：{exc}）"
        return {"kind": "text", "rel": rel, "full_text": text}
    if target.suffix.lower() in (".txt", ".md", ".markdown"):
        # 纯文本文书：编码嗅探读全文；长文本按 max_chars 截断
        try:
            raw = target.read_bytes()
            text = ""
            for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if not text:
                text = raw.decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001
            text = f"（读取失败：{exc}）"
        if len(text) > 20000:
            text = text[:20000] + "\n\n… [已截断，超 20K 字符]"
        return {"kind": "text", "rel": rel, "full_text": text}
    if target.suffix.lower() in (".svs", ".ndpi"):
        # 病理全景切片：走 wsi_parser 门面渲染 thumbnail + 各 level 缩略图
        # 返回 image_series 列表指向 /static/derived/wsi/... 供前端 SourceViewer 展示
        try:
            from backend.parsers.wsi_parser import convert_wsi_bundle
            wsi_series = convert_wsi_bundle(target.parent, patient_id=case_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "diagnosis.build_source_view wsi failed",
                extra={"target": str(target), "exc": str(exc)[:200]},
            )
            wsi_series = []
        # 过滤仅返回属于该单文件（source_dicom_path == str(target)）的资产
        files = []
        target_abs = str(target.resolve())
        for series in wsi_series:
            for asset in series.image_assets:
                if asset.source_dicom_path and Path(asset.source_dicom_path).resolve().__str__() != target_abs:
                    continue
                url = _png_to_static_url(Path(asset.path))
                if not url:
                    continue
                files.append({
                    "rel": rel,
                    "name": Path(asset.path).name,
                    "url": url,
                    "modality": "WSI",
                    "series_desc": asset.caption,
                })
        if files:
            return {"kind": "image_series", "rel": rel, "files": files,
                    "note": f"病理全景切片（{target.suffix.lower().lstrip('.').upper()}）→ {len(files)} 张预览"}
        try:
            size = target.stat().st_size
        except OSError:
            size = 0
        return {"kind": "raw", "rel": rel,
                "note": f"病理全景切片（{target.suffix.lower().lstrip('.').upper()}，{size // (1024*1024)} MB），渲染失败或依赖缺失",
                "size": size}
    return {"kind": "raw", "rel": rel}


# ---------------------------------------------------------------------------
# 上传：把 UploadFile[] 写入 uploads_dir/upload_<uuid>/
# ---------------------------------------------------------------------------
async def save_upload_case(
    files: List[UploadFile], rel_paths: List[str],
) -> Path:
    """把用户上传的文件按 rel_paths 落盘为 uploads_dir/upload_<uuid>/。

    智能剥前缀
    ~~~~~~~~~~
    ``<input webkitdirectory>`` 上传时 ``webkitRelativePath`` 会包含用户
    拖入的顶级文件夹名。例如拖入 ``FA001/`` 目录，rel_paths 会形如
    ``["FA001/文书资料/xxx.xml", "FA001/医学影像/X光影像/yyy.dcm", ...]``。
    我们先计算所有 rel 的最长公共父路径前缀，只要该前缀不是分类目录
    本身（``文书资料`` 等），就在落盘前剥掉，让磁盘直接是
    ``upload_XXX/{文书资料,检查报告,...}/``，避免 :func:`parse_case_dir`
    因层级不一致扫不到。

    Returns
    -------
    Path:
        新建的 case_dir（含 rel_paths 描述的子目录结构，已剥掉共同前缀）。
    """

    import aiofiles

    case_id = f"upload_{uuid.uuid4().hex[:12]}"
    case_dir = _uploads_root() / case_id
    case_dir.mkdir(parents=True, exist_ok=True)

    # 归一化 rel（Windows 反斜杠 → 斜杠），并做初步安全检查
    norm_rels: List[str] = []
    for i, uf in enumerate(files or []):
        rel = rel_paths[i] if i < len(rel_paths) else uf.filename or f"file_{i}"
        rel = rel.replace("\\", "/").lstrip("/")
        if ".." in rel.split("/"):
            raise HTTPException(status_code=400, detail=f"illegal rel: {rel}")
        norm_rels.append(rel)

    # 剥公共前缀（仅当前缀不是分类目录名时才剥）
    stripped_prefix = _compute_strippable_prefix(norm_rels)
    if stripped_prefix:
        prefix_len = len(stripped_prefix) + 1  # 含尾部 '/'
        norm_rels = [r[prefix_len:] if r.startswith(stripped_prefix + "/") else r
                     for r in norm_rels]
        logger.info(
            "diagnosis.upload stripped common prefix",
            extra={"prefix": stripped_prefix, "n_files": len(norm_rels)},
        )

    for uf, rel in zip(files, norm_rels):
        if not rel:
            continue
        target = (case_dir / rel).resolve()
        try:
            target.relative_to(case_dir.resolve())
        except ValueError:
            raise HTTPException(status_code=400, detail=f"path escapes: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(target, "wb") as out:
            # UploadFile 是同步 read；分块拷贝
            while True:
                chunk = await uf.read(1 << 20)  # 1 MB
                if not chunk:
                    break
                await out.write(chunk)

    # 落 SQLite
    await upsert_case(CaseRecord(
        case_id=case_id,
        title=f"上传病例 {case_id[-8:]}",
        source_type="upload",
        data_dir=str(case_dir),
        file_count=_count_files(case_dir),
    ))
    logger.info(
        "diagnosis.upload saved",
        extra={
            "case_id": case_id,
            "file_count": _count_files(case_dir),
            "stripped_prefix": stripped_prefix or None,
        },
    )
    return case_dir


def _compute_strippable_prefix(rel_paths: List[str]) -> str:
    """算出所有 rel 的最长公共父目录前缀（不含尾部 '/'）；
    若前缀恰好等于分类目录名（``文书资料`` 等）则返回空串（不剥）。

    形如::

        ['FA001/文书资料/a.xml', 'FA001/医学影像/x/y.dcm']  → 'FA001'
        ['文书资料/a.xml', '医学影像/x/y.dcm']              → ''  (不剥)
        ['A/B/文书资料/a.xml', 'A/B/医学影像/x/y.dcm']       → 'A/B'
        ['单文件.xml']                                       → ''  (无目录)
        []                                                   → ''
    """

    if not rel_paths:
        return ""
    # 按 '/' 切分
    parts_list = [r.split("/") for r in rel_paths if r]
    if not parts_list:
        return ""

    # 最短路径决定公共前缀最大深度
    common: List[str] = []
    min_len = min(len(p) for p in parts_list)
    # 最多留到"文件名前一层"，避免把纯文件路径当前缀
    for i in range(min_len - 1):
        piece = parts_list[0][i]
        if all(p[i] == piece for p in parts_list):
            common.append(piece)
        else:
            break

    if not common:
        return ""

    # 逐层剥，避免剥到分类目录：如果剥后剩下的第一层就是分类目录，
    # 停在当前剥点；否则可以再剥深一层。
    # 例如 ['A/B/文书资料/x'] → common=['A','B'] → 剥完剩 '文书资料/x' OK
    # 例如 ['文书资料/x'] → common=[] → 不剥
    # 例如 ['A/文书资料/x'] → common=['A'] → 剥完剩 '文书资料/x' OK
    # 例如 ['文书资料/子/x'] → common=['文书资料'] → 剥完剩 '子/x' 就丢了分类信息，不剥
    while common and common[-1] in CASE_CATEGORY_TYPE:
        common.pop()

    return "/".join(common)


# ---------------------------------------------------------------------------
# workflow 桥接：case_id → RawDataBundle → 跑 LangGraph → 返回 SOAPReport
# ---------------------------------------------------------------------------
async def generate_plan_for_case(
    case_id: str,
    *,
    chief_complaint: str = "",
    trace_id: Optional[str] = None,
    model: str = "",
) -> Dict[str, Any]:
    """核心桥接：case_id → workflow → 落库 → 返回 GeneratePlanResponse dict。

    - 忽略前端传的 summaries_json（前端摘要仅用于左侧展示）；后端从
      case_dir 直接跑完整 workflow 保证产出质量最优。
    - workflow 结束不管 status 是 done 还是 needs_human，只要有
      report_draft 就 200 返回，前端根据 human_review_needed 展示蓝牌。
    - ``model`` 对应 dialogue 注册表内部 id；空则使用 dialogue 默认模型。
    """

    from backend.utils.llm_client import use_llm_model

    async with use_llm_model(model or None):
        return await _generate_plan_for_case_impl(
            case_id,
            chief_complaint=chief_complaint,
            trace_id=trace_id,
            model=model or "",
        )


async def _generate_plan_for_case_impl(
    case_id: str,
    *,
    chief_complaint: str = "",
    trace_id: Optional[str] = None,
    model: str = "",
) -> Dict[str, Any]:
    from backend.core.state import SOAPReport
    from scripts.run_from_data import _build_bundle_from_dirs

    # 用下钻后的 root 保证 _build_bundle_from_dirs 直接看到 4 类子目录
    case_dir = _get_case_root(case_id)
    t0 = time.perf_counter()

    token = bind_context(case_id=case_id, trace_id=trace_id or f"api_{uuid.uuid4().hex[:8]}")
    try:
        logger.info(
            "diagnosis.generate_plan begin",
            extra={
                "case_id": case_id,
                "case_dir": str(case_dir),
                "model": model or "(default)",
            },
        )
        from backend.core.progress_tracker import start_case as _pt_start
        _pt_start(case_id)

        # 0) 保证 cases 表有这条记录（reports 的 FK 依赖）
        existing_case = await get_case(case_id)
        if existing_case is None:
            src_type = "upload" if case_id.startswith("upload_") else "server"
            await upsert_case(CaseRecord(
                case_id=case_id,
                title=f"{'上传' if src_type == 'upload' else '真实'}病例 {case_id}",
                source_type=src_type,
                chief_complaint=chief_complaint,
                data_dir=str(case_dir),
                file_count=_count_files(case_dir),
            ))
        elif chief_complaint and chief_complaint != existing_case.chief_complaint:
            # 更新 chief_complaint
            existing_case.chief_complaint = chief_complaint
            await upsert_case(existing_case)

        # 1) 组 bundle（复用现有 scanner）
        # 卸载到线程池：WSI 首次转换（openslide read + PIL save）可能几十秒，
        # 直接 await 会 block event loop 让 SSE 事件全部排队；DICOM/XML/ECG
        # metadata 解析本身很快，但 wsi_parser.convert_wsi_bundle 是重活。
        bundle: RawDataBundle = await asyncio.to_thread(
            _build_bundle_from_dirs,
            patient_id=case_id, root=case_dir,
        )
        # chief_complaint 塞入 intake_meta（不影响 workflow，仅存档用）
        if chief_complaint:
            intake = dict(bundle.intake_meta)
            intake["chief_complaint"] = chief_complaint
            bundle = bundle.model_copy(update={"intake_meta": intake})

        n_total = (
            len(bundle.xml_documents)
            + len(bundle.dicom_series)
            + len(bundle.ecg_records)
        )
        if n_total == 0:
            raise HTTPException(
                status_code=400,
                detail=f"case {case_id} has no XML/DICOM/ECG data to process",
            )

        # 2) 跑 workflow
        graph = build_workflow(checkpointer=None)
        final_state = await run_workflow(
            patient_id=case_id,
            raw_data=bundle,
            trace_id=trace_id or f"api_{uuid.uuid4().hex[:8]}",
            compiled_graph=graph,
        )

        draft: Optional[SOAPReport] = final_state.get("report_draft")
        duration_ms = int((time.perf_counter() - t0) * 1000)

        status_str = str(final_state.get("status") or "unknown")
        human_review_needed = bool(final_state.get("human_review_needed", False))
        human_review_reason = final_state.get("human_review_reason") or ""

        # 3) 组装返回 payload
        if draft is None:
            # 极端情况：workflow 没产出 draft（早期节点失败）
            resp = {
                "case_id": case_id,
                "status": status_str or "failed",
                "plan_markdown": "",
                "sections_md": {t: "暂不足以判断" for t in DIAGNOSIS_SECTION_TITLES},
                "rag_evidence": [],
                "citations": [],
                "citation_notes": {},
                "warnings": [
                    f"workflow ended without a draft. status={status_str}, "
                    f"reason={human_review_reason or 'unknown'}"
                ],
                "imaging_references": [],
                "ecg_references": [],
                "fallback_level": "markdown",
                "scribe_iterations": int(final_state.get("scribe_iterations", 0)),
                "critique_iterations": int(final_state.get("critique_iterations", 0)),
                "human_review_needed": True,
                "human_review_reason": human_review_reason or "no draft produced",
                "duration_ms": duration_ms,
                "generated_at": _utcnow_iso(),
            }
            await _persist_report(
                case_id=case_id, resp=resp, error_message=resp["human_review_reason"],
            )
            try:
                from backend.core.progress_tracker import mark_done as _pt_done
                _pt_done(case_id, human_review_needed=True)
            except Exception:  # noqa: BLE001
                pass
            return resp

        # 3a) 从 final_state 组编号 evidence 与 imaging/ecg references
        rag_evidence = _build_rag_evidence(
            final_state=final_state, draft_citations=list(draft.citations),
            citation_notes=dict(getattr(draft, "citation_notes", {}) or {}),
        )
        imaging_refs = _build_imaging_refs(final_state)
        ecg_refs = _build_ecg_refs(final_state)

        # 专家特征快照（供前端「中间结果 · 专家特征」tab 展示）
        features_snapshot: List[Dict[str, Any]] = []
        for f in (final_state.get("features") or []):
            try:
                features_snapshot.append({
                    "specialty": getattr(f, "specialty", None),
                    "source": getattr(f, "source", None),
                    "name": getattr(f, "name", None),
                    "value": getattr(f, "value", None),
                    "unit": getattr(f, "unit", None),
                    "reference_range": getattr(f, "reference_range", None),
                    "abnormality": getattr(f, "abnormality", None),
                    "severity": getattr(f, "severity", None),
                    "evidence_anchor": getattr(f, "evidence_anchor", None),
                })
            except Exception:  # noqa: BLE001
                continue

        # Critique 反馈快照（供「中间结果 · 质控迭代」tab）
        critique_snapshot: List[Dict[str, Any]] = []
        for fb in (final_state.get("critique_feedback") or []):
            try:
                critique_snapshot.append({
                    "iteration": getattr(fb, "critique_iteration", None),
                    "passed": bool(getattr(fb, "passed", False)),
                    "severity": getattr(fb, "severity", None),
                    "reroute_to": getattr(fb, "reroute_to", None),
                    "issues": list(getattr(fb, "issues", []) or []),
                    "invalid_citations": list(getattr(fb, "invalid_citations", []) or []),
                    "triggers_human_review": bool(getattr(fb, "triggers_human_review", False)),
                })
            except Exception:  # noqa: BLE001
                continue

        resp = {
            "case_id": case_id,
            "status": status_str,
            "plan_markdown": draft.report_md or _fallback_md_from_legacy(draft),
            "sections_md": dict(draft.sections_md) if draft.sections_md
                           else {t: "暂不足以判断" for t in DIAGNOSIS_SECTION_TITLES},
            "rag_evidence": rag_evidence,
            "citations": list(draft.citations),
            "warnings": list(draft.warnings),
            "imaging_references": imaging_refs,
            "ecg_references": ecg_refs,
            "features": features_snapshot,
            "per_source_narrative": dict(final_state.get("per_source_narrative") or {}),
            "critique_feedback": critique_snapshot,
            # 新版核心输出：诊断列表（组长 2026-07-15 会议规则）
            "diagnoses": list(getattr(draft, "diagnoses", []) or []),
            "uncertainties": list(getattr(draft, "uncertainties", []) or []),
            "citation_notes": dict(getattr(draft, "citation_notes", {}) or {}),
            "fallback_level": draft.fallback_level,
            "scribe_iterations": int(final_state.get("scribe_iterations", 0)),
            "critique_iterations": int(final_state.get("critique_iterations", 0)),
            "human_review_needed": human_review_needed,
            "human_review_reason": human_review_reason,
            "duration_ms": duration_ms,
            "generated_at": _utcnow_iso(),
        }

        await _persist_report(case_id=case_id, resp=resp)
        try:
            from backend.core.progress_tracker import mark_done as _pt_done
            _pt_done(case_id, human_review_needed=human_review_needed)
        except Exception:  # noqa: BLE001
            pass
        logger.info(
            "diagnosis.generate_plan done",
            extra={
                "case_id": case_id,
                "status": status_str,
                "duration_ms": duration_ms,
                "n_citations": len(resp["citations"]),
                "n_warnings": len(resp["warnings"]),
                "human_review_needed": human_review_needed,
            },
        )
        return resp
    except Exception as _exc:  # noqa: BLE001
        try:
            from backend.core.progress_tracker import mark_failed as _pt_fail
            _pt_fail(case_id, f"{type(_exc).__name__}: {str(_exc)[:120]}")
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        reset_context(token)


async def _persist_report(
    *, case_id: str, resp: Dict[str, Any], error_message: str = "",
) -> None:
    """把 generate_plan_for_case 的 resp 写入 SQLite reports 表。"""

    fallback_level_max = resp.get("fallback_level", "json")
    try:
        rec = ReportRecord(
            case_id=case_id,
            status=str(resp.get("status") or "unknown"),
            report_md=str(resp.get("plan_markdown") or ""),
            sections_md_json=json.dumps(resp.get("sections_md") or {}, ensure_ascii=False),
            citations_json=json.dumps(resp.get("citations") or [], ensure_ascii=False),
            warnings_json=json.dumps(resp.get("warnings") or [], ensure_ascii=False),
            rag_evidence_json=json.dumps(resp.get("rag_evidence") or [], ensure_ascii=False),
            imaging_refs_json=json.dumps(resp.get("imaging_references") or [], ensure_ascii=False),
            ecg_refs_json=json.dumps(resp.get("ecg_references") or [], ensure_ascii=False),
            features_json=json.dumps(resp.get("features") or [], ensure_ascii=False),
            diagnoses_json=json.dumps(resp.get("diagnoses") or [], ensure_ascii=False),
            uncertainties_json=json.dumps(resp.get("uncertainties") or [], ensure_ascii=False),
            per_source_narrative_json=json.dumps(resp.get("per_source_narrative") or {}, ensure_ascii=False),
            citation_notes_json=json.dumps(resp.get("citation_notes") or {}, ensure_ascii=False),
            fallback_level=str(resp.get("fallback_level") or "json"),
            fallback_level_max=str(fallback_level_max),
            scribe_iterations=int(resp.get("scribe_iterations") or 0),
            critique_iterations=int(resp.get("critique_iterations") or 0),
            human_review_needed=bool(resp.get("human_review_needed", False)),
            human_review_reason=str(resp.get("human_review_reason") or ""),
            error_message=error_message,
            duration_ms=int(resp.get("duration_ms") or 0),
            generated_at=str(resp.get("generated_at") or _utcnow_iso()),
        )
        await upsert_report(rec)
    except Exception:  # noqa: BLE001
        logger.exception("diagnosis.persist_report failed", extra={"case_id": case_id})


def _build_rag_evidence(
    *, final_state: Dict[str, Any], draft_citations: List[str],
    citation_notes: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """把 State.evidence + DICOM/ECG ai_findings 按顺序编号，转 rag_evidence[]。"""

    out: List[Dict[str, Any]] = []
    idx = 0
    used_set = set(draft_citations)
    notes = citation_notes or {}

    evidence_list = final_state.get("evidence") or []
    for e in evidence_list:
        idx += 1
        # e 可能是 EvidenceItem 或 dict
        eid = getattr(e, "evidence_id", None) or (
            e.get("evidence_id") if isinstance(e, dict) else None
        )
        title = getattr(e, "source_title", None) or (
            e.get("source_title") if isinstance(e, dict) else "unknown"
        )
        snippet = getattr(e, "snippet", None) or (
            e.get("snippet") if isinstance(e, dict) else ""
        )
        grade = getattr(e, "grade", None) or (
            e.get("grade") if isinstance(e, dict) else None
        )
        score = getattr(e, "score", None) or (
            e.get("score") if isinstance(e, dict) else None
        )
        blocked = bool(getattr(e, "retrieval_blocked", False) or (
            e.get("retrieval_blocked") if isinstance(e, dict) else False
        ))
        out.append({
            "index": idx,
            "title": str(title),
            "snippet": str(snippet)[:500],
            "score": float(score) if score is not None else None,
            "used_in_plan": eid in used_set if eid else False,
            "evidence_id": eid,
            "grade": grade,
            "retrieval_blocked": blocked,
            "citation_note": notes.get(eid) if eid else None,
        })

    # DICOM / ECG findings 也编号（前端可选择展示）
    raw = final_state.get("raw_data")
    if raw is not None:
        for ser in getattr(raw, "dicom_series", []) or []:
            for f in getattr(ser, "ai_findings", []) or []:
                if not f.finding_id:
                    continue
                idx += 1
                out.append({
                    "index": idx,
                    "title": f"DICOM · {ser.modality} · {ser.body_part or '-'}",
                    "snippet": (f.narrative or "")[:500],
                    "score": None,
                    "used_in_plan": f.finding_id in used_set,
                    "evidence_id": f.finding_id,
                    "grade": None,
                    "retrieval_blocked": bool(f.retrieval_blocked),
                })
        for rec in getattr(raw, "ecg_records", []) or []:
            for f in getattr(rec, "ai_findings", []) or []:
                if not f.finding_id:
                    continue
                idx += 1
                out.append({
                    "index": idx,
                    "title": f"ECG · {rec.record_id[:30]}",
                    "snippet": (f.narrative or "")[:500],
                    "score": None,
                    "used_in_plan": f.finding_id in used_set,
                    "evidence_id": f.finding_id,
                    "grade": None,
                    "retrieval_blocked": bool(f.retrieval_blocked),
                })
    return out


def _build_imaging_refs(final_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """imaging_references 结构（对齐 API schemas.ImagingReferencePayload）。"""

    refs: List[Dict[str, Any]] = []
    raw = final_state.get("raw_data")
    if raw is None:
        return refs
    for ser in getattr(raw, "dicom_series", []) or []:
        image_paths = [a.path for a in (ser.image_assets or []) if a.path]
        if not ser.ai_findings:
            if image_paths:
                refs.append({
                    "series_id": ser.series_id,
                    "modality": ser.modality,
                    "body_part": ser.body_part,
                    "series_description": ser.series_description,
                    "finding_id": None,
                    "narrative": None,
                    "quantitative": [],
                    "detected_findings": [],
                    "consistency_with_xml_report": None,
                    "retrieval_blocked": False,
                    "image_paths": image_paths[:20],
                })
            continue
        for f in ser.ai_findings:
            refs.append({
                "series_id": ser.series_id,
                "modality": ser.modality,
                "body_part": ser.body_part,
                "series_description": ser.series_description,
                "finding_id": f.finding_id,
                "narrative": f.narrative,
                "quantitative": list(f.quantitative),
                "detected_findings": list(f.detected_findings),
                "consistency_with_xml_report": f.consistency_with_xml_report,
                "retrieval_blocked": f.retrieval_blocked,
                "image_paths": image_paths[:20],
            })
    return refs


def _build_ecg_refs(final_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    refs: List[Dict[str, Any]] = []
    raw = final_state.get("raw_data")
    if raw is None:
        return refs
    for rec in getattr(raw, "ecg_records", []) or []:
        image_paths = [a.path for a in (rec.image_assets or []) if a.path]
        sig = getattr(rec, "signal_artifact", None)
        sampling_hz = float(sig.sampling_frequency_hz) if sig else (
            float(rec.sampling_rate_hz) if rec.sampling_rate_hz else None
        )
        duration_s = float(sig.duration_seconds) if sig else (
            float(rec.duration_seconds) if rec.duration_seconds else None
        )
        lead_count = int(sig.num_leads) if sig else rec.lead_count
        if not rec.ai_findings:
            if image_paths or sig is not None:
                refs.append({
                    "record_id": rec.record_id,
                    "finding_id": None,
                    "narrative": None,
                    "quantitative": [],
                    "detected_findings": [],
                    "consistency_with_xml_report": None,
                    "retrieval_blocked": False,
                    "image_paths": image_paths[:8],
                    "lead_count": lead_count,
                    "sampling_frequency_hz": sampling_hz,
                    "duration_seconds": duration_s,
                })
            continue
        for f in rec.ai_findings:
            refs.append({
                "record_id": rec.record_id,
                "finding_id": f.finding_id,
                "narrative": f.narrative,
                "quantitative": list(f.quantitative),
                "detected_findings": list(f.detected_findings),
                "consistency_with_xml_report": f.consistency_with_xml_report,
                "retrieval_blocked": f.retrieval_blocked,
                "image_paths": image_paths[:8],
                "lead_count": lead_count,
                "sampling_frequency_hz": sampling_hz,
                "duration_seconds": duration_s,
            })
    return refs


def _fallback_md_from_legacy(draft: Any) -> str:
    """极端情况：draft 只有旧 SOAP 4 段而无 report_md 时，拼回 9 段占位。"""

    parts = [
        "### 【病例综合摘要】",
        (draft.subjective or "暂不足以判断").strip(),
        "",
        "### 【主要问题列表】",
        (draft.objective or "暂不足以判断").strip(),
        "",
        "### 【风险分层与危急提示】",
        "暂不足以判断",
        "",
        "### 【建议诊断方向】",
        (draft.assessment or "暂不足以判断").strip(),
        "",
        "### 【建议检查与补充资料】",
        "暂不足以判断",
        "",
        "### 【初步治疗与处置建议】",
        (draft.plan or "暂不足以判断").strip(),
        "",
        "### 【转诊/分级救治建议】",
        "暂不足以判断",
        "",
        "### 【待确认项】",
        "暂不足以判断",
        "",
        "### 【不确定性声明】",
        "本报告由旧 SOAP 结构自动映射而成，可能缺失新 9 段结构中的部分内容。",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 批处理
# ---------------------------------------------------------------------------
async def run_batch(
    case_ids: List[str],
    *,
    concurrency: Optional[int] = None,
) -> Dict[str, Any]:
    """并发跑多个 case_id；返回汇总结果。SQLite 已在 generate_plan_for_case
    内落表，本函数不再重复写。

    **重要**：入口就把所有 case 在 progress_tracker 里标 running（覆盖上一次
    残留的 done），否则前端轮询会看到「排队中的 case」上一次跑完的旧 stage=done
    而误判本次已完成。
    """

    from backend.core.progress_tracker import start_case as _pt_start
    for cid in case_ids:
        if isinstance(cid, str):
            _pt_start(cid)   # 立即置 stage=running，即使还在 sem 排队

    settings = get_settings().app
    conc = concurrency if concurrency and concurrency > 0 else settings.max_concurrent_cases
    sem = asyncio.Semaphore(conc)
    t_all = time.perf_counter()

    async def _one(cid: str) -> Dict[str, Any]:
        async with sem:
            t0 = time.perf_counter()
            try:
                resp = await generate_plan_for_case(cid)
                return {
                    "case_id": cid,
                    "status": resp["status"],
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "error": None,
                }
            except HTTPException as exc:
                return {
                    "case_id": cid,
                    "status": "failed",
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "error": f"{exc.status_code}: {exc.detail}",
                }
            except Exception as exc:  # noqa: BLE001
                logger.exception("batch.case failed", extra={"case_id": cid})
                return {
                    "case_id": cid,
                    "status": "failed",
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                }

    items = await asyncio.gather(*(_one(cid) for cid in case_ids))
    return {
        "total": len(case_ids),
        "concurrency": conc,
        "total_duration_ms": int((time.perf_counter() - t_all) * 1000),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "CASE_CATEGORY_TYPE",
    "extract_cda_text",
    "scan_server_cases",
    "scan_uploaded_cases",
    "parse_case_dir",
    "build_source_view",
    "dicom_to_png_bytes",
    "save_upload_case",
    "generate_plan_for_case",
    "run_batch",
]
