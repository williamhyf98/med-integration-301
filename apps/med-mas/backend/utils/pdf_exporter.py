"""
backend.utils.pdf_exporter
--------------------------

医院辅助诊断报告 PDF 生成器。设计前提：**中文优先**，无外部字体依赖。

- 用 ``reportlab`` 内置 CID 字体 ``STSong-Light`` 渲染中文，纯 wheel 依赖；
  部署到任意 Linux/Windows 都免装系统字体。
- 报告结构：

  ============  ============================================================
  section       内容
  ============  ============================================================
  封面          报告标题 / 病例标题 / case_id / 生成时间 / 耗时等
  1. 分源摘要   ``per_source_narrative`` 的 4 组文本
  2. 最终诊断   ``diagnoses[].name/priority/evidence``
  3. 治疗方案   ``diagnoses[].treatment_plan`` 4 个子块（现状/检查/风险/治疗）
  4. RAG 引用   仅 ``RAG_ENABLED=true`` 时出现（真指南名）
  4/5. 不确定项 ``uncertainties[]`` + ``warnings[]``（RAG 关时为第四章）
  附录 A        9 段结构化 markdown（``sections_md`` / ``report_md``）

  正文由 :mod:`backend.utils.report_document` 统一组装；Markdown 导出同源。
  ============  ============================================================

- 全部字段做**空值容忍**：字段不存在或为空时降级为占位文本，绝不 raise。
- 不引入模板引擎（避免另装 jinja2）；用 reportlab 的 Platypus flowable API。
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageBreak,
    PageTemplate,
    Paragraph,
    Preformatted,
    Spacer,
    Table,
    TableStyle,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 字体注册（进程内幂等）
# ---------------------------------------------------------------------------
_CJK_FONT_NAME = "STSong-Light"
_FONT_REGISTERED = False


def _ensure_cjk_font() -> str:
    """幂等注册 STSong-Light CID 字体。返回可用字体名。"""

    global _FONT_REGISTERED
    if not _FONT_REGISTERED:
        pdfmetrics.registerFont(UnicodeCIDFont(_CJK_FONT_NAME))
        _FONT_REGISTERED = True
    return _CJK_FONT_NAME


# ---------------------------------------------------------------------------
# 样式定义
# ---------------------------------------------------------------------------
def _build_styles() -> Dict[str, ParagraphStyle]:
    font = _ensure_cjk_font()
    base = getSampleStyleSheet()

    return {
        # 封面
        "cover_title": ParagraphStyle(
            "CoverTitle",
            parent=base["Title"],
            fontName=font,
            fontSize=22,
            leading=30,
            alignment=TA_CENTER,
            spaceAfter=10,
        ),
        "cover_subtitle": ParagraphStyle(
            "CoverSubtitle",
            parent=base["Normal"],
            fontName=font,
            fontSize=13,
            leading=20,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#333333"),
            spaceAfter=4,
        ),
        "cover_meta": ParagraphStyle(
            "CoverMeta",
            parent=base["Normal"],
            fontName=font,
            fontSize=10.5,
            leading=16,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#555555"),
        ),
        # 章节
        "h1": ParagraphStyle(
            "H1",
            parent=base["Heading1"],
            fontName=font,
            fontSize=16,
            leading=22,
            textColor=colors.HexColor("#0f4c81"),
            spaceBefore=12,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "H2",
            parent=base["Heading2"],
            fontName=font,
            fontSize=13,
            leading=18,
            textColor=colors.HexColor("#1e6091"),
            spaceBefore=8,
            spaceAfter=4,
        ),
        "h3": ParagraphStyle(
            "H3",
            parent=base["Heading3"],
            fontName=font,
            fontSize=11.5,
            leading=16,
            textColor=colors.HexColor("#333333"),
            spaceBefore=4,
            spaceAfter=2,
        ),
        # 正文
        "body": ParagraphStyle(
            "Body",
            parent=base["Normal"],
            fontName=font,
            fontSize=10.5,
            leading=16,
            alignment=TA_LEFT,
            spaceAfter=4,
        ),
        "body_muted": ParagraphStyle(
            "BodyMuted",
            parent=base["Normal"],
            fontName=font,
            fontSize=10,
            leading=15,
            textColor=colors.HexColor("#666666"),
            spaceAfter=2,
        ),
        "code": ParagraphStyle(
            "Code",
            parent=base["Code"],
            fontName="Courier",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#333333"),
        ),
        # 项目符号列表
        "bullet": ParagraphStyle(
            "Bullet",
            parent=base["Normal"],
            fontName=font,
            fontSize=10.5,
            leading=15,
            leftIndent=14,
            bulletIndent=4,
            spaceAfter=2,
        ),
    }


# ---------------------------------------------------------------------------
# 文本工具
# ---------------------------------------------------------------------------
def _esc(text: Any) -> str:
    """转义 reportlab Paragraph 会解析的 HTML 尖括号 / & 符号。"""

    if text is None:
        return ""
    s = str(text)
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_esc(text), style)


def _bullet_p(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_esc(text), style, bulletText="•")


def _clean_multiline(text: Any) -> str:
    """把多行文本按段落分开，各段之间用 <br/>；同段内的换行也用 <br/>。"""

    if not text:
        return ""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not s:
        return ""
    # 保留原有换行，仅转义 HTML
    return _esc(s).replace("\n", "<br/>")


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


# ---------------------------------------------------------------------------
# 分区构建
# ---------------------------------------------------------------------------
_NARRATIVE_LABELS = {
    "history": "病史（history）",
    "lab": "检验（lab）",
    "exam": "检查（exam）",
    "imaging": "影像（imaging）",
}


# ---------------------------------------------------------------------------
# 医生编辑段落提取（决策 2026-07-18）
# ---------------------------------------------------------------------------
# 前端右栏保存时，把用户改后的诊断/治疗方案拼成：
#     ### 【诊断】
#     <医生修订后的诊断纯文本>
#
#     ### 【治疗方案】
#     <医生修订后的治疗方案纯文本>
#
# 存进 reports.report_md（PUT /api/diagnosis/report/{case_id}）。
# 但结构化 diagnoses_json 保持原值不变（避免"纯文本 → 结构化"的脆弱反解析）。
#
# PDF 二/三章原逻辑读 diagnoses[] 结构化 → 医生改动看不到。
# 修复策略：若 report_md 包含这两段标记 → 优先渲染医生版；否则退回结构化。
_DOC_EDIT_DIAG_RE = re.compile(
    r'###[ \t]*【\s*诊断\s*】[ \t]*\n(.*?)(?=\n###[ \t]*【|\Z)',
    re.DOTALL,
)
_DOC_EDIT_TREAT_RE = re.compile(
    r'###[ \t]*【\s*治疗方案\s*】[ \t]*\n(.*?)(?=\n###[ \t]*【|\Z)',
    re.DOTALL,
)


def _extract_doctor_edited(
    report_md: Any,
) -> Tuple[Optional[str], Optional[str]]:
    """从 report_md 里抽出医生手改过的【诊断】/【治疗方案】两段。

    Returns
    -------
    (diag_txt, treat_txt)
        任一段未匹配则对应位置返回 ``None``；空字符串（段头存在但正文空）返回 ``None``。
    """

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


def _render_edited_paragraphs(
    story: List[Any],
    styles: Dict[str, ParagraphStyle],
    text: str,
) -> None:
    """把医生编辑后的纯文本按空行拆段落，各段内换行转 <br/>。
    通用兜底渲染，无 pattern 感知。用于普通段落文本。"""

    body_style = styles["body"]
    for para in re.split(r'\n\s*\n', text.strip()):
        para = para.strip()
        if not para:
            continue
        story.append(Paragraph(_clean_multiline(para), body_style))


# ---------------------------------------------------------------------------
# 医生编辑后的诊断/治疗方案：智能识别 pattern 转多样式渲染（2026-07-18）
# 老师反馈：编辑后 PDF 只用单一 body 字体，扁平不美观；未编辑时的结构化
# 渲染有"诊断 1: XXX [优先级: 1]" + 「支持证据」小灰色副文本 → 编辑后
# 也应保留相同的视觉层级。
# ---------------------------------------------------------------------------

# 【P1】急性前间壁心肌梗死　·　cardiovascular
# 组 1 = 优先级数字（可选） 组 2 = 后半段（诊断名 + 可选 · 分类）
_DIAG_HEADER_RE = re.compile(
    r'^\s*【\s*P?(\d+)?\s*】\s*(.+?)\s*$'
)
# 依据：xxx；yyy
_DIAG_EVIDENCE_RE = re.compile(
    r'^\s*(?:依据|证据|支持证据|支撑证据)\s*[:：]\s*(.+?)\s*$'
)
# 【待确认项】/【系统提示】等（非诊断头，通常独立成行、无正文跟随）
_SUBHEAD_RE = re.compile(
    r'^\s*【\s*(?:待确认项|待确认|系统提示|重要提示|注意|警告|不确定项|不确定性声明)\s*】\s*$'
)


def _render_edited_diagnosis_lines(
    story: List[Any],
    styles: Dict[str, ParagraphStyle],
    text: str,
) -> None:
    """医生编辑后的"诊断"段智能渲染。

    识别以下 pattern：
      - 【Pn】XXX · YYY   → h2 蓝色加粗，重编号为"诊断 N: XXX [优先级: n]"
      - 依据：xxx       → body_muted 小灰色前缀"支持证据："
      - 【待确认项】等   → h3 小节头
      - 其他            → body 常规文本
    未匹配 pattern 时降级为 body（保证任何自由文本都能渲染）。
    """

    diag_idx = 0
    buffer: List[str] = []  # 缓存连续的 body 行

    def flush_body() -> None:
        # 把 buffer 里的连续行合成一段 Paragraph，用 <br/> 保留换行
        if not buffer:
            return
        merged = "<br/>".join(_esc(l.strip()) for l in buffer if l.strip())
        if merged:
            story.append(Paragraph(merged, styles["body"]))
        buffer.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_body()
            continue

        # 【待确认项】等副标题（先探这个，避免被诊断头正则误吃）
        if _SUBHEAD_RE.match(line):
            flush_body()
            story.append(Paragraph(
                f"<b>{_esc(line.strip())}</b>", styles["h3"]
            ))
            continue

        # 【Pn】诊断名 (· 分类)?
        m = _DIAG_HEADER_RE.match(line)
        if m:
            flush_body()
            diag_idx += 1
            prio = m.group(1)
            rest = (m.group(2) or "").strip()
            # 拆掉"　·　cardiovascular"这类分类后缀（可留可去；这里去掉减少噪音）
            name_only = re.sub(r'\s*[·・]\s*\S+\s*$', '', rest).strip() or rest
            prio_txt = f" [优先级：{prio}]" if prio else ""
            header = f"诊断 {diag_idx}：{name_only}{prio_txt}".strip()
            story.append(Paragraph(f"<b>{_esc(header)}</b>", styles["h2"]))
            continue

        # 依据：xxx
        m = _DIAG_EVIDENCE_RE.match(line)
        if m:
            flush_body()
            content = m.group(1).strip()
            if content:
                story.append(Paragraph(
                    f"支持证据：{_esc(content)}", styles["body_muted"]
                ))
            continue

        # 其他行 buffer 起来（可能是医生自由输入的备注）
        buffer.append(line)

    flush_body()


# · 当前状态评估：xxx   /  · 建议补充检查：  /  · 需警惕的并发症：xxx /  · 初步治疗建议：
# 前缀"· "可选，后跟固定子章节名
_TREAT_SUBSECTION_RE = re.compile(
    r'^\s*[·・-]?\s*(当前状态评估|状态评估|现状评估|建议补充检查|建议检查|'
    r'需警惕的并发症|并发症风险|警惕并发症|初步治疗建议|治疗建议|治疗方案|'
    r'综合建议|随访|转诊建议)\s*[:：]\s*(.*?)\s*$'
)
# 缩进的项目符号:    - aaa   或      · aaa
_TREAT_BULLET_RE = re.compile(r'^\s{2,}[-·・]\s+(.+?)\s*$')


def _render_edited_treatment_lines(
    story: List[Any],
    styles: Dict[str, ParagraphStyle],
    text: str,
) -> None:
    """医生编辑后的"治疗方案"段智能渲染。

    识别以下 pattern：
      - 【Pn】XXX          → h2 蓝色加粗，重编号为"诊断 N: XXX"
      - · 当前状态评估: X  → h3 小节头（后接行内 X 时同时输出为 body）
      - · 建议补充检查:    → h3 空标签，后续缩进 `- xxx` 行渲染为 bullet
      - 缩进的 `- xxx`     → 项目符号
      - 其他               → body 常规文本
    """

    diag_idx = 0
    buffer: List[str] = []

    def flush_body() -> None:
        if not buffer:
            return
        merged = "<br/>".join(_esc(l.strip()) for l in buffer if l.strip())
        if merged:
            story.append(Paragraph(merged, styles["body"]))
        buffer.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_body()
            continue

        # 【Pn】诊断头（治疗方案栏每条诊断也带头）
        m = _DIAG_HEADER_RE.match(line)
        if m and not _TREAT_SUBSECTION_RE.match(line):
            flush_body()
            diag_idx += 1
            rest = (m.group(2) or "").strip()
            name_only = re.sub(r'\s*[·・]\s*\S+\s*$', '', rest).strip() or rest
            header = f"诊断 {diag_idx}：{name_only}".strip()
            story.append(Paragraph(f"<b>{_esc(header)}</b>", styles["h2"]))
            continue

        # 治疗方案 4 个子章节
        m = _TREAT_SUBSECTION_RE.match(line)
        if m:
            flush_body()
            label = m.group(1).strip()
            inline_content = (m.group(2) or "").strip()
            story.append(Paragraph(
                f"<b>{_esc(label)}</b>", styles["h3"]
            ))
            if inline_content:
                # "· 当前状态评估：xxx" 内联式：xxx 作为一段 body
                story.append(Paragraph(_esc(inline_content), styles["body"]))
            continue

        # 缩进 `- xxx` 项目符号
        m = _TREAT_BULLET_RE.match(line)
        if m:
            flush_body()
            item = m.group(1).strip()
            story.append(_bullet_p(item, styles["bullet"]))
            continue

        # 其他 → body
        buffer.append(line)

    flush_body()


def _build_cover(
    styles: Dict[str, ParagraphStyle],
    report: Dict[str, Any],
    case_meta: Dict[str, Any],
) -> List[Any]:
    story: List[Any] = []
    qn = case_meta.get("question_no") or case_meta.get("case_id") or "-"
    title = case_meta.get("case_title") or f"病例 {case_meta.get('case_id', '-')}"
    # 2026-07-18 老师反馈：首页去掉"主诉"行；此变量不再使用

    story.append(Spacer(1, 3 * cm))
    story.append(_p("临床辅助诊断报告", styles["cover_title"]))
    story.append(Spacer(1, 6 * mm))
    story.append(_p(f"病例：{title}", styles["cover_subtitle"]))
    if qn and str(qn) != str(case_meta.get("case_id") or ""):
        # 可选外部编号（若与 case_id 不同才展示）
        story.append(_p(f"报告编号：{qn}", styles["cover_subtitle"]))
    story.append(Spacer(1, 12 * mm))

    meta_rows: List[List[str]] = [
        ["病例编号", str(case_meta.get("case_id", "-") or "-")],
        ["生成时间", _pretty_datetime(report.get("generated_at")) or "-"],
        ["运行耗时", _fmt_duration_ms(report.get("duration_ms"))],
        [
            "反思迭代",
            f"scribe={report.get('scribe_iterations', 0)} / critique={report.get('critique_iterations', 0)}",
        ],
        ["降级层级", f"{report.get('fallback_level', '-')} (max: {report.get('fallback_level_max', '-')})"],
    ]

    # 用表格布局元信息
    tbl_data = [
        [_p(f"<b>{_esc(k)}</b>", styles["cover_meta"]), _p(v, styles["cover_meta"])]
        for k, v in meta_rows
    ]
    tbl = Table(tbl_data, colWidths=[3.2 * cm, 12 * cm])
    tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#dddddd")),
            ]
        )
    )
    story.append(tbl)
    story.append(PageBreak())
    return story


def _build_narrative(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    story: List[Any] = [_p("一、分源摘要", styles["h1"])]
    narr = report.get("per_source_narrative") or {}
    if not isinstance(narr, dict) or not narr:
        story.append(_p("（无分源摘要，可能是流程未完整执行）", styles["body_muted"]))
        return story

    for k in ("history", "lab", "exam", "imaging"):
        text = narr.get(k) or ""
        story.append(_p(_NARRATIVE_LABELS.get(k, k), styles["h2"]))
        if str(text).strip():
            story.append(Paragraph(_clean_multiline(text), styles["body"]))
        else:
            story.append(_p("（本类型来源无摘要）", styles["body_muted"]))
    # 其它非标准 key
    extras = {k: v for k, v in narr.items() if k not in _NARRATIVE_LABELS}
    if extras:
        story.append(_p("其它来源", styles["h2"]))
        for k, v in extras.items():
            story.append(_p(f"[{k}]", styles["h3"]))
            story.append(Paragraph(_clean_multiline(v), styles["body"]))
    return story


def _build_diagnoses(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    # 优先使用医生手改过的诊断（存在 report_md 的 "### 【诊断】" 段里）
    diag_edited, _ = _extract_doctor_edited(report.get("report_md"))
    if diag_edited:
        story: List[Any] = [_p("二、最终诊断", styles["h1"])]
        _render_edited_diagnosis_lines(story, styles, diag_edited)
        return story

    story = [_p("二、最终诊断", styles["h1"])]
    diags = report.get("diagnoses") or []
    if not diags:
        story.append(_p("（未产出结构化诊断）", styles["body_muted"]))
        return story

    for idx, d in enumerate(diags, start=1):
        if not isinstance(d, dict):
            continue
        name = d.get("name") or d.get("id") or f"诊断 #{idx}"
        pri = d.get("priority") or d.get("category") or ""
        pri_txt = f"[优先级：{pri}]" if pri else ""
        header = f"诊断 {idx}：{_esc(name)} {_esc(pri_txt)}".strip()
        story.append(Paragraph(f"<b>{header}</b>", styles["h2"]))

        # 支持证据
        ev = d.get("evidence") or []
        if isinstance(ev, list) and ev:
            ev_line = "、".join(str(x) for x in ev)
            story.append(_p(f"支持证据：{ev_line}", styles["body_muted"]))
        elif d.get("evidence_ids"):
            ev_line = "、".join(str(x) for x in d.get("evidence_ids"))
            story.append(_p(f"支持证据：{ev_line}", styles["body_muted"]))

        # 简述 / 备注（有些格式会带 description / rationale）
        for k in ("description", "rationale", "note"):
            v = d.get(k)
            if v:
                story.append(_p(str(v), styles["body"]))
    return story


def _build_treatment_plans(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    # 优先使用医生手改过的治疗方案（存在 report_md 的 "### 【治疗方案】" 段里）
    _, treat_edited = _extract_doctor_edited(report.get("report_md"))
    if treat_edited:
        story: List[Any] = [_p("三、治疗方案", styles["h1"])]
        _render_edited_treatment_lines(story, styles, treat_edited)
        return story

    story = [_p("三、治疗方案", styles["h1"])]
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
        story.append(Paragraph(f"<b>诊断 {idx}：{_esc(name)}</b>", styles["h2"]))

        _append_plan_subblock(
            story, styles, "现状评估", plan.get("status_eval")
        )
        _append_plan_subblock(
            story, styles, "建议检查", plan.get("recommended_checks")
        )
        _append_plan_subblock(
            story, styles, "并发症风险", plan.get("complication_risks")
        )
        _append_plan_subblock(
            story, styles, "治疗建议", plan.get("treatment")
        )
        # 兼容旧字段
        for legacy_k, legacy_label in (
            ("plan", "综合建议"),
            ("followup", "随访"),
        ):
            if plan.get(legacy_k):
                _append_plan_subblock(
                    story, styles, legacy_label, plan.get(legacy_k)
                )

    if plans_found == 0:
        story.append(_p("（未产出结构化治疗方案）", styles["body_muted"]))
    return story


def _append_plan_subblock(
    story: List[Any],
    styles: Dict[str, ParagraphStyle],
    label: str,
    value: Any,
) -> None:
    if not value:
        return
    story.append(_p(label, styles["h3"]))
    if isinstance(value, str):
        story.append(Paragraph(_clean_multiline(value), styles["body"]))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                # 尝试 name + detail
                head = item.get("name") or item.get("title") or ""
                detail_parts: List[str] = []
                for k in ("dosage", "route", "frequency", "duration", "detail", "note", "description"):
                    v = item.get(k)
                    if v:
                        detail_parts.append(f"{k}={v}")
                line = head + (" - " + "; ".join(detail_parts) if detail_parts else "")
                story.append(_bullet_p(line or str(item), styles["bullet"]))
            else:
                story.append(_bullet_p(str(item), styles["bullet"]))
    else:
        story.append(Paragraph(_clean_multiline(value), styles["body"]))


# RAG 引用章节：只列真正的指南证据 (MedRAS/UltraRAG，前缀 mr_ / ur_)。
# 跳过 DICOM/ECG 类伪证据（前缀 img_ / ecg_）—— 那些是"影像信息"，
# 不属于指南引用。老师反馈 2026-07-18：只写指南名字即可。
_GUIDELINE_ID_PREFIXES = ("mr_", "ur_")
# 常见的干扰性 title 前缀（数据源自带），需要主动剥离：
#   "转"、"转载："、"转载:"、"[转载]"、"【转载】"、"转贴："、"转自："
_TITLE_STRIP_PREFIXES = (
    "转载：", "转载:", "转贴：", "转贴:", "转自：", "转自:",
    "[转载]", "【转载】", "【转】", "[转]",
    "转 ", "转·", "转 · ",
)


def _clean_guideline_title(raw_title: str) -> str:
    """剥离常见"转/转载"类前缀 + 首尾空白。空/占位符统一返回 ''。"""

    s = (raw_title or "").strip()
    if not s or s in ("-", "unknown", "MedRAS", "UltraRAG"):
        return ""
    # 反复剥离，最多 3 次，防止叠加前缀
    for _ in range(3):
        changed = False
        for pfx in _TITLE_STRIP_PREFIXES:
            if s.startswith(pfx):
                s = s[len(pfx):].strip()
                changed = True
                break
        if not changed:
            break
    # 若仅剩单字符"转"，也去掉
    while s.startswith("转") and len(s) > 1 and s[1] in ("·", ":", "：", " ", "，"):
        s = s[1:].lstrip("·:： ，").strip()
    return s


def _build_rag_citations(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    story: List[Any] = [_p("四、RAG 引用", styles["h1"])]

    ev_list = report.get("rag_evidence") or []
    # 只挑真指南（mr_ / ur_ 前缀 evidence_id）；DICOM/ECG 影像信息跳过
    guideline_titles: List[str] = []
    seen_titles: set = set()
    for ev in ev_list:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("evidence_id") or ev.get("id") or "")
        if not eid.startswith(_GUIDELINE_ID_PREFIXES):
            continue  # 影像/ECG 类伪证据，跳过
        title = _clean_guideline_title(
            str(ev.get("title") or ev.get("source_title") or "")
        )
        if not title:
            continue
        if title in seen_titles:
            continue  # 同一指南多次命中只列一次
        seen_titles.add(title)
        guideline_titles.append(title)

    if not guideline_titles:
        story.append(_p("（本次生成未引用指南证据）", styles["body_muted"]))
        return story

    for i, title in enumerate(guideline_titles, start=1):
        story.append(_p(f"{i}. {title}", styles["body"]))
    return story


def _build_uncertainties(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    story: List[Any] = [_p("五、不确定项与系统警告", styles["h1"])]

    uncertainties = report.get("uncertainties") or []
    warnings = report.get("warnings") or []

    if not uncertainties and not warnings and not report.get("error_message"):
        story.append(_p("（无待确认项与警告）", styles["body_muted"]))
        return story

    if uncertainties:
        story.append(_p("待确认项 (uncertainties)", styles["h2"]))
        for it in uncertainties:
            story.append(_bullet_p(str(it), styles["bullet"]))
    if warnings:
        story.append(_p("系统警告 (warnings)", styles["h2"]))
        for w in warnings:
            story.append(_bullet_p(str(w), styles["bullet"]))
    if report.get("error_message"):
        story.append(_p("错误信息 (error_message)", styles["h2"]))
        story.append(Paragraph(_clean_multiline(report["error_message"]), styles["body"]))
    return story


# 会议 2026-07-15 敲定的 9 段序（与 core/state.DIAGNOSIS_SECTION_TITLES 一致）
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


def _build_appendix(
    styles: Dict[str, ParagraphStyle], report: Dict[str, Any]
) -> List[Any]:
    story: List[Any] = [PageBreak(), _p("附录 A：结构化 SOAP 报告", styles["h1"])]

    sections = report.get("sections_md") or {}
    if isinstance(sections, dict) and sections:
        for title in _APPENDIX_ORDER:
            body = sections.get(title, "")
            story.append(_p(title, styles["h2"]))
            if body and str(body).strip():
                story.append(Paragraph(_clean_multiline(body), styles["body"]))
            else:
                story.append(_p("（本段无内容）", styles["body_muted"]))
        # 其他非标准 section
        extra_keys = [k for k in sections.keys() if k not in _APPENDIX_ORDER]
        if extra_keys:
            story.append(_p("附加段落", styles["h2"]))
            for k in extra_keys:
                story.append(_p(str(k), styles["h3"]))
                story.append(Paragraph(_clean_multiline(sections.get(k)), styles["body"]))
        return story

    # 退回到 report_md 整体
    md = report.get("report_md") or ""
    if md:
        story.append(_p("（未拆解 9 段，展示整体 report_md）", styles["body_muted"]))
        # Preformatted 用等宽字体不支持中文；这里改用 body style 保留换行。
        story.append(Paragraph(_clean_multiline(md), styles["body"]))
    else:
        story.append(_p("（无附录内容）", styles["body_muted"]))
    return story


# ---------------------------------------------------------------------------
# 页码 / 页眉
# ---------------------------------------------------------------------------
def _add_page_decorations(canvas, doc, header_text: str) -> None:
    canvas.saveState()
    canvas.setFont(_CJK_FONT_NAME, 8.5)
    canvas.setFillColor(colors.HexColor("#888888"))
    # 页眉
    canvas.drawString(1.5 * cm, A4[1] - 1.0 * cm, header_text)
    canvas.line(
        1.5 * cm, A4[1] - 1.1 * cm, A4[0] - 1.5 * cm, A4[1] - 1.1 * cm
    )
    # 页脚
    canvas.drawRightString(
        A4[0] - 1.5 * cm, 1.2 * cm, f"第 {doc.page} 页"
    )
    canvas.drawString(1.5 * cm, 1.2 * cm, "med-mas · 辅助诊断报告 · 仅供临床参考")
    canvas.restoreState()


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def build_case_answer_pdf(
    report_dict: Dict[str, Any],
    case_meta: Dict[str, Any],
    *,
    include_rag: Optional[bool] = None,
) -> bytes:
    """把单个病例的 report + 元信息渲染为 PDF 字节。

    Parameters
    ----------
    report_dict:
        通常是 :meth:`ReportRecord.to_dict()` 返回的 dict。
    case_meta:
        ``{case_id, case_title, chief_complaint?, question_no?}``；
        ``question_no`` 仅作可选外部报告编号。
    include_rag:
        是否包含「RAG 引用」章；``None`` 时跟随 ``RAG_ENABLED``。

    Returns
    -------
    bytes
        PDF 二进制内容。
    """

    styles = _build_styles()

    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.6 * cm,
        title=f"辅助诊断报告 {case_meta.get('case_id', '')}",
        author="med-mas",
    )

    header_text = (
        f"med-mas 辅助诊断报告 · case {case_meta.get('case_id', '-')}"
    )

    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        id="body_frame",
    )
    tmpl = PageTemplate(
        id="main",
        frames=[frame],
        onPage=lambda c, d: _add_page_decorations(c, d, header_text),
    )
    doc.addPageTemplates([tmpl])

    from backend.utils.report_document import build_case_report_blocks

    story: List[Any] = _blocks_to_story(
        build_case_report_blocks(
            report_dict, case_meta, include_rag=include_rag,
        ),
        styles,
    )

    try:
        doc.build(story)
    except Exception:
        logger.exception(
            "pdf_exporter build failed",
            extra={
                "case_id": case_meta.get("case_id"),
                "question_no": case_meta.get("question_no"),
            },
        )
        raise

    return buf.getvalue()


def _blocks_to_story(
    blocks: Sequence[Any],
    styles: Dict[str, ParagraphStyle],
) -> List[Any]:
    """把 :mod:`report_document` 的 DocBlock 渲成 reportlab flowables。

    封面 ``title``/``subtitle``/元信息保留医院风样式；正文与 MD 同源文本。
    """

    story: List[Any] = []
    in_cover = True
    for b in blocks:
        kind = getattr(b, "kind", "")
        text = getattr(b, "text", "") or ""

        if kind == "pagebreak":
            story.append(PageBreak())
            in_cover = False
            continue
        if kind == "title":
            story.append(Spacer(1, 3 * cm))
            story.append(_p(text, styles["cover_title"]))
            story.append(Spacer(1, 6 * mm))
            continue
        if kind == "subtitle":
            story.append(_p(text, styles["cover_subtitle"]))
            continue
        if kind == "h1":
            in_cover = False
            story.append(_p(text, styles["h1"]))
            continue
        if kind == "h2":
            in_cover = False
            story.append(Paragraph(f"<b>{_esc(text)}</b>", styles["h2"]))
            continue
        if kind == "h3":
            in_cover = False
            story.append(Paragraph(f"<b>{_esc(text)}</b>", styles["h3"]))
            continue
        if kind == "bullet":
            in_cover = False
            story.append(_bullet_p(text, styles["bullet"]))
            continue
        if kind == "muted":
            in_cover = False
            story.append(_p(text, styles["body_muted"]))
            continue
        if kind in ("body", "pre", "meta"):
            if in_cover:
                story.append(_p(text, styles["cover_meta"]))
            else:
                story.append(Paragraph(_clean_multiline(text), styles["body"]))
            continue
    return story


# ---------------------------------------------------------------------------
# 多病例合并 PDF（批量导出同一组病例时使用）
# ---------------------------------------------------------------------------
def _build_question_cover(
    styles: Dict[str, ParagraphStyle],
    question_meta: Dict[str, Any],
    per_case_metas: List[Dict[str, Any]],
) -> List[Any]:
    """多病例封面：报告编号 / 标题 / 病例数 / 病例清单。"""

    story: List[Any] = []
    qn = question_meta.get("question_no", "-")
    qt = question_meta.get("question_title") or "批量诊断报告"

    story.append(Spacer(1, 3 * cm))
    story.append(_p("临床辅助诊断报告（多病例）", styles["cover_title"]))
    story.append(Spacer(1, 6 * mm))
    story.append(_p(f"报告编号：{qn}", styles["cover_subtitle"]))
    story.append(_p(f"标题：{qt}", styles["cover_subtitle"]))
    story.append(_p(f"共 {len(per_case_metas)} 个病例", styles["cover_subtitle"]))
    story.append(Spacer(1, 10 * mm))

    meta_rows: List[List[str]] = [
        ["报告编号", str(qn)],
        ["生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
        ["病例数量", str(len(per_case_metas))],
    ]
    tbl_data = [
        [_p(f"<b>{_esc(k)}</b>", styles["cover_meta"]), _p(v, styles["cover_meta"])]
        for k, v in meta_rows
    ]
    tbl = Table(tbl_data, colWidths=[3.2 * cm, 12 * cm])
    tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#dddddd")),
            ]
        )
    )
    story.append(tbl)

    # 病例清单
    story.append(Spacer(1, 8 * mm))
    story.append(_p("病例清单", styles["h2"]))
    idx_rows: List[List[Any]] = [
        [
            _p("<b>#</b>", styles["body"]),
            _p("<b>case_id</b>", styles["body"]),
            _p("<b>标题</b>", styles["body"]),
            _p("<b>主诉</b>", styles["body"]),
        ]
    ]
    for i, m in enumerate(per_case_metas, start=1):
        idx_rows.append(
            [
                _p(str(i), styles["body"]),
                _p(str(m.get("case_id", "-") or "-"), styles["body"]),
                _p(str(m.get("case_title", "-") or "-"), styles["body"]),
                _p(str(m.get("chief_complaint", "-") or "-"), styles["body"]),
            ]
        )
    idx_tbl = Table(
        idx_rows,
        colWidths=[0.8 * cm, 4.6 * cm, 5.8 * cm, 5.4 * cm],
        repeatRows=1,
    )
    idx_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef4fa")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(idx_tbl)
    story.append(PageBreak())
    return story


def build_multi_case_answer_pdf(
    per_case: List[Dict[str, Any]],
    question_meta: Dict[str, Any],
) -> bytes:
    """把**多个病例**的 report 合并成一份 PDF（批量导出）。

    Parameters
    ----------
    per_case:
        列表，每项 ``{"report": ReportRecord.to_dict(), "meta": case_meta}``。
        顺序即渲染顺序。
    question_meta:
        ``{question_no, question_title?}``——批次级元信息，用于封面和页眉。

    Returns
    -------
    bytes
        单份合并 PDF 二进制。

    Raises
    ------
    ValueError
        ``per_case`` 为空。
    """

    if not per_case:
        raise ValueError("build_multi_case_answer_pdf: per_case 不能为空")

    # 单 case 场景直接复用 build_case_answer_pdf（保持行为一致）
    if len(per_case) == 1:
        entry = per_case[0]
        merged_meta = {
            **entry["meta"],
            "question_no": question_meta.get("question_no")
            or entry["meta"].get("question_no"),
        }
        return build_case_answer_pdf(entry["report"], merged_meta)

    styles = _build_styles()
    qn = question_meta.get("question_no", "-")

    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.6 * cm,
        title=f"辅助诊断报告 {qn} (N={len(per_case)})",
        author="med-mas",
    )

    header_text = (
        f"med-mas 辅助诊断报告 · 报告编号 {qn} · "
        f"共 {len(per_case)} 病例"
    )

    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        id="body_frame",
    )
    tmpl = PageTemplate(
        id="main",
        frames=[frame],
        onPage=lambda c, d: _add_page_decorations(c, d, header_text),
    )
    doc.addPageTemplates([tmpl])

    per_case_metas = [dict(entry["meta"]) for entry in per_case]
    for m in per_case_metas:
        m.setdefault("question_no", qn)

    story: List[Any] = []

    # ① 批次封面
    story += _build_question_cover(styles, question_meta, per_case_metas)

    # ② 逐个病例：小封面 + 5 章 + 附录
    for i, entry in enumerate(per_case, start=1):
        report = entry["report"]
        meta = per_case_metas[i - 1]

        # 病例分隔标题
        story.append(_p(
            f"病例 {i} / {len(per_case)} — {meta.get('case_id', '-')}",
            styles["h1"],
        ))
        # 病例元信息小表
        sub_meta_rows: List[List[str]] = [
            ["case_id", str(meta.get("case_id", "-") or "-")],
            ["标题", str(meta.get("case_title", "-") or "-")],
            ["主诉", str(meta.get("chief_complaint", "-") or "-")],
            ["生成时间", _pretty_datetime(report.get("generated_at")) or "-"],
            ["运行耗时", _fmt_duration_ms(report.get("duration_ms"))],
        ]
        sub_tbl = Table(
            [
                [_p(f"<b>{_esc(k)}</b>", styles["cover_meta"]),
                 _p(v, styles["cover_meta"])]
                for k, v in sub_meta_rows
            ],
            colWidths=[3.2 * cm, 13 * cm],
        )
        sub_tbl.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#eeeeee")),
            ])
        )
        story.append(sub_tbl)
        story.append(Spacer(1, 4 * mm))

        # 病例正文（与单例 PDF / MD 同源 DocBlock，不含封面）
        from backend.utils.report_document import build_case_report_blocks
        story += _blocks_to_story(
            build_case_report_blocks(
                report, meta, include_cover=False,
            ),
            styles,
        )

        # 每例之间分页（最后一例后不再插入空白页）
        if i < len(per_case):
            story.append(PageBreak())

    try:
        doc.build(story)
    except Exception:
        logger.exception(
            "pdf_exporter multi build failed",
            extra={
                "question_no": qn,
                "case_count": len(per_case),
                "case_ids": [m.get("case_id") for m in per_case_metas],
            },
        )
        raise

    return buf.getvalue()


__all__ = ["build_case_answer_pdf", "build_multi_case_answer_pdf"]
