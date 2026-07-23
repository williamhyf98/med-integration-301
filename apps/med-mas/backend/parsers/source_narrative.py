"""
backend.parsers.source_narrative
--------------------------------

分源精炼摘要的 **归类组装**（不从原数据抽取临床正文）。

- :func:`build_report_catalog` —— 仅从文件名/模态收集「本病例真实报告类型」白名单，
  注入 LLM prompt，供模型选用标签。
- :func:`assemble_per_source_narrative` —— **只消费 LLM 输出**，按白名单归类；
  白名单外的标签统一归入「其他」，不丢弃内容。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from backend.core.state import RawDataBundle, RawDicomSeries, RawEcgRecord, RawXmlDocument

# 病史板块固定字段（有则显示；顺序即展示顺序）
HISTORY_FIELD_ORDER: Tuple[str, ...] = (
    "主诉",
    "现病史",
    "既往史",
    "补充病史",
    "检查结果",
)

# 白名单外统一归入此类（不丢弃）
FALLBACK_LABEL = "其他"

_GROUP_KEYS = ("history", "lab", "exam", "imaging")


def build_report_catalog(raw: RawDataBundle) -> Dict[str, List[str]]:
    """从输入路径/模态收集本病例可用的报告类型名（元数据，非临床正文）。"""

    lab: List[str] = []
    exam: List[str] = []
    imaging: List[str] = []
    seen_lab: Set[str] = set()
    seen_exam: Set[str] = set()
    seen_imaging: Set[str] = set()

    for doc in raw.xml_documents:
        label = _report_type_from_path(doc.source_path or "")
        if not label:
            continue
        group = _guess_xml_group(doc)
        if group == "lab" and label not in seen_lab:
            seen_lab.add(label)
            lab.append(label)
        elif group == "exam" and label not in seen_exam:
            seen_exam.add(label)
            exam.append(label)

    for ser in raw.dicom_series:
        label = _modality_catalog_label(ser)
        if label and label not in seen_imaging:
            seen_imaging.add(label)
            imaging.append(label)

    if raw.ecg_records and "心电波形" not in seen_imaging:
        imaging.append("心电波形")

    return {
        "history": list(HISTORY_FIELD_ORDER),
        "lab": lab,
        "exam": exam,
        "imaging": imaging,
    }


def format_catalog_for_prompt(catalog: Mapping[str, Sequence[str]]) -> str:
    """把白名单格式化进 user prompt。"""

    lines = [
        "【本病例可用的分类标签白名单】",
        "请优先使用下列标签作为 per_source_narrative 各行的「类别名」。",
        "若某要点无法归入白名单中的任一标签，类别名请写「其他」（不要丢弃该要点）。",
        "",
        f"- 病史字段（history）：{' / '.join(catalog.get('history') or HISTORY_FIELD_ORDER)}",
    ]
    lab = list(catalog.get("lab") or [])
    exam = list(catalog.get("exam") or [])
    imaging = list(catalog.get("imaging") or [])
    lines.append(f"- 检验报告类型（lab）：{' / '.join(lab) if lab else '（本次无检验报告文件）'}")
    lines.append(f"- 检查报告类型（exam）：{' / '.join(exam) if exam else '（本次无检查报告文件）'}")
    lines.append(f"- 医学影像类型（imaging）：{' / '.join(imaging) if imaging else '（本次无影像原始数据）'}")
    return "\n".join(lines)


def assemble_per_source_narrative(
    llm_narrative: Any,
    catalog: Optional[Mapping[str, Sequence[str]]] = None,
) -> Dict[str, str]:
    """只根据 LLM 的 per_source_narrative 组装前端展示文本。

    - history：只保留约定字段；空字段不输出
    - lab/exam/imaging：白名单内保留原标签；白名单外并入「其他」
    - 不丢弃白名单外内容
    """

    catalog = catalog or {}
    raw_map = _coerce_narrative_dict(llm_narrative)

    out: Dict[str, str] = {}
    out["history"] = _assemble_history(raw_map.get("history"))
    out["lab"] = _assemble_report_group(raw_map.get("lab"), catalog.get("lab") or [])
    out["exam"] = _assemble_report_group(raw_map.get("exam"), catalog.get("exam") or [])
    out["imaging"] = _assemble_report_group(raw_map.get("imaging"), catalog.get("imaging") or [])

    for key in _GROUP_KEYS:
        if not out.get(key, "").strip():
            out[key] = "本次未提供"
    return out


# ---------------------------------------------------------------------------
# 组装细节
# ---------------------------------------------------------------------------
def _coerce_narrative_dict(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, str) and raw.strip():
        import json

        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return {}
    if not isinstance(raw, dict):
        return {}
    return raw


def _parse_labeled_lines(text: Any) -> List[Tuple[str, str]]:
    """解析 ``标签：内容`` 多行；无冒号的行并入上一标签或标为其他。"""

    if text is None:
        return []
    if isinstance(text, dict):
        items: List[Tuple[str, str]] = []
        for k, v in text.items():
            label = str(k).strip()
            body = str(v).strip() if v is not None else ""
            if label and body:
                items.append((label, body))
        return items

    s = str(text).strip()
    if not s:
        return []

    items = []
    pending_label: Optional[str] = None
    pending_parts: List[str] = []

    def _flush() -> None:
        nonlocal pending_label, pending_parts
        if pending_label and pending_parts:
            body = "；".join(p for p in pending_parts if p.strip()).strip("； ")
            if body:
                items.append((pending_label, body))
        pending_label = None
        pending_parts = []

    for line in s.splitlines():
        line = line.strip().lstrip("•·- ").strip()
        if not line:
            continue
        # 支持中文冒号与英文冒号
        idx = -1
        for sep in ("：", ":"):
            j = line.find(sep)
            if j > 0 and (idx < 0 or j < idx):
                idx = j
        if 0 < idx <= 16:
            _flush()
            pending_label = line[:idx].strip()
            pending_parts = [line[idx + 1 :].strip()]
        else:
            if pending_label:
                pending_parts.append(line)
            else:
                items.append((FALLBACK_LABEL, line))
    _flush()
    return items


def _assemble_history(raw: Any) -> str:
    parsed = _parse_labeled_lines(raw)
    by_label: Dict[str, str] = {}
    for label, body in parsed:
        # 归一常见别名
        norm = _normalize_history_label(label)
        if norm not in HISTORY_FIELD_ORDER:
            # 病史白名单外 → 并入补充病史（不丢）
            norm = "补充病史"
        prev = by_label.get(norm)
        by_label[norm] = f"{prev}；{body}" if prev else body

    lines = []
    for field in HISTORY_FIELD_ORDER:
        body = (by_label.get(field) or "").strip()
        if body:
            lines.append(f"{field}：{body}")
    return "\n".join(lines)


def _normalize_history_label(label: str) -> str:
    t = label.strip()
    aliases = {
        "主诉": "主诉",
        "现病史": "现病史",
        "既往史": "既往史",
        "既往病史": "既往史",
        "疾病史": "既往史",
        "补充病史": "补充病史",
        "其他史": "补充病史",
        "其它史": "补充病史",
        "过敏史": "补充病史",
        "手术史": "补充病史",
        "个人史": "补充病史",
        "家族史": "补充病史",
        "传染病史": "补充病史",
        "婚育史": "补充病史",
        "检查结果": "检查结果",
        "体格检查": "检查结果",
        "查体": "检查结果",
        "生命体征": "检查结果",
    }
    if t in aliases:
        return aliases[t]
    for k, v in aliases.items():
        if k in t:
            return v
    return t


def _assemble_report_group(raw: Any, whitelist: Sequence[str]) -> str:
    parsed = _parse_labeled_lines(raw)
    if not parsed:
        return ""

    allow = {w.strip() for w in whitelist if w and str(w).strip()}
    # 允许模型直接写「其他」
    allow.add(FALLBACK_LABEL)

    ordered_labels: List[str] = []
    buckets: Dict[str, List[str]] = {}

    for label, body in parsed:
        label = label.strip()
        body = body.strip()
        if not body:
            continue
        # 模糊匹配白名单（包含关系）
        matched = _match_whitelist(label, allow - {FALLBACK_LABEL})
        final = matched if matched else FALLBACK_LABEL
        if final not in buckets:
            buckets[final] = []
            ordered_labels.append(final)
        if body not in buckets[final]:
            buckets[final].append(body)

    # 白名单顺序优先，再「其他」
    prefer = [w for w in whitelist if w in buckets]
    rest = [lb for lb in ordered_labels if lb not in prefer]
    final_order = prefer + rest

    lines = []
    for lb in final_order:
        parts = buckets.get(lb) or []
        if not parts:
            continue
        lines.append(f"{lb}：{'；'.join(parts)}")
    return "\n".join(lines)


def _match_whitelist(label: str, allow: Set[str]) -> Optional[str]:
    if label in allow:
        return label
    # 完全相等忽略空白
    for w in allow:
        if label.replace(" ", "") == w.replace(" ", ""):
            return w
    # 双向包含：生化检验 vs 生化检验报告
    for w in allow:
        if label in w or w in label:
            return w
    return None


# ---------------------------------------------------------------------------
# catalog helpers（仅路径/模态元数据）
# ---------------------------------------------------------------------------
def _report_type_from_path(source_path: str) -> str:
    if not source_path:
        return ""
    stem = Path(source_path).stem
    parts = stem.split("_")
    type_parts: List[str] = []
    for p in parts:
        if re.search(r"[\u4e00-\u9fff]", p):
            type_parts.append(p)
        elif type_parts and p.isdigit():
            break
    return "".join(type_parts)


def _guess_xml_group(doc: RawXmlDocument) -> str:
    doc_type = (doc.doc_type or "").upper()
    title = (doc.parsed.get("title") or "").strip()
    src = doc.source_path or ""
    if "检验" in src or "检验" in title or "STUDIES" in doc_type:
        return "lab"
    if "检查" in src or "检查" in title or "C0006" in doc_type:
        return "exam"
    if "入院" in title or "病历" in title or "文书" in src or "C0034" in doc_type:
        return "history"
    if "检验" in src:
        return "lab"
    return "exam"


def _modality_catalog_label(ser: RawDicomSeries) -> str:
    mod = (ser.modality or "").upper()
    mapping = {
        "US": "超声",
        "CR": "X光",
        "DX": "X光",
        "CT": "CT",
        "MR": "MRI",
        "MG": "钼靶",
        "PT": "PET",
        "NM": "核医学",
    }
    return mapping.get(mod, mod or "")


__all__ = [
    "HISTORY_FIELD_ORDER",
    "FALLBACK_LABEL",
    "build_report_catalog",
    "format_catalog_for_prompt",
    "assemble_per_source_narrative",
]
