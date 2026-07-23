"""
backend.parsers.text_parser
---------------------------

纯文本文书（.txt / .md）解析门面。参考
:mod:`backend.parsers.pdf_parser` 的文本路径设计：把每份 txt/md
包成 :class:`RawXmlDocument`，复用 CDA 通路
（specialist_agent._render_document 会读 title + sections + entries）。

用途
~~~~
比赛数据里可能夹带 .txt（分诊记录、护理日志、结构化摘要）或
.md（简版文书）；本门面把它们直接抹平成一段文本塞进 workflow，无需
额外结构。

速度
~~~~
纯文本读取 + 归一化 + 分块，通常 <5 ms/文件。相比 pdf_parser 的
render fallback 快 100 倍以上。

编码
~~~~
按 utf-8 / gbk / gb18030 顺序尝试；都失败时以 utf-8 errors="replace" 兜底
（保证不 raise，但可能出现 �）。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Union

from backend.core.state import RawXmlDocument
from backend.utils.logger import get_logger

logger = get_logger(__name__)


TEXT_SUFFIXES = {".txt", ".md", ".markdown"}

# 单文件硬护栏：超长文本按 blocks 分块，防止 prompt 爆炸
_MAX_BLOCK_CHARS = 4000
_MAX_BLOCKS = 20            # 最多 20 块 → 单文件最长 ~80KB 文本


# ---------------------------------------------------------------------------
# 单文件门面
# ---------------------------------------------------------------------------
def parse_text_file(path: Union[str, Path]) -> RawXmlDocument | None:
    """把一份 .txt/.md 读为 :class:`RawXmlDocument`，失败返回 None。"""

    p = Path(path)
    if not p.is_file() or p.suffix.lower() not in TEXT_SUFFIXES:
        return None

    raw = _read_text_with_fallback(p)
    if not raw or not raw.strip():
        return None

    normalized = _normalize_text(raw)
    entries = _split_into_block_entries(normalized)
    if not entries:
        return None

    doc_id = f"txt_{hashlib.sha1(str(p.resolve()).encode('utf-8')).hexdigest()[:12]}"
    return RawXmlDocument(
        doc_id=doc_id,
        doc_type="text",
        parsed={
            "title": f"文本文书：{p.stem}",
            "doc_type": "text",
            "sections": [{
                "title": f"{p.suffix.lstrip('.').upper()} 全文（{len(entries)} 段）",
                "code": None,
                "code_display": None,
                "text": None,
                "entries": entries,
            }],
            "n_sections": 1,
            "n_entries": len(entries),
            "source_path": str(p),
            "_text_kind": p.suffix.lstrip(".").lower(),
            "_text_len": len(normalized),
        },
        source_path=str(p),
    )


# ---------------------------------------------------------------------------
# 目录门面：批量处理
# ---------------------------------------------------------------------------
def convert_text_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str,
) -> List[RawXmlDocument]:
    """扫描目录下所有 .txt/.md/.markdown 文件（跳过隐藏文件）。"""

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        return []

    files = sorted(
        p for p in d.rglob("*")
        if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES and not p.name.startswith(".")
    )
    docs: List[RawXmlDocument] = []
    for fp in files:
        try:
            doc = parse_text_file(fp)
            if doc is not None:
                docs.append(doc)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "text_parser.file failed",
                extra={"path": str(fp), "exc": str(exc)[:200]},
            )
    logger.info(
        "text_parser.bundle done",
        extra={
            "dir": str(d),
            "patient_id": patient_id,
            "n_files": len(files),
            "n_docs": len(docs),
        },
    )
    return docs


# ---------------------------------------------------------------------------
# 内部：编码嗅探读取
# ---------------------------------------------------------------------------
def _read_text_with_fallback(p: Path) -> str:
    raw_bytes = p.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _normalize_text(t: str) -> str:
    """去多余空白 + 归一换行。"""

    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _split_into_block_entries(text: str) -> List[Dict[str, Any]]:
    """按段落切分成 CDA-style observation entries。

    优先按 markdown 标题（^# / ^## ...）或明显章节头（例如 "一、"）切；
    否则按 ``_MAX_BLOCK_CHARS`` 硬切。
    """

    # 尝试按 markdown 标题切
    parts = re.split(r"\n(?=#{1,6}\s|[一二三四五六七八九十]+[、\.]|\d+[、\.]\s)", text)
    parts = [p.strip() for p in parts if p and p.strip()]

    # 如果切完之后每段还是太长，再按 _MAX_BLOCK_CHARS 硬切
    expanded: List[str] = []
    for p in parts:
        if len(p) <= _MAX_BLOCK_CHARS:
            expanded.append(p)
        else:
            for i in range(0, len(p), _MAX_BLOCK_CHARS):
                expanded.append(p[i:i + _MAX_BLOCK_CHARS])

    if len(expanded) > _MAX_BLOCKS:
        logger.info(
            "text_parser.truncated_blocks",
            extra={"n_blocks": len(expanded), "kept": _MAX_BLOCKS},
        )
        expanded = expanded[:_MAX_BLOCKS]

    entries: List[Dict[str, Any]] = []
    for i, block in enumerate(expanded, start=1):
        # 从块首行提取标题（若像标题）
        head = block.split("\n", 1)[0].strip()
        title = head[:60] if len(head) < 80 else f"Block {i}"
        entries.append({
            "kind": "observation",
            "code_display": f"{title}",
            "code": f"text_block_{i}",
            "value": block,
            "value_type": "ST",
        })
    return entries


__all__ = [
    "parse_text_file",
    "convert_text_bundle",
    "TEXT_SUFFIXES",
]
