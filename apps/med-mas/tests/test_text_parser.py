"""tests.test_text_parser

.txt / .md / .markdown → RawXmlDocument 门面测试。
"""

from __future__ import annotations

from pathlib import Path

import pytest


def test_parse_text_file_utf8(tmp_path):
    from backend.parsers.text_parser import parse_text_file

    p = tmp_path / "note.txt"
    content = "患者主诉：胸痛 3 小时。既往史：高血压 10 年。\n体格检查：心率 92，血压 158/95。"
    p.write_text(content, encoding="utf-8")

    doc = parse_text_file(p)
    assert doc is not None
    assert doc.doc_type == "text"
    assert "note" in doc.parsed["title"]
    entries = doc.parsed["sections"][0]["entries"]
    assert len(entries) >= 1
    assert all(e["kind"] == "observation" for e in entries)
    # 合并所有 entry value 应包含原文关键字
    joined = "".join(str(e.get("value") or "") for e in entries)
    assert "胸痛" in joined
    assert "高血压" in joined


def test_parse_text_file_gbk(tmp_path):
    """GBK 编码文本也应能读出。"""

    from backend.parsers.text_parser import parse_text_file

    p = tmp_path / "gbk.txt"
    p.write_bytes("中文病历 GBK 编码测试。".encode("gbk"))
    doc = parse_text_file(p)
    assert doc is not None
    joined = "".join(str(e.get("value") or "") for e in doc.parsed["sections"][0]["entries"])
    assert "中文病历" in joined


def test_parse_text_file_markdown(tmp_path):
    """Markdown 按标题切段。"""

    from backend.parsers.text_parser import parse_text_file

    p = tmp_path / "case.md"
    p.write_text("""# 患者信息
姓名：张三，男，55 岁

## 主诉
胸痛 3 小时。

## 现病史
患者 3 小时前突发胸骨后疼痛。
""", encoding="utf-8")
    doc = parse_text_file(p)
    assert doc is not None
    entries = doc.parsed["sections"][0]["entries"]
    # 至少 3 段（患者信息 / 主诉 / 现病史）
    assert len(entries) >= 3


def test_parse_text_file_empty(tmp_path):
    from backend.parsers.text_parser import parse_text_file

    p = tmp_path / "empty.txt"
    p.write_text("", encoding="utf-8")
    assert parse_text_file(p) is None


def test_parse_text_file_wrong_suffix(tmp_path):
    from backend.parsers.text_parser import parse_text_file

    p = tmp_path / "not_text.xml"
    p.write_text("<root/>", encoding="utf-8")
    assert parse_text_file(p) is None


def test_convert_text_bundle(tmp_path):
    from backend.parsers.text_parser import convert_text_bundle

    (tmp_path / "a.txt").write_text("患者 A 记录。"*20, encoding="utf-8")
    (tmp_path / "b.md").write_text("# B\n\n患者 B 记录。"*20, encoding="utf-8")
    (tmp_path / "c.markdown").write_text("患者 C 记录。"*20, encoding="utf-8")
    # 干扰：隐藏文件和非 text 后缀不应被抓
    (tmp_path / ".hidden.txt").write_text("hidden", encoding="utf-8")
    (tmp_path / "other.log").write_text("log content", encoding="utf-8")

    docs = convert_text_bundle(tmp_path, patient_id="txt_bundle")
    assert len(docs) == 3
    filenames = [Path(d.source_path).name for d in docs]
    assert "a.txt" in filenames
    assert "b.md" in filenames
    assert "c.markdown" in filenames


def test_convert_text_bundle_nonexistent(tmp_path):
    from backend.parsers.text_parser import convert_text_bundle

    assert convert_text_bundle(tmp_path / "nope", patient_id="ne") == []


def test_classify_dirs_text(tmp_path):
    """_classify_dirs 应把含 .txt 的目录归入 text 分类。"""

    from scripts.run_from_data import _classify_dirs

    (tmp_path / "文书资料").mkdir()
    (tmp_path / "文书资料" / "note.txt").write_text("hi", encoding="utf-8")
    result = _classify_dirs(tmp_path)
    text_dirs = result.get("text", [])
    assert any(d.name == "文书资料" for d in text_dirs)
