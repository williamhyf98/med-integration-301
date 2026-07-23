"""
backend.utils.report_document
-----------------------------

辅助诊断报告的**唯一正文源**。PDF / Markdown 导出都从这里取同一套
章节与文本，再各自渲染格式。

章节骨架（与医院风格 PDF 一致）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  封面元信息
  一、分源摘要
  二、最终诊断
  三、治疗方案
  四、RAG 引用          ← 仅 ``RAG_ENABLED=true`` 时出现
  四/五、不确定项与系统警告
  附录 A：结构化 SOAP 报告
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# 块模型
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DocBlock:
    """一份报告正文的原子块。

    kind
    ~~~~
    - ``title``     报告大标题（封面）
    - ``subtitle``  封面副标题
    - ``meta``      封面元信息一行 ``标签\\t值``
    - ``h1`` / ``h2`` / ``h3``  章节标题
    - ``body``      正文
    - ``muted``     次要/占位说明
    - ``bullet``    项目符号行（不含前缀符号；渲染时加）
    - ``pagebreak`` 分页提示（MD 用分隔线，PDF 用 PageBreak）
    - ``pre``       预格式/整块 markdown 兜底
    """

    kind: str
    text: str = ""


# ---------------------------------------------------------------------------
# 公共工具
# ---------------------------------------------------------------------------
_NARRATIVE_LABELS = {
    "history": "病史（history）",
    "lab": "检验（lab）",
    "exam": "检查（exam）",
    "imaging": "影像（imaging）",
}

_APPENDIX_ORDER: Sequence[str] = (
    "病例综合摘要",
    "主要问题列表",
    "风险分层与危急提示",
    "建议诊断方向",
    "建议检查与补充资料",
    "初步治疗与处置建议",
    "转诊/分级救治建议",
    "待确认项",
    "不确定性声明",
)

_GUIDELINE_ID_PREFIXES = ("mr_", "ur_")
_TITLE_STRIP_PREFIXES = (
    "转载：", "转载:", "转贴：", "转贴:", "转自：", "转自:",
    "[转载]", "【转载】", "【转】", "[转]",
    "转 ", "转·", "转 · ",
)

_DOC_EDIT_DIAG_RE = re.compile(
    r'###[ \t]*【\s*诊断\s*】[ \t]*\n(.*?)(?=\n###[ \t]*【|\Z)',
    re.DOTALL,
)
_DOC_EDIT_TREAT_RE = re.compile(
    r'###[ \t]*【\s*治疗方案\s*】[ \t]*\n(.*?)(?=\n###[ \t]*【|\Z)',
    re.DOTALL,
)
_DIAG_HEADER_RE = re.compile(r'^\s*【\s*P?(\d+)?\s*】\s*(.+?)\s*$')
_DIAG_EVIDENCE_RE = re.compile(
    r'^\s*(?:依据|证据|支持证据|支撑证据)\s*[:：]\s*(.+?)\s*$'
)
_SUBHEAD_RE = re.compile(
    r'^\s*【\s*(?:待确认项|待确认|系统提示|重要提示|注意|警告|不确定项|不确定性声明)\s*】\s*$'
)
_TREAT_SUBSECTION_RE = re.compile(
    r'^\s*[·・-]?\s*(当前状态评估|状态评估|现状评估|建议补充检查|建议检查|'
    r'需警惕的并发症|并发症风险|警惕并发症|初步治疗建议|治疗建议|治疗方案|'
    r'综合建议|随访|转诊建议)\s*[:：]\s*(.*?)\s*$'
)
_TREAT_BULLET_RE = re.compile(r'^\s{2,}[-·・]\s+(.+?)\s*$')


def _pretty_datetime(iso_str: Any) -> str:
    if not iso_str:
        return ""
    try:
        s = str(iso_str).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso_str)


def _fmt_duration_ms(ms: Any) -> str:
    try:
        v = int(ms or 0)
    except (ValueError, TypeError):
        return "-"
    if v <= 0:
        return "-"
    if v < 1000:
        return f"{v} ms"
    return f"{v / 1000.0:.2f} s"


def _rag_enabled() -> bool:
    try:
        from backend.core.config import get_settings
        return bool(get_settings().rag.enabled)
    except Exception:  # noqa: BLE001
        return False


def _extract_doctor_edited(
    report_md: Any,
) -> Tuple[Optional[str], Optional[str]]:
    if not report_md:
        return None, None
    s = str(report_md)
    diag: Optional[str] = None
    treat: Optional[str] = None
    m = _DOC_EDIT_DIAG_RE.search(s)
    if m:
        v = m.group(1).strip()
        diag = v or None
    m = _DOC_EDIT_TREAT_RE.search(s)
    if m:
        v = m.group(1).strip()
        treat = v or None
    return diag, treat


def _clean_guideline_title(raw_title: str) -> str:
    s = (raw_title or "").strip()
    if not s or s in ("-", "unknown", "MedRAS", "UltraRAG"):
        return ""
    for _ in range(3):
        changed = False
        for pfx in _TITLE_STRIP_PREFIXES:
            if s.startswith(pfx):
                s = s[len(pfx):].strip()
                changed = True
                break
        if not changed:
            break
    while s.startswith("转") and len(s) > 1 and s[1] in ("·", ":", "：", " ", "，"):
        s = s[1:].lstrip("·:： ，").strip()
    return s


def _guideline_titles(report: Dict[str, Any]) -> List[str]:
    ev_list = report.get("rag_evidence") or []
    titles: List[str] = []
    seen: set = set()
    for ev in ev_list:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("evidence_id") or ev.get("id") or "")
        if not eid.startswith(_GUIDELINE_ID_PREFIXES):
            continue
        title = _clean_guideline_title(
            str(ev.get("title") or ev.get("source_title") or "")
        )
        if not title or title in seen:
            continue
        seen.add(title)
        titles.append(title)
    return titles


# ---------------------------------------------------------------------------
# 各章 → blocks
# ---------------------------------------------------------------------------
def _blocks_cover(report: Dict[str, Any], case_meta: Dict[str, Any]) -> List[DocBlock]:
    qn = case_meta.get("question_no") or case_meta.get("case_id") or "-"
    title = case_meta.get("case_title") or f"病例 {case_meta.get('case_id', '-')}"
    out: List[DocBlock] = [
        DocBlock("title", "临床辅助诊断报告"),
        DocBlock("subtitle", f"病例：{title}"),
    ]
    if qn and str(qn) != str(case_meta.get("case_id") or ""):
        out.append(DocBlock("subtitle", f"报告编号：{qn}"))

    meta_rows = [
        ("病例编号", str(case_meta.get("case_id", "-") or "-")),
        ("生成时间", _pretty_datetime(report.get("generated_at")) or "-"),
        ("运行耗时", _fmt_duration_ms(report.get("duration_ms"))),
        (
            "反思迭代",
            f"scribe={report.get('scribe_iterations', 0)} / critique={report.get('critique_iterations', 0)}",
        ),
        (
            "降级层级",
            f"{report.get('fallback_level', '-')} (max: {report.get('fallback_level_max', '-')})",
        ),
    ]
    for k, v in meta_rows:
        # 与 PDF 封面表格抽出文本对齐：用「标签：值」单行
        out.append(DocBlock("body", f"{k}：{v}"))
    out.append(DocBlock("pagebreak"))
    return out


def _blocks_narrative(report: Dict[str, Any]) -> List[DocBlock]:
    out: List[DocBlock] = [DocBlock("h1", "一、分源摘要")]
    narr = report.get("per_source_narrative") or {}
    if not isinstance(narr, dict) or not narr:
        out.append(DocBlock("muted", "（无分源摘要，可能是流程未完整执行）"))
        return out

    for k in ("history", "lab", "exam", "imaging"):
        text = narr.get(k) or ""
        out.append(DocBlock("h2", _NARRATIVE_LABELS.get(k, k)))
        if str(text).strip():
            out.append(DocBlock("body", str(text).strip()))
        else:
            out.append(DocBlock("muted", "（本类型来源无摘要）"))

    extras = {k: v for k, v in narr.items() if k not in _NARRATIVE_LABELS}
    if extras:
        out.append(DocBlock("h2", "其它来源"))
        for k, v in extras.items():
            out.append(DocBlock("h3", f"[{k}]"))
            out.append(DocBlock("body", str(v or "").strip()))
    return out


def _blocks_from_edited_diagnosis(text: str) -> List[DocBlock]:
    out: List[DocBlock] = []
    diag_idx = 0
    buffer: List[str] = []

    def flush_body() -> None:
        if not buffer:
            return
        merged = "\n".join(l.strip() for l in buffer if l.strip())
        if merged:
            out.append(DocBlock("body", merged))
        buffer.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_body()
            continue
        if _SUBHEAD_RE.match(line):
            flush_body()
            out.append(DocBlock("h3", line.strip()))
            continue
        m = _DIAG_HEADER_RE.match(line)
        if m:
            flush_body()
            diag_idx += 1
            prio = m.group(1)
            rest = (m.group(2) or "").strip()
            name_only = re.sub(r'\s*[·・]\s*\S+\s*$', '', rest).strip() or rest
            prio_txt = f" [优先级：{prio}]" if prio else ""
            out.append(DocBlock("h2", f"诊断 {diag_idx}：{name_only}{prio_txt}".strip()))
            continue
        m = _DIAG_EVIDENCE_RE.match(line)
        if m:
            flush_body()
            content = m.group(1).strip()
            if content:
                out.append(DocBlock("muted", f"支持证据：{content}"))
            continue
        buffer.append(line)
    flush_body()
    return out


def _blocks_from_edited_treatment(text: str) -> List[DocBlock]:
    out: List[DocBlock] = []
    diag_idx = 0
    buffer: List[str] = []

    def flush_body() -> None:
        if not buffer:
            return
        merged = "\n".join(l.strip() for l in buffer if l.strip())
        if merged:
            out.append(DocBlock("body", merged))
        buffer.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_body()
            continue
        m = _DIAG_HEADER_RE.match(line)
        if m and not _TREAT_SUBSECTION_RE.match(line):
            flush_body()
            diag_idx += 1
            rest = (m.group(2) or "").strip()
            name_only = re.sub(r'\s*[·・]\s*\S+\s*$', '', rest).strip() or rest
            out.append(DocBlock("h2", f"诊断 {diag_idx}：{name_only}".strip()))
            continue
        m = _TREAT_SUBSECTION_RE.match(line)
        if m:
            flush_body()
            label = m.group(1).strip()
            inline_content = (m.group(2) or "").strip()
            out.append(DocBlock("h3", label))
            if inline_content:
                out.append(DocBlock("body", inline_content))
            continue
        m = _TREAT_BULLET_RE.match(line)
        if m:
            flush_body()
            out.append(DocBlock("bullet", m.group(1).strip()))
            continue
        buffer.append(line)
    flush_body()
    return out


def _blocks_diagnoses(report: Dict[str, Any]) -> List[DocBlock]:
    out: List[DocBlock] = [DocBlock("h1", "二、最终诊断")]
    diag_edited, _ = _extract_doctor_edited(report.get("report_md"))
    if diag_edited:
        out.extend(_blocks_from_edited_diagnosis(diag_edited))
        return out

    diags = report.get("diagnoses") or []
    if not diags:
        out.append(DocBlock("muted", "（未产出结构化诊断）"))
        return out

    for idx, d in enumerate(diags, start=1):
        if not isinstance(d, dict):
            continue
        name = d.get("name") or d.get("id") or f"诊断 #{idx}"
        pri = d.get("priority") or d.get("category") or ""
        pri_txt = f"[优先级：{pri}]" if pri else ""
        out.append(DocBlock("h2", f"诊断 {idx}：{name} {pri_txt}".strip()))
        ev = d.get("evidence") or []
        if isinstance(ev, list) and ev:
            out.append(DocBlock("muted", f"支持证据：{'、'.join(str(x) for x in ev)}"))
        elif d.get("evidence_ids"):
            out.append(DocBlock(
                "muted",
                f"支持证据：{'、'.join(str(x) for x in d.get('evidence_ids'))}",
            ))
        for k in ("description", "rationale", "note"):
            v = d.get(k)
            if v:
                out.append(DocBlock("body", str(v)))
    return out


def _plan_subblock_blocks(label: str, value: Any) -> List[DocBlock]:
    if not value:
        return []
    out: List[DocBlock] = [DocBlock("h3", label)]
    if isinstance(value, str):
        out.append(DocBlock("body", value.strip()))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                head = item.get("name") or item.get("title") or ""
                detail_parts: List[str] = []
                for k in ("dosage", "route", "frequency", "duration", "detail", "note", "description"):
                    v = item.get(k)
                    if v:
                        detail_parts.append(f"{k}={v}")
                line = head + (" - " + "; ".join(detail_parts) if detail_parts else "")
                out.append(DocBlock("bullet", line or str(item)))
            else:
                out.append(DocBlock("bullet", str(item)))
    else:
        out.append(DocBlock("body", str(value)))
    return out


def _blocks_treatment(report: Dict[str, Any]) -> List[DocBlock]:
    out: List[DocBlock] = [DocBlock("h1", "三、治疗方案")]
    _, treat_edited = _extract_doctor_edited(report.get("report_md"))
    if treat_edited:
        out.extend(_blocks_from_edited_treatment(treat_edited))
        return out

    diags = report.get("diagnoses") or []
    plans_found = 0
    for idx, d in enumerate(diags, start=1):
        if not isinstance(d, dict):
            continue
        plan = d.get("treatment_plan") or {}
        if not plan:
            continue
        plans_found += 1
        name = d.get("name") or f"诊断 #{idx}"
        out.append(DocBlock("h2", f"诊断 {idx}：{name}"))
        out.extend(_plan_subblock_blocks("现状评估", plan.get("status_eval")))
        out.extend(_plan_subblock_blocks("建议检查", plan.get("recommended_checks")))
        out.extend(_plan_subblock_blocks("并发症风险", plan.get("complication_risks")))
        out.extend(_plan_subblock_blocks("治疗建议", plan.get("treatment")))
        for legacy_k, legacy_label in (("plan", "综合建议"), ("followup", "随访")):
            if plan.get(legacy_k):
                out.extend(_plan_subblock_blocks(legacy_label, plan.get(legacy_k)))

    if plans_found == 0:
        out.append(DocBlock("muted", "（未产出结构化治疗方案）"))
    return out


def _blocks_rag(report: Dict[str, Any], section_no: str) -> List[DocBlock]:
    out: List[DocBlock] = [DocBlock("h1", f"{section_no}、RAG 引用")]
    titles = _guideline_titles(report)
    if not titles:
        out.append(DocBlock("muted", "（本次生成未引用指南证据）"))
        return out
    for i, title in enumerate(titles, start=1):
        out.append(DocBlock("body", f"{i}. {title}"))
    return out


def _blocks_uncertainties(report: Dict[str, Any], section_no: str) -> List[DocBlock]:
    out: List[DocBlock] = [DocBlock("h1", f"{section_no}、不确定项与系统警告")]
    uncertainties = report.get("uncertainties") or []
    warnings = report.get("warnings") or []

    if not uncertainties and not warnings and not report.get("error_message"):
        out.append(DocBlock("muted", "（无待确认项与警告）"))
        return out

    if uncertainties:
        out.append(DocBlock("h2", "待确认项 (uncertainties)"))
        for it in uncertainties:
            out.append(DocBlock("bullet", str(it)))
    if warnings:
        out.append(DocBlock("h2", "系统警告 (warnings)"))
        for w in warnings:
            out.append(DocBlock("bullet", str(w)))
    if report.get("error_message"):
        out.append(DocBlock("h2", "错误信息 (error_message)"))
        out.append(DocBlock("body", str(report["error_message"])))
    return out


def _blocks_appendix(report: Dict[str, Any]) -> List[DocBlock]:
    out: List[DocBlock] = [
        DocBlock("pagebreak"),
        DocBlock("h1", "附录 A：结构化 SOAP 报告"),
    ]
    sections = report.get("sections_md") or {}
    if isinstance(sections, dict) and sections:
        for title in _APPENDIX_ORDER:
            body = sections.get(title, "")
            out.append(DocBlock("h2", title))
            if body and str(body).strip():
                out.append(DocBlock("body", str(body).strip()))
            else:
                out.append(DocBlock("muted", "（本段无内容）"))
        extra_keys = [k for k in sections.keys() if k not in _APPENDIX_ORDER]
        if extra_keys:
            out.append(DocBlock("h2", "附加段落"))
            for k in extra_keys:
                out.append(DocBlock("h3", str(k)))
                out.append(DocBlock("body", str(sections.get(k) or "").strip()))
        return out

    md = report.get("report_md") or ""
    if md:
        out.append(DocBlock("muted", "（未拆解 9 段，展示整体 report_md）"))
        out.append(DocBlock("pre", str(md).strip()))
    else:
        out.append(DocBlock("muted", "（无附录内容）"))
    return out


# ---------------------------------------------------------------------------
# 总装
# ---------------------------------------------------------------------------
def build_case_report_blocks(
    report_dict: Dict[str, Any],
    case_meta: Dict[str, Any],
    *,
    include_rag: Optional[bool] = None,
    include_cover: bool = True,
) -> List[DocBlock]:
    """组装完整报告正文块。``include_rag=None`` 时读配置 ``RAG_ENABLED``。"""

    report = report_dict or {}
    meta = case_meta or {}
    rag_on = _rag_enabled() if include_rag is None else bool(include_rag)

    blocks: List[DocBlock] = []
    if include_cover:
        blocks.extend(_blocks_cover(report, meta))
    blocks.extend(_blocks_narrative(report))
    blocks.extend(_blocks_diagnoses(report))
    blocks.extend(_blocks_treatment(report))

    next_no = 4
    if rag_on:
        blocks.extend(_blocks_rag(report, _cn_num(next_no)))
        next_no += 1
    blocks.extend(_blocks_uncertainties(report, _cn_num(next_no)))
    blocks.extend(_blocks_appendix(report))
    return blocks


def _cn_num(n: int) -> str:
    mapping = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九"}
    return mapping.get(n, str(n))


def blocks_to_markdown(blocks: Iterable[DocBlock]) -> str:
    """把同一套 DocBlock 渲成 Markdown（文本内容与 PDF 一致）。"""

    lines: List[str] = []
    for b in blocks:
        kind, text = b.kind, b.text or ""
        if kind == "pagebreak":
            lines.append("")
            lines.append("---")
            lines.append("")
            continue
        if kind == "title":
            lines.append(f"# {text}")
            lines.append("")
            continue
        if kind == "subtitle":
            lines.append(f"**{text}**")
            lines.append("")
            continue
        if kind == "h1":
            if lines and lines[-1] != "":
                lines.append("")
            lines.append(f"## {text}")
            lines.append("")
            continue
        if kind == "h2":
            if lines and lines[-1] != "":
                lines.append("")
            lines.append(f"### {text}")
            lines.append("")
            continue
        if kind == "h3":
            if lines and lines[-1] != "":
                lines.append("")
            lines.append(f"#### {text}")
            lines.append("")
            continue
        if kind == "bullet":
            lines.append(f"- {text}")
            continue
        if kind == "muted":
            lines.append(f"*{text}*")
            lines.append("")
            continue
        if kind in ("body", "pre"):
            lines.append(text)
            lines.append("")
            continue
    # 收尾：去掉多余空行
    while lines and lines[-1] == "":
        lines.pop()
    lines.append("")
    return "\n".join(lines)


def build_case_answer_md(
    report_dict: Dict[str, Any],
    case_meta: Dict[str, Any],
    *,
    include_rag: Optional[bool] = None,
) -> str:
    """导出 Markdown：与 PDF 同源 DocBlock。"""

    return blocks_to_markdown(
        build_case_report_blocks(report_dict, case_meta, include_rag=include_rag)
    )
