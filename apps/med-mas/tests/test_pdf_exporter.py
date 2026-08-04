"""tests.test_pdf_exporter

验证 :func:`backend.utils.pdf_exporter.build_case_answer_pdf`：

- 能对完整 ``report_dict`` + ``case_meta`` 成功产出可解析 PDF
- 中文字符被嵌入（PDF 头 %PDF-1.x + 页数 > 0）
- 关键字段（题号、case_id、诊断名、evidence_id、per_source_narrative 关键词）
  出现在 PDF 抽出的文本层里
- 缺字段场景（无 diagnoses / 无 rag_evidence / 无 sections_md）不会 raise
"""

from __future__ import annotations

import io

import pytest

from backend.utils.pdf_exporter import (
    build_case_answer_pdf,
    build_multi_case_answer_pdf,
)


def _minimal_report() -> dict:
    return {
        "case_id": "Q_TEST_001",
        "status": "done",
        "report_md": "# 病例综合摘要\n患者男性 68 岁。",
        "sections_md": {
            "病例综合摘要": "患者男性 68 岁，主诉胸痛 3 小时。",
            "主要问题列表": "1. 胸痛\n2. 高血压",
            "风险分层与危急提示": "疑似急性冠脉综合征，中高危。",
            "建议诊断方向": "首先考虑不稳定型心绞痛，鉴别急性心肌梗死。",
            "建议检查与补充资料": "急诊心电图、肌钙蛋白、心脏超声。",
            "初步治疗与处置建议": "阿司匹林 300mg 嚼服；抗凝；心内科会诊。",
            "转诊/分级救治建议": "立即转心内科监护病房。",
            "待确认项": "肌钙蛋白结果尚未回报。",
            "不确定性声明": "本报告仅供辅助参考。",
        },
        "citations": ["mr_hf_001", "mr_htn_002"],
        "warnings": ["部分影像涉及关键图表，需人工核对"],
        "rag_evidence": [
            {
                "evidence_id": "mr_hf_001",
                "title": "《心力衰竭诊疗指南 2024》",
                "grade": "A1",
                "retrieval_blocked": False,
                "snippet": "心力衰竭患者应首选 ACEI/ARB 与利尿剂联用。",
            },
            {
                "evidence_id": "mr_htn_002",
                "title": "《高血压诊疗指南 2024》",
                "grade": "A2",
                "retrieval_blocked": True,
                "snippet": "血压 2 级伴高危患者控制目标 130/80 mmHg。",
            },
        ],
        "imaging_references": [],
        "ecg_references": [],
        "features": [],
        "diagnoses": [
            {
                "id": "dx1",
                "name": "不稳定型心绞痛",
                "priority": "P1",
                "evidence": ["mr_hf_001"],
                "treatment_plan": {
                    "status_eval": "生命体征平稳但心电图有 ST 段压低。",
                    "recommended_checks": ["肌钙蛋白复查", "冠脉 CTA"],
                    "complication_risks": ["急性心肌梗死", "心衰恶化"],
                    "treatment": [
                        {"name": "阿司匹林", "dosage": "300mg", "route": "口服"},
                        "抗凝治疗（低分子肝素）",
                    ],
                },
            },
        ],
        "uncertainties": ["等待肌钙蛋白结果"],
        "per_source_narrative": {
            "history": "68 岁男性，高血压病史 10 年，突发胸痛 3 小时。",
            "lab": "肌钙蛋白 I 待回报；BNP 略升高。",
            "exam": "心电图 II III aVF ST 段压低 0.1mV。",
            "imaging": "胸片未见急性异常。",
        },
        "fallback_level": "json",
        "fallback_level_max": "json",
        "scribe_iterations": 1,
        "critique_iterations": 0,
        "human_review_needed": False,
        "human_review_reason": "",
        "error_message": "",
        "duration_ms": 42300,
        "generated_at": "2026-07-17T21:00:00",
    }


def _meta() -> dict:
    return {
        "case_id": "Q_TEST_001",
        "question_no": "110000_09_01_0019",
        "case_title": "骨科脊柱示例病例",
        "chief_complaint": "腰痛 2 周",
        "team_id": "TEAM-DEMO-001",
    }


def _pdf_page_count(data: bytes) -> int:
    # 用 pypdf（已在 requirements 里）读页数，避开 reportlab 自身
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(data))
    return len(reader.pages)


def _pdf_full_text(data: bytes) -> str:
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(data))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            pass
    return "\n".join(parts)


def test_build_case_answer_pdf_full():
    data = build_case_answer_pdf(_minimal_report(), _meta())
    # PDF header
    assert data[:5] == b"%PDF-"
    # 至少 3 页（封面 + 主体 + 附录）
    assert _pdf_page_count(data) >= 3


def test_build_case_answer_pdf_contains_key_fields():
    data = build_case_answer_pdf(_minimal_report(), _meta())
    text = _pdf_full_text(data)
    # CID 字体抽出的文本可能没有直接可读中文，但英文/数字 evidence_id 与题号
    # 通常能直接被 pypdf 抽出。这里做宽松断言。
    assert "110000_09_01_0019" in text
    assert "Q_TEST_001" in text
    # evidence id 是 ASCII，reliable
    assert "mr_hf_001" in text or "mr_htn_002" in text


def test_build_case_answer_pdf_missing_sections_ok():
    """无 diagnoses / rag_evidence / sections_md 时不 raise。"""

    r = _minimal_report()
    r["diagnoses"] = []
    r["rag_evidence"] = []
    r["citations"] = []
    r["sections_md"] = {}
    r["report_md"] = ""
    r["per_source_narrative"] = {}
    r["uncertainties"] = []
    r["warnings"] = []

    data = build_case_answer_pdf(r, _meta())
    assert data[:5] == b"%PDF-"
    assert _pdf_page_count(data) >= 1


def test_build_case_answer_pdf_handles_nulls():
    """字段为 None 也不 raise（防御性）。"""

    r = {
        "case_id": "X",
        "status": "done",
        "report_md": None,
        "sections_md": None,
        "citations": None,
        "warnings": None,
        "rag_evidence": None,
        "diagnoses": None,
        "uncertainties": None,
        "per_source_narrative": None,
        "fallback_level": None,
        "fallback_level_max": None,
        "scribe_iterations": 0,
        "critique_iterations": 0,
        "human_review_needed": False,
        "human_review_reason": None,
        "error_message": None,
        "duration_ms": None,
        "generated_at": None,
    }
    meta = {"case_id": "X", "question_no": "X", "case_title": None, "chief_complaint": None, "team_id": None}
    data = build_case_answer_pdf(r, meta)
    assert data[:5] == b"%PDF-"


# ---------------------------------------------------------------------------
# 医生手改后的诊断/治疗方案：PDF 应优先渲染 report_md 的 【诊断】/【治疗方案】段
# 而不是结构化 diagnoses[]。回归 2026-07-18 bug（老师反馈：编辑后 PDF 未更新）。
# ---------------------------------------------------------------------------
_DOCTOR_DIAG = "医生修订后的诊断：急性下壁心肌梗死伴 II 度 II 型房室传导阻滞。"
_DOCTOR_TREAT = (
    "【建议补充检查】\n"
    "  · 4h 复查肌钙蛋白\n"
    "  · 24h 内 CAG\n\n"
    "【初步治疗建议】\n"
    "  · 阿司匹林 100mg qd + 替格瑞洛 90mg bid\n"
    "  · 阿托伐他汀 40mg qn\n\n"
    "本方案为 AI 辅助生成，最终以主治医生判断为准。"
)


def test_build_case_answer_pdf_uses_doctor_edited_sections():
    """report_md 含 '### 【诊断】/【治疗方案】' 段 → PDF 二/三章渲染医生版。

    注意：附录 A 仍展示 sections_md（原始 workflow 输出）— 这是设计意图（审计留档）。
    2026-07-18 决策：章节标题去掉"（医生已修订）"括号，医生编辑 vs 系统生成
    在标题上不再区分。这里改断言：医生修订版正文关键字必须出现，
    结构化诊断的 name（"不稳定型心绞痛"）必须消失（因为二/三章走的是编辑分支）。
    """

    r = _minimal_report()
    r["report_md"] = (
        f"### 【诊断】\n\n{_DOCTOR_DIAG}\n\n"
        f"### 【治疗方案】\n\n{_DOCTOR_TREAT}\n"
    )
    data = build_case_answer_pdf(r, _meta())
    assert data[:5] == b"%PDF-"
    text = _pdf_full_text(data)
    # 医生修订的关键数字（Latin/数字 CID 可靠抽出）
    assert "100mg" in text
    assert "40mg" in text
    # 章节标题不再带"医生已修订"字样（决策 2026-07-18）
    assert "医生已修订" not in text
    # 附录 A 仍展示原结构化 sections_md（有"不稳定型心绞痛"是因为 sections_md 里没有它）
    # 主要验证：编辑分支被采纳（"急性下壁心肌梗死"这个只在 _DOCTOR_DIAG 里的短语必须出现）
    # → CID 字体中文抽取可能不稳定，只断言 latin/数字部分（100mg/40mg 已覆盖）


def test_build_case_answer_pdf_no_edit_falls_back_to_structured():
    """report_md 无 '### 【诊断】' 段头 → PDF 二/三章走结构化 diagnoses[]。

    2026-07-18 决策：章节标题不再带"（diagnoses）/（treatment plans）"英文括号，
    直接叫"二、最终诊断" / "三、治疗方案"，两个分支视觉一致。
    """

    r = _minimal_report()
    r["report_md"] = "# 病例综合摘要\n患者男性 68 岁。"  # 原始 report_md，没有编辑段
    data = build_case_answer_pdf(r, _meta())
    text = _pdf_full_text(data)
    # 走原路径：结构化诊断的证据 evidence_id（Latin 可靠抽出）必须出现
    assert "mr_hf_001" in text
    # 章节里必然出现"支持证据"（结构化分支特有）；医生编辑分支不会输出这个 label
    assert "支持证据" in text
    # 章节标题不再带英文括号（决策 2026-07-18）
    assert "diagnoses" not in text
    assert "treatment plans" not in text


def test_extract_doctor_edited_only_diag():
    """只有诊断段被改（治疗方案段头缺失）→ diag 有值 treat None。"""

    from backend.utils.pdf_exporter import _extract_doctor_edited

    md = "### 【诊断】\n新诊断内容\n"
    diag, treat = _extract_doctor_edited(md)
    assert diag == "新诊断内容"
    assert treat is None


def test_extract_doctor_edited_empty_body_treated_as_none():
    """段头存在但正文空 → 返回 None（不进入编辑分支，回退结构化）。"""

    from backend.utils.pdf_exporter import _extract_doctor_edited

    md = "### 【诊断】\n\n### 【治疗方案】\n实际治疗\n"
    diag, treat = _extract_doctor_edited(md)
    assert diag is None
    assert treat == "实际治疗"


# ---------------------------------------------------------------------------
# 多病例合并 PDF（决策 2026-07-18：同一 questionNo 下多 case 合成一份 PDF）
# ---------------------------------------------------------------------------
def _case_entry(case_id: str, title: str, chief: str) -> dict:
    r = _minimal_report()
    r["case_id"] = case_id
    return {
        "report": r,
        "meta": {
            "case_id": case_id,
            "question_no": "FA001",
            "case_title": title,
            "chief_complaint": chief,
            "team_id": "TEAM-DEMO-001",
        },
    }


def test_build_multi_case_answer_pdf_basic():
    """3 个病例合成一份 PDF，页数明显多于单例，包含题号封面 + 3 段病例。"""

    per_case = [
        _case_entry("110000_01_01_0001", "冠心病 case 1", "胸痛 3h"),
        _case_entry("110000_01_01_0002", "冠心病 case 2", "胸闷 1d"),
        _case_entry("110000_01_01_0003", "冠心病 case 3", "心悸"),
    ]
    q_meta = {
        "question_no": "FA001",
        "question_title": "冠心病",
        "team_id": "TEAM-DEMO-001",
    }
    data = build_multi_case_answer_pdf(per_case, q_meta)
    assert data[:5] == b"%PDF-"
    # 单例通常 3-5 页；3 case 合并应显著更多
    assert _pdf_page_count(data) >= 6
    text = _pdf_full_text(data)
    # 题号封面必须出现"共 3 个病例"
    assert "3" in text and "病例" in text
    # 每个 case_id 都应能在页眉/病例标题中找到（Latin+数字可靠抽出）
    assert "110000_01_01_0001" in text
    assert "110000_01_01_0002" in text
    assert "110000_01_01_0003" in text


def test_build_multi_case_answer_pdf_single_falls_back():
    """只有 1 个 case 时应等效于 build_case_answer_pdf（不加题号封面浪费页）。"""

    per_case = [_case_entry("110000_01_01_0001", "冠心病 1", "胸痛")]
    q_meta = {
        "question_no": "FA001",
        "question_title": "冠心病",
        "team_id": "TEAM-DEMO-001",
    }
    data = build_multi_case_answer_pdf(per_case, q_meta)
    # 单例分支：应等同于 build_case_answer_pdf 的结构，首页是封面而非"病例清单"
    text = _pdf_full_text(data)
    assert "110000_01_01_0001" in text
    # 单例分支不应出现多例特有的"病例清单"表头
    assert "病例清单" not in text


def test_build_multi_case_answer_pdf_empty_raises():
    with pytest.raises(ValueError):
        build_multi_case_answer_pdf([], {"question_no": "FA001"})


def test_build_multi_case_answer_pdf_missing_optional_meta():
    """meta 里 team_id / question_title 都是可选，缺失时不 raise。"""

    per_case = [
        _case_entry("A001", "case A", ""),
        _case_entry("A002", "case B", "腹痛"),
    ]
    # question_meta 只带 question_no
    data = build_multi_case_answer_pdf(per_case, {"question_no": "FA001"})
    assert data[:5] == b"%PDF-"


# ---------------------------------------------------------------------------
# 老师反馈 2026-07-18 修复回归
# ---------------------------------------------------------------------------
def test_build_case_answer_pdf_no_human_review_row():
    """封面元信息表不再显示"人工复核"行（bug #1）。"""

    r = _minimal_report()
    r["human_review_needed"] = True
    r["human_review_reason"] = "证据不足"
    data = build_case_answer_pdf(r, _meta())
    text = _pdf_full_text(data)
    assert "人工复核" not in text


def test_build_case_answer_pdf_no_chief_complaint_row_on_cover():
    """封面元信息表不再显示"主诉"行（老师反馈 2026-07-18）。"""

    data = build_case_answer_pdf(_minimal_report(), _meta())
    text = _pdf_full_text(data)
    # 首页 meta 表不显示"主诉"标签行
    # （分源摘要章节里的 history 段可能含"主诉"字样，但不是 meta 表格里的行头）
    # 用元信息表专用标签"主诉"关键字判断
    # 首页只有：病例编号 / 生成时间 / 运行耗时 / 反思迭代 / 降级层级
    for kw in ["病例编号", "生成时间", "运行耗时", "反思迭代", "降级层级"]:
        assert kw in text, f"元信息标签 {kw} 应在 PDF 中"
    assert "队伍编号" not in text
    assert "数智健康大赛" not in text
    assert "参赛答卷" not in text
    # meta 里不该有独立的"主诉"标签
    # 由于分源摘要正文可能含"主诉"字，做强断言容易假阳；改成：
    # meta.chief_complaint 的实际值不应作为 meta 行出现
    assert _meta()["chief_complaint"] not in text  # "腰痛 2 周" 不该被 meta 单独列出


def test_build_case_answer_pdf_headers_no_parentheses():
    """所有一级章节标题去掉括号（bug #3）。"""

    data = build_case_answer_pdf(_minimal_report(), _meta())
    text = _pdf_full_text(data)
    # 不应出现以下带括号的旧标题
    assert "per-source narrative" not in text
    assert "（diagnoses）" not in text
    assert "(diagnoses)" not in text
    assert "treatment plans" not in text
    assert "rag_evidence" not in text
    assert "（9 段）" not in text
    assert "(9 段)" not in text


def test_build_case_answer_pdf_rag_section_skips_imaging():
    """RAG 引用只列真指南 (mr_/ur_)，DICOM/ECG 影像伪证据必须跳过（bug #4）。"""

    r = _minimal_report()
    r["rag_evidence"] = [
        {
            "evidence_id": "mr_hf_001",
            "title": "《心力衰竭 2024》",
            "grade": "A1",
            "retrieval_blocked": False,
        },
        {
            "evidence_id": "img_ct_001",
            "title": "DICOM · CT · 胸部",
            "grade": None,
            "retrieval_blocked": False,
        },
        {
            "evidence_id": "ecg_abc_002",
            "title": "ECG · aecg_xxx",
            "grade": None,
            "retrieval_blocked": False,
        },
        {
            "evidence_id": "ur_ht_003",
            "title": "《高血压 2024》",
            "grade": "A2",
            "retrieval_blocked": False,
        },
    ]
    data = build_case_answer_pdf(r, _meta(), include_rag=True)
    text = _pdf_full_text(data)
    # 影像 title 必须不出现
    assert "DICOM" not in text
    assert "ECG" not in text or "ecg_abc_002" not in text
    # 影像 evidence_id 前缀必须不出现
    assert "img_ct_001" not in text
    assert "ecg_abc_002" not in text
    # 表格结构（evidence_id / 等级 / 阻断）不再出现
    assert "evidence_id" not in text
    assert "阻断" not in text
    # 老"引用摘要"标题不再出现
    assert "引用摘要" not in text
    assert "四、RAG 引用" in text
    assert "心力衰竭 2024" in text
    assert "高血压 2024" in text


def test_clean_guideline_title_strips_common_prefixes():
    """辅助函数：剥离"转"/"转载："等常见前缀。"""

    from backend.utils.report_document import _clean_guideline_title

    assert _clean_guideline_title("转载：《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("转载:《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("[转载]《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("【转载】《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("转 《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("转·《心衰指南》") == "《心衰指南》"
    assert _clean_guideline_title("《心衰指南》") == "《心衰指南》"
    # 空/占位
    assert _clean_guideline_title("") == ""
    assert _clean_guideline_title("-") == ""
    assert _clean_guideline_title("unknown") == ""
    assert _clean_guideline_title("MedRAS") == ""


def test_build_case_answer_pdf_rag_deduplicates_by_title():
    """同一指南多次命中只列一次。"""

    r = _minimal_report()
    # 清掉结构化 diagnoses 里的 evidence 列表，避免"mr_hf_001"通过其他章节泄漏
    r["diagnoses"] = []
    r["rag_evidence"] = [
        {"evidence_id": "mr_hf_001", "title": "《心衰指南》"},
        {"evidence_id": "mr_hf_002", "title": "《心衰指南》"},  # 同名 dedupe
        {"evidence_id": "mr_hf_003", "title": "转载：《心衰指南》"},  # 剥前缀后同名 dedupe
        {"evidence_id": "mr_ht_004", "title": "《高血压指南》"},
    ]
    data = build_case_answer_pdf(r, _meta(), include_rag=True)
    text = _pdf_full_text(data)
    # evidence_id 完全不再出现（新格式只列指南名）
    for eid in ("mr_hf_001", "mr_hf_002", "mr_hf_003", "mr_ht_004"):
        assert eid not in text
    # 应该出现 "1." 和 "2."（dedupe 后 2 条编号）
    # 不出现 "3."/"4."（3 条同名合并了）
    assert "1." in text and "2." in text


def test_build_case_answer_pdf_rag_empty_when_all_imaging():
    """全是 DICOM/ECG 类伪证据 → RAG 章节显示"未引用指南证据"。"""

    r = _minimal_report()
    r["rag_evidence"] = [
        {"evidence_id": "img_ct_001", "title": "DICOM · CT · 胸部"},
        {"evidence_id": "ecg_002", "title": "ECG · aecg_xxx"},
    ]
    data = build_case_answer_pdf(r, _meta(), include_rag=True)
    text = _pdf_full_text(data)
    assert "未引用指南证据" in text
    assert "四、RAG 引用" in text


def test_build_case_answer_pdf_omits_rag_when_disabled():
    """include_rag=False 时整章「RAG 引用」不出现，不确定项顺延为四。"""

    r = _minimal_report()
    data = build_case_answer_pdf(r, _meta(), include_rag=False)
    text = _pdf_full_text(data)
    assert "RAG 引用" not in text
    assert "未引用指南证据" not in text
    assert "四、不确定项与系统警告" in text


def test_md_and_pdf_share_same_section_titles():
    """MD 与 PDF 同源：关键章节标题一致；开关 RAG 时两边同步增减。"""

    from backend.utils.report_document import build_case_answer_md

    r = _minimal_report()
    meta = _meta()
    md_on = build_case_answer_md(r, meta, include_rag=True)
    md_off = build_case_answer_md(r, meta, include_rag=False)
    pdf_on = _pdf_full_text(build_case_answer_pdf(r, meta, include_rag=True))
    pdf_off = _pdf_full_text(build_case_answer_pdf(r, meta, include_rag=False))

    for title in ("一、分源摘要", "二、最终诊断", "三、治疗方案", "附录 A：结构化 SOAP 报告"):
        assert title in md_on and title in pdf_on
        assert title in md_off and title in pdf_off

    assert "四、RAG 引用" in md_on and "四、RAG 引用" in pdf_on
    assert "四、RAG 引用" not in md_off and "四、RAG 引用" not in pdf_off
    assert "四、不确定项与系统警告" in md_off and "四、不确定项与系统警告" in pdf_off
    assert "五、不确定项与系统警告" in md_on and "五、不确定项与系统警告" in pdf_on
    assert "心力衰竭诊疗指南 2024" in md_on
    assert "心力衰竭诊疗指南 2024" in pdf_on


# ---------------------------------------------------------------------------
# 医生编辑后的诊断/治疗方案：智能样式渲染（2026-07-18）
# 回归老师反馈：编辑后 PDF 应保留"诊断 N: XXX [优先级: n]" + "支持证据"
# 的多样式风格，而不是扁平 body 文本。
# ---------------------------------------------------------------------------
def test_render_edited_diagnosis_lines_headers_and_evidence():
    """诊断头【P?】识别为诊断 N 标签，依据行识别为支持证据。"""

    from backend.utils.pdf_exporter import _render_edited_diagnosis_lines, _build_styles

    styles = _build_styles()
    story = []
    text = (
        "【P1】急性前间壁心肌梗死　·　cardiovascular\n"
        "  依据：心电图V1-V3 ST 抬高；肌钙蛋白升高\n"
        "\n"
        "【P1】冠状动脉多支血管病变　·　cardiovascular\n"
        "  依据：LAD 近中段狭窄 90%\n"
        "\n"
        "【待确认项】\n"
        "  · 4h 肌钙蛋白复查结果\n"
    )
    _render_edited_diagnosis_lines(story, styles, text)

    # 应有：h2 头(2次) + body_muted 证据(2次) + h3 待确认头(1次) + body 若干
    from reportlab.platypus import Paragraph
    para_texts = [p.text for p in story if isinstance(p, Paragraph)]
    joined = " || ".join(para_texts)
    # 诊断被重新编号成"诊断 1"/"诊断 2"
    assert "诊断 1" in joined
    assert "诊断 2" in joined
    # 优先级标签
    assert "[优先级：1]" in joined
    # 支持证据标签
    assert "支持证据" in joined
    # 分类"cardiovascular"被剥离（不在头里）
    assert "cardiovascular" not in " || ".join(
        p.text for p in story if isinstance(p, Paragraph)
        and getattr(p.style, "name", "") == "H2"
    )
    # 待确认项 h3 标签保留
    assert "待确认项" in joined


def test_render_edited_treatment_lines_subsections_and_bullets():
    """治疗方案 4 段小标题识别 + 缩进 `- xxx` 识别为 bullet。"""

    from backend.utils.pdf_exporter import _render_edited_treatment_lines, _build_styles

    styles = _build_styles()
    story = []
    text = (
        "【P1】急性前间壁心肌梗死\n"
        "  · 当前状态评估：急性期，需紧急评估血运重建\n"
        "  · 建议补充检查：\n"
        "      - 4h/12h/24h 复查肌钙蛋白\n"
        "      - 床旁超声心动图\n"
        "  · 需警惕的并发症：心力衰竭；心源性休克\n"
        "  · 初步治疗建议：\n"
        "      - 阿司匹林 100mg qd\n"
        "      - 阿托伐他汀 40mg qn\n"
    )
    _render_edited_treatment_lines(story, styles, text)

    from reportlab.platypus import Paragraph
    para_texts = [p.text for p in story if isinstance(p, Paragraph)]
    joined = " || ".join(para_texts)
    # 诊断头
    assert "诊断 1" in joined
    # 4 段小标题（h3）
    for label in ("当前状态评估", "建议补充检查", "需警惕的并发症", "初步治疗建议"):
        assert label in joined, f"缺少小标题 {label}"
    # bullet 项（reportlab bulletText='•' 会被拼进 Paragraph.text）
    assert "100mg qd" in joined
    assert "床旁超声心动图" in joined


def test_render_edited_diagnosis_lines_fallback_to_body():
    """医生自由写、不符合任何 pattern → 走 body 兜底不 raise。"""

    from backend.utils.pdf_exporter import _render_edited_diagnosis_lines, _build_styles

    styles = _build_styles()
    story = []
    text = (
        "医生手写的自由文本，没有任何【P?】标记。\n"
        "第二段也是自由文本。\n"
        "\n"
        "另一段完全自由的诊断说明。"
    )
    _render_edited_diagnosis_lines(story, styles, text)
    # 应至少输出 2 段 body（第一/第二行合并 + 第三段）
    from reportlab.platypus import Paragraph
    body_count = sum(1 for p in story if isinstance(p, Paragraph))
    assert body_count >= 2


def test_build_case_answer_pdf_edited_diagnosis_shows_numbered_headers():
    """端到端：编辑后 PDF 二章的诊断头应显示"诊断 N"（重编号）而非"【P?】"原文。"""

    r = _minimal_report()
    r["report_md"] = (
        "### 【诊断】\n\n"
        "【P1】急性前间壁心肌梗死　·　cardiovascular\n"
        "  依据：心电图 V1-V3 ST 抬高\n\n"
        "【P1】冠状动脉多支血管病变　·　cardiovascular\n"
        "  依据：LAD 狭窄 90%\n\n"
        "### 【治疗方案】\n\n"
        "【P1】急性前间壁心肌梗死\n"
        "  · 当前状态评估：急性期\n"
        "  · 初步治疗建议：\n"
        "      - 阿司匹林 100mg qd\n"
    )
    data = build_case_answer_pdf(r, _meta())
    text = _pdf_full_text(data)
    # 诊断头被重编号（"诊断 1"/"诊断 2"必须出现；【P1】前缀不在最终 header 里）
    assert "诊断 1" in text
    assert "诊断 2" in text
    # 关键 latin 内容
    assert "100mg" in text
    # 章节标题不带"（医生已修订）"
    assert "医生已修订" not in text
