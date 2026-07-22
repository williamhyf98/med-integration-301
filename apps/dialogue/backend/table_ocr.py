"""表格电子化（OCR）纯逻辑模块。

设计原则：本模块只做「提示词 + 解析模型输出 + 标准化表格 + 导出」，
不直接依赖 vLLM / torch / PIL。真正调用多模态模型的逻辑留在 serve_vllm.py，
这样本模块可独立 py_compile / 单元测试，且与后端推理实现解耦。

标准表格结构（贯穿前后端）：
    {
        "title":   str,                # 表格标题（可空）
        "columns": List[str],          # 表头
        "rows":    List[List[str]],    # 每行单元格，长度已与 columns 对齐
    }
"""

import csv
import io
import json
import re
from typing import Any, Dict, List, Optional, Tuple


# ---------- 提示词 ----------
OCR_TABLE_SYSTEM_PROMPT = (
    "你是一个严谨的表格电子化（OCR）引擎。你的唯一任务是把用户提供的表格图片"
    "逐格转写为结构化数据。要求：\n"
    "1. 只转写图片中真实存在的内容，绝对不要编造、不要补全、不要推测缺失值。\n"
    "2. 单元格内若为空，请输出空字符串\"\"。\n"
    "3. 合并单元格：把合并区域的文字填入其覆盖的每一个单元格（保持行列对齐）。\n"
    "4. 保留数字、单位、符号原样，不要做四舍五入或单位换算。\n"
    "5. 不要输出任何解释、说明或额外文字。"
)

OCR_TABLE_USER_PROMPT = (
    "请把这张图片中的表格完整转写，并严格按以下 JSON 格式输出（用 ```json 代码块包裹）：\n"
    "```json\n"
    "{\n"
    '  "title": "表格标题，没有就留空字符串",\n'
    '  "columns": ["列名1", "列名2", "..."],\n'
    '  "rows": [\n'
    '    ["单元格", "单元格", "..."],\n'
    '    ["单元格", "单元格", "..."]\n'
    "  ]\n"
    "}\n"
    "```\n"
    "注意：rows 中每一行的元素个数必须与 columns 个数一致；"
    "无表头时 columns 可用 [\"列1\", \"列2\", ...] 占位。只输出 JSON，不要输出别的内容。"
)


def build_ocr_messages(image_data_urls: List[str]) -> List[Dict[str, Any]]:
    """构造调用多模态模型的 messages（OpenAI 兼容格式）。"""
    user_parts: List[Dict[str, Any]] = []
    for url in image_data_urls:
        if url:
            user_parts.append({"type": "image_url", "image_url": {"url": url}})
    user_parts.append({"type": "text", "text": OCR_TABLE_USER_PROMPT})
    return [
        {"role": "system", "content": OCR_TABLE_SYSTEM_PROMPT},
        {"role": "user", "content": user_parts},
    ]


# ---------- 解析模型输出 ----------
def _strip_think(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*?<\s*/\s*think\s*>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*think\s*>[\s\S]*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\s*/?\s*think\s*>", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _extract_json_blocks(text: str) -> List[str]:
    """提取候选 JSON 字符串：优先 ```json fenced，其次裸 {...} / [...]。"""
    blocks: List[str] = []
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE):
        body = m.group(1).strip()
        if body:
            blocks.append(body)
    # 裸的最外层对象/数组（贪婪到最后一个闭合符号）
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if 0 <= start < end:
            blocks.append(text[start : end + 1].strip())
    return blocks


def _coerce_table_obj(obj: Any) -> Optional[Tuple[str, List[str], List[List[str]]]]:
    """把解析出的 JSON 对象归一化为 (title, columns, rows)。失败返回 None。"""
    title = ""
    columns: List[str] = []
    rows: List[List[str]] = []

    if isinstance(obj, dict):
        title = str(obj.get("title") or "").strip()
        cols = obj.get("columns") or obj.get("headers") or obj.get("header")
        data = obj.get("rows")
        if data is None:
            data = obj.get("data")

        if isinstance(cols, list):
            columns = [str(c) for c in cols]

        if isinstance(data, list):
            if data and isinstance(data[0], dict):
                # list[dict]：列名取并集（保持首次出现顺序）
                if not columns:
                    seen: List[str] = []
                    for d in data:
                        for k in d.keys():
                            if str(k) not in seen:
                                seen.append(str(k))
                    columns = seen
                for d in data:
                    rows.append([_cell(d.get(c, "")) for c in columns])
            else:
                for r in data:
                    if isinstance(r, list):
                        rows.append([_cell(x) for x in r])
                    else:
                        rows.append([_cell(r)])
        elif data is None and isinstance(cols, list):
            rows = []
        else:
            return None

    elif isinstance(obj, list):
        if obj and isinstance(obj[0], dict):
            seen2: List[str] = []
            for d in obj:
                for k in d.keys():
                    if str(k) not in seen2:
                        seen2.append(str(k))
            columns = seen2
            for d in obj:
                rows.append([_cell(d.get(c, "")) for c in columns])
        else:
            for r in obj:
                if isinstance(r, list):
                    rows.append([_cell(x) for x in r])
                else:
                    rows.append([_cell(r)])
    else:
        return None

    return title, columns, rows


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _parse_markdown_table(text: str) -> Optional[Tuple[List[str], List[List[str]]]]:
    """解析 GFM 风格的 Markdown 表格。"""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    table_lines = [ln for ln in lines if ln.count("|") >= 2]
    if len(table_lines) < 2:
        return None

    def split_row(line: str) -> List[str]:
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    sep_idx = -1
    for i, ln in enumerate(table_lines):
        cells = split_row(ln)
        if cells and all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c):
            sep_idx = i
            break
    if sep_idx <= 0:
        return None

    columns = split_row(table_lines[sep_idx - 1])
    rows: List[List[str]] = []
    for ln in table_lines[sep_idx + 1:]:
        rows.append(split_row(ln))
    return columns, rows


def _parse_html_table(text: str) -> Optional[Tuple[List[str], List[List[str]]]]:
    """轻量解析 HTML <table>（不引入 bs4）。"""
    if "<table" not in text.lower():
        return None
    tr_blocks = re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", text, flags=re.IGNORECASE)
    if not tr_blocks:
        return None
    grid: List[List[str]] = []
    header: List[str] = []
    for i, tr in enumerate(tr_blocks):
        cells = re.findall(r"<t[hd][^>]*>([\s\S]*?)</t[hd]>", tr, flags=re.IGNORECASE)
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in cells]
        is_header = bool(re.search(r"<th", tr, flags=re.IGNORECASE))
        if i == 0 and is_header and not header:
            header = cells
        else:
            grid.append(cells)
    if not header and grid:
        header = grid.pop(0)
    return header, grid


def normalize_table(columns: List[str], rows: List[List[str]]) -> Tuple[List[str], List[List[str]]]:
    """对齐列数：补齐空单元格，列名不足时用「列N」占位。"""
    width = len(columns)
    for r in rows:
        width = max(width, len(r))
    cols = list(columns)
    while len(cols) < width:
        cols.append(f"列{len(cols) + 1}")
    norm_rows: List[List[str]] = []
    for r in rows:
        rr = list(r) + [""] * (width - len(r))
        norm_rows.append(rr[:width])
    return cols, norm_rows


def parse_table_from_model_output(text: str) -> Dict[str, Any]:
    """把模型原始输出解析为标准表格。返回包含 columns/rows/title/format/warnings。"""
    warnings: List[str] = []
    cleaned = _strip_think(text or "")
    if not cleaned:
        return {"title": "", "columns": [], "rows": [], "format": "empty",
                "warnings": ["模型未返回任何内容"], "raw_text": text or ""}

    # 1) JSON
    for block in _extract_json_blocks(cleaned):
        try:
            obj = json.loads(block)
        except Exception:
            continue
        coerced = _coerce_table_obj(obj)
        if coerced is not None:
            title, columns, rows = coerced
            if columns or rows:
                cols, norm = normalize_table(columns, rows)
                return {"title": title, "columns": cols, "rows": norm,
                        "format": "json", "warnings": warnings, "raw_text": text or ""}

    # 2) Markdown
    md = _parse_markdown_table(cleaned)
    if md is not None:
        columns, rows = md
        cols, norm = normalize_table(columns, rows)
        warnings.append("未解析到 JSON，已回退按 Markdown 表格解析")
        return {"title": "", "columns": cols, "rows": norm,
                "format": "markdown", "warnings": warnings, "raw_text": text or ""}

    # 3) HTML
    html = _parse_html_table(cleaned)
    if html is not None:
        columns, rows = html
        cols, norm = normalize_table(columns, rows)
        warnings.append("未解析到 JSON，已回退按 HTML 表格解析")
        return {"title": "", "columns": cols, "rows": norm,
                "format": "html", "warnings": warnings, "raw_text": text or ""}

    # 4) 兜底：无法解析为表格
    warnings.append("无法解析为表格结构，请人工检查原始输出后手动录入")
    return {"title": "", "columns": ["原始输出"], "rows": [[cleaned]],
            "format": "raw", "warnings": warnings, "raw_text": text or ""}


# ---------- 导出 ----------
def table_to_csv(columns: List[str], rows: List[List[str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if columns:
        writer.writerow(columns)
    for r in rows:
        writer.writerow(r)
    return buf.getvalue()


def make_default_title(existing_count: int) -> str:
    return f"电子表格 {existing_count + 1}"
