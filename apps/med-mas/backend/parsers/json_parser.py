"""
backend.parsers.json_parser
---------------------------

**JSON 医学文档解析器** 门面。参考 :mod:`backend.parsers.text_parser`
的组织：把 ``.json`` / ``.xml1`` 文件（比赛 demodata 里的检查报告
JSON、门诊问诊对话 JSON、书写规范 JSON）包装成 :class:`RawXmlDocument`，
让 specialist 通过 xml_documents 通路吃到。

支持格式（2026-07-17 会议 demodata 新增）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
- ``.xml1`` —— 数据发布方为防止误开 XML 阅读器加的后缀，**实际内容是 JSON**
- ``.json`` —— 门诊问诊对话记录 / 书写规范要点 / 检查报告数据 等

智能分派
~~~~~~~~
- 含 ``对话记录`` / ``dialogue`` 字段 → 走「对话式」模板：
  `[轮次 N] <角色>：<内容>`
- 含 ``诊断结论`` / ``检查所见`` / ``审核医生`` 字段 → 走「检查报告」
  模板：拼成中文小标题格式
- 其他通用 dict → flatten 成 `key: value` 多行

三种输出都塞进 ``RawXmlDocument.parsed`` 的 ``sections/entries`` 结构，
兼容 specialist_agent._render_document 通路。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from backend.core.state import RawXmlDocument
from backend.utils.logger import get_logger

logger = get_logger(__name__)


JSON_SUFFIXES = {".json", ".xml1"}


# ---------------------------------------------------------------------------
# 单文件门面
# ---------------------------------------------------------------------------
def parse_json_file(path: Union[str, Path]) -> Optional[RawXmlDocument]:
    """把一份 .json/.xml1 读为 :class:`RawXmlDocument`。失败返回 None。"""

    p = Path(path)
    if not p.is_file() or p.suffix.lower() not in JSON_SUFFIXES:
        return None

    raw = _read_text_with_fallback(p)
    if not raw.strip():
        return None

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning(
            "json_parser.parse failed, fall back to text",
            extra={"path": str(p), "exc": str(exc)[:200]},
        )
        # 解析失败 → 全量文本一段
        return _make_fallback_text_doc(p, raw)

    if not isinstance(data, (dict, list)):
        return _make_fallback_text_doc(p, raw)

    # 三类分派
    if isinstance(data, dict) and _looks_like_dialogue(data):
        entries, title = _entries_from_dialogue(data)
        doc_type = "json_dialogue"
    elif isinstance(data, dict) and _looks_like_exam_report(data):
        entries, title = _entries_from_exam_report(data)
        doc_type = "json_exam_report"
    else:
        entries, title = _entries_from_generic(data)
        doc_type = "json_generic"

    if not entries:
        return _make_fallback_text_doc(p, raw)

    doc_id = f"json_{hashlib.sha1(str(p.resolve()).encode('utf-8')).hexdigest()[:12]}"
    return RawXmlDocument(
        doc_id=doc_id,
        doc_type=doc_type,
        parsed={
            "title": title or f"{doc_type}：{p.stem}",
            "doc_type": doc_type,
            "sections": [{
                "title": title or p.stem,
                "code": None,
                "code_display": None,
                "text": None,
                "entries": entries,
            }],
            "n_sections": 1,
            "n_entries": len(entries),
            "source_path": str(p),
            "_json_kind": doc_type,
        },
        source_path=str(p),
    )


# ---------------------------------------------------------------------------
# 目录门面
# ---------------------------------------------------------------------------
def convert_json_bundle(
    dir_path: Union[str, Path],
    *,
    patient_id: str = "",
) -> List[RawXmlDocument]:
    """扫描目录下所有 .json/.xml1 文件，返回 RawXmlDocument 列表。"""

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        return []

    files = sorted(
        p for p in d.rglob("*")
        if p.is_file() and p.suffix.lower() in JSON_SUFFIXES and not p.name.startswith(".")
    )
    docs: List[RawXmlDocument] = []
    for fp in files:
        try:
            doc = parse_json_file(fp)
            if doc is not None:
                docs.append(doc)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "json_parser.file failed",
                extra={"path": str(fp), "exc": str(exc)[:200]},
            )
    logger.info(
        "json_parser.bundle done",
        extra={"dir": str(d), "patient_id": patient_id,
               "n_files": len(files), "n_docs": len(docs)},
    )
    return docs


# ---------------------------------------------------------------------------
# 内部：三种分派 detector + entry builder
# ---------------------------------------------------------------------------
_DIALOGUE_KEYS = {"对话记录", "dialogue", "dialogues", "conversation"}
_EXAM_REPORT_KEYS = {"检查所见", "诊断结论", "审核医生", "检查医生"}


def _looks_like_dialogue(data: Dict[str, Any]) -> bool:
    return any(k in data for k in _DIALOGUE_KEYS)


def _looks_like_exam_report(data: Dict[str, Any]) -> bool:
    return sum(1 for k in _EXAM_REPORT_KEYS if k in data) >= 2


def _entries_from_dialogue(data: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
    """对话式 JSON → entries：``[轮 N] 角色：内容``。"""

    entries: List[Dict[str, Any]] = []
    # 患者头信息（第 1 条 entry）
    patient = data.get("患者") or data.get("patient") or {}
    if isinstance(patient, dict) and patient:
        head_bits = []
        for k in ("患者ID", "性别", "年龄", "过敏史", "家族史", "既往史"):
            v = patient.get(k)
            if v not in (None, "", "无"):
                head_bits.append(f"{k}：{v}")
        if head_bits:
            entries.append({
                "kind": "observation",
                "code_display": "患者信息",
                "code": "json_patient",
                "value": "；".join(head_bits),
                "value_type": "ST",
            })

    # 就诊科室
    dept = data.get("就诊科室") or data.get("department")
    if dept:
        entries.append({
            "kind": "observation",
            "code_display": "就诊科室",
            "code": "json_dept",
            "value": str(dept),
            "value_type": "ST",
        })

    # 对话轮次
    dialogue = None
    for k in _DIALOGUE_KEYS:
        if k in data:
            dialogue = data[k]
            break
    if isinstance(dialogue, list):
        lines = []
        for turn in dialogue:
            if not isinstance(turn, dict):
                continue
            no = turn.get("轮次") or turn.get("turn") or ""
            role = turn.get("发言人") or turn.get("role") or "?"
            content = turn.get("内容") or turn.get("content") or ""
            content = str(content).strip()
            if not content:
                continue
            prefix = f"[轮 {no}] " if no != "" else ""
            lines.append(f"{prefix}{role}：{content}")
        if lines:
            # 一次全量塞进单个 entry，避免 entries 太多
            entries.append({
                "kind": "observation",
                "code_display": "问诊对话记录",
                "code": "json_dialogue",
                "value": "\n".join(lines),
                "value_type": "ST",
            })

    title = f"问诊对话（{dept or '未知科室'}）"
    return entries, title


def _entries_from_exam_report(data: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
    """检查报告 JSON → entries：每个字段一条 observation。"""

    entries: List[Dict[str, Any]] = []
    # 关键字段有优先顺序
    key_order = (
        "PatientId", "图像ID", "检查项目", "检查部位", "检查时间",
        "检查医生", "审核时间", "审核医生",
        "检查所见", "诊断结论", "结论", "备注",
    )
    seen: set = set()
    for k in key_order:
        if k in data:
            v = data[k]
            v_str = _stringify_value(v)
            if v_str:
                entries.append({
                    "kind": "observation",
                    "code_display": k,
                    "code": f"json_{k}",
                    "value": v_str,
                    "value_type": "ST",
                })
            seen.add(k)
    # 其他字段（保底）
    for k, v in data.items():
        if k in seen:
            continue
        v_str = _stringify_value(v)
        if v_str:
            entries.append({
                "kind": "observation",
                "code_display": str(k),
                "code": f"json_{k}",
                "value": v_str,
                "value_type": "ST",
            })

    title_bits = []
    if data.get("检查项目"):
        title_bits.append(str(data["检查项目"]))
    elif data.get("PatientId"):
        title_bits.append(f"检查报告 {data['PatientId']}")
    title = "检查报告：" + "".join(title_bits) if title_bits else "检查报告"
    return entries, title


def _entries_from_generic(data: Any) -> tuple[List[Dict[str, Any]], str]:
    """通用 JSON → entries：字段 flatten。"""

    entries: List[Dict[str, Any]] = []
    if isinstance(data, dict):
        for k, v in data.items():
            v_str = _stringify_value(v)
            if v_str:
                entries.append({
                    "kind": "observation",
                    "code_display": str(k),
                    "code": f"json_{k}",
                    "value": v_str,
                    "value_type": "ST",
                })
    elif isinstance(data, list):
        # 顶层是 list：整体作为一条
        val = json.dumps(data, ensure_ascii=False, indent=2)
        entries.append({
            "kind": "observation",
            "code_display": "JSON 列表",
            "code": "json_list",
            "value": val[:4000],
            "value_type": "ST",
        })
    return entries, "JSON 文档"


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _stringify_value(v: Any, max_chars: int = 2000) -> str:
    """把任意 JSON 值转为字符串，dict/list 走 json.dumps 保留结构。"""

    if v is None or v == "":
        return ""
    if isinstance(v, str):
        s = v.strip()
    elif isinstance(v, (int, float, bool)):
        s = str(v)
    elif isinstance(v, dict):
        # 平铺 key:value
        bits = []
        for kk, vv in v.items():
            vs = _stringify_value(vv, 200)
            if vs:
                bits.append(f"{kk}={vs}")
        s = "；".join(bits)
    elif isinstance(v, list):
        # 展开为 " · a · b · c"
        bits = [_stringify_value(x, 200) for x in v]
        bits = [b for b in bits if b]
        s = " · ".join(bits)
    else:
        try:
            s = json.dumps(v, ensure_ascii=False)
        except Exception:
            s = repr(v)
    if len(s) > max_chars:
        s = s[:max_chars] + " … [略]"
    return s


def _read_text_with_fallback(p: Path) -> str:
    raw_bytes = p.read_bytes()
    # utf-8-sig 放最前：能自动剥掉 UTF-8 BOM（demodata 里部分 .xml1 带 BOM）
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _make_fallback_text_doc(p: Path, raw: str) -> RawXmlDocument:
    """JSON 解析失败/结构异常时的兜底：塞全文一段。"""

    doc_id = f"json_{hashlib.sha1(str(p.resolve()).encode('utf-8')).hexdigest()[:12]}"
    return RawXmlDocument(
        doc_id=doc_id,
        doc_type="json_raw_text",
        parsed={
            "title": p.stem,
            "doc_type": "json_raw_text",
            "sections": [{
                "title": p.stem,
                "code": None,
                "code_display": None,
                "text": None,
                "entries": [{
                    "kind": "observation",
                    "code_display": "JSON 原文",
                    "code": "json_raw",
                    "value": raw[:8000],
                    "value_type": "ST",
                }],
            }],
            "n_sections": 1,
            "n_entries": 1,
            "source_path": str(p),
        },
        source_path=str(p),
    )


__all__ = [
    "parse_json_file",
    "convert_json_bundle",
    "JSON_SUFFIXES",
]
