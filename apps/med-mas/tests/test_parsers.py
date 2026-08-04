"""tests.test_parsers

对 3 个 parser 用真实样本数据做冒烟验证。若 data 目录不存在则跳过。

**完整信息读取契约**：本文件确保 hl7_xml_parser 抽出以下所有临床关键
信息，任何一项失败都意味着 parser 有回归。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest

from backend.parsers import dicom_parser, ecg_parser, hl7_xml_parser


# ---------------------------------------------------------------------------
# 通用 helper
# ---------------------------------------------------------------------------
def _sample_admit_xml(root: Path) -> Path:
    return root / "文书资料" / "110000_01_01_0001_入院记录_0001.xml"


def _sample_lab_biochem_xml(root: Path) -> Path:
    """生化 0004 = 心肌酶三项（cTnI/MYO/NT-proBNP）"""

    return root / "检验报告" / "110000_01_01_0001_生化检验_0004.xml"


def _sample_lab_urine_xml(root: Path) -> Path:
    return root / "检验报告" / "110000_01_01_0001_尿液检验_0001.xml"


def _sample_x_ray_xml(root: Path) -> Path:
    return root / "检查报告" / "110000_01_01_0001_X光检查_90662312.xml"


def _sample_ultrasound_xml(root: Path) -> Path:
    return root / "检查报告" / "110000_01_01_0001_超声检查_90662311.xml"


def _sample_ecg_report_xml(root: Path) -> Path:
    """有内容的心电图报告（另一个是空报告）"""

    return root / "检查报告" / "110000_01_01_0001_心电图_90662326.xml"


def _find_lab_by_item_code(doc, item_code: str) -> Dict[str, Any]:
    for sec in doc.parsed.get("sections") or []:
        for e in sec.get("entries") or []:
            if e.get("kind") == "organizer" and e.get("class_code") == "CLUSTER":
                f = e.get("flattened") or {}
                if f.get("item_code") == item_code:
                    return f
    return {}


def _find_entry_by_display(doc, display: str) -> Dict[str, Any]:
    for sec in doc.parsed.get("sections") or []:
        for e in sec.get("entries") or []:
            if e.get("code_display") == display:
                return e
    return {}


def _find_battery(doc) -> Dict[str, Any]:
    for sec in doc.parsed.get("sections") or []:
        for e in sec.get("entries") or []:
            if e.get("kind") == "organizer" and e.get("class_code") == "BATTERY":
                return e
    return {}


# ---------------------------------------------------------------------------
# 现有冒烟测试
# ---------------------------------------------------------------------------
def test_hl7_parse_all_xml_docs(sample_patient_dir: Path):
    doc_dirs = [
        p for p in sample_patient_dir.iterdir()
        if p.is_dir() and any(
            k in p.name for k in ("文书", "检查报告", "检验报告", "文书资料")
        )
    ]
    assert doc_dirs, "找不到任何 XML 文书目录"

    total = 0
    for d in doc_dirs:
        docs = hl7_xml_parser.parse_directory(d)
        for doc in docs:
            assert doc.doc_type
            assert doc.parsed["sections"] is not None
            total += 1
    assert total > 0


def test_dicom_group_series(sample_patient_dir: Path):
    imaging_dir = sample_patient_dir / "医学影像"
    if not imaging_dir.exists():
        pytest.skip("no imaging dir")
    series = dicom_parser.parse_directory(imaging_dir)
    assert series, "没有解析出任何 series"
    modalities = {s.modality for s in series}
    assert modalities.intersection({"CR", "US", "CT", "MR"})
    for s in series:
        assert isinstance(s.meta.get("instance_count"), int)


def test_ecg_parses_aecg_xml(sample_patient_dir: Path):
    candidates = list(sample_patient_dir.rglob("*.xml"))
    ecg_candidates = [
        p for p in candidates
        if any(k in str(p) for k in ("心电原始", "aECG"))
    ]
    if not ecg_candidates:
        pytest.skip("no ECG xml found")

    recs = [ecg_parser.parse_file(p) for p in ecg_candidates[:2]]
    recs = [r for r in recs if r is not None]
    assert recs, "aECG XML 应该被解析出"
    for r in recs:
        assert r.sampling_rate_hz or r.lead_count


def test_hl7_parse_bytes_and_hash_id():
    content = b"<?xml version='1.0'?><root><child/></root>"
    doc = hl7_xml_parser.parse_bytes(content, source_hint="ram")
    assert doc.doc_id.startswith("doc:")


def test_dicom_invalid_file_returns_none(tmp_path: Path):
    p = tmp_path / "junk.dcm"
    p.write_bytes(b"not a dicom")
    assert dicom_parser.parse_file(p) is None


# ---------------------------------------------------------------------------
# 新增：完整 CDA 结构覆盖测试
# ---------------------------------------------------------------------------
def test_hl7_extract_value_all_xsi_types(sample_patient_dir: Path):
    """入院记录里覆盖了 ST/PQ/BL 三种类型；生化 CLUSTER 里含 REAL/CD。"""

    admit = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    lab = hl7_xml_parser.parse_file(_sample_lab_biochem_xml(sample_patient_dir))

    # ST 类型：主诉
    e = _find_entry_by_display(admit, "主诉")
    assert e.get("value_type") == "ST"
    assert "胸痛" in (e.get("value") or "")

    # PQ 类型：体温
    e = _find_entry_by_display(admit, "体温（℃）")
    assert e.get("value_type") == "PQ"
    assert e.get("value") == "36.2"
    assert e.get("unit") == "℃"

    # BL 类型：一般健康状况标志
    e = _find_entry_by_display(admit, "一般健康状况标志")
    assert e.get("value_type") == "BL"
    assert e.get("value") is False, "BL 应转成 Python bool"
    assert e.get("related"), "BL 下应有 entryRelationship 嵌套的疾病史"

    # REAL 类型（在 CLUSTER 内部）：cTnI 化验值
    cTnI = _find_lab_by_item_code(lab, "cTnI")
    assert cTnI, "cTnI 化验必须被抽出"
    # value 是从 REAL 类型抽的（值为 "0.004"）
    assert cTnI["value"] == "0.004"
    assert cTnI["unit"] == "ng/mL"


def test_hl7_blood_pressure_battery_flattens(sample_patient_dir: Path):
    """血压 BATTERY organizer 必须能合并成 '129/81 mmHg'。"""

    admit = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    bp = _find_battery(admit)
    assert bp, "血压 organizer 必须被识别"
    assert bp.get("class_code") == "BATTERY"
    assert bp.get("cardinal_value") == "129/81 mmHg"
    named = bp.get("named_values") or {}
    assert "收缩压" in named
    assert "舒张压" in named


def test_hl7_lab_cluster_captures_all_lab_values(sample_patient_dir: Path):
    """化验 CLUSTER：核心心肌酶三项 + 血凝几项都应完整抽出。"""

    lab_biochem = hl7_xml_parser.parse_file(_sample_lab_biochem_xml(sample_patient_dir))
    # 心肌酶三项
    for item, expected_val, expected_unit in [
        ("cTnI", "0.004", "ng/mL"),
        ("MYO", "11.400", "ng/mL"),
        ("NT-proBNP", "117.00", "pg/ml"),
    ]:
        f = _find_lab_by_item_code(lab_biochem, item)
        assert f, f"{item} 必须被抽出"
        assert f["value"] == expected_val, f"{item} value 错误: {f.get('value')!r}"
        assert f["unit"] == expected_unit
        assert f["specimen"] == "血清"

    # 尿液
    urine = hl7_xml_parser.parse_file(_sample_lab_urine_xml(sample_patient_dir))
    urine_lab_count = 0
    for sec in urine.parsed.get("sections") or []:
        for e in sec.get("entries") or []:
            if e.get("kind") == "organizer" and e.get("class_code") == "CLUSTER":
                urine_lab_count += 1
    assert urine_lab_count >= 20, f"尿液化验应至少 20 项，实际 {urine_lab_count}"

    # 尿蛋白 PRO 应存在
    pro = _find_lab_by_item_code(urine, "PRO")
    assert pro, "尿蛋白 PRO 必须被抽出"


def test_hl7_patient_demographics_extracted(sample_patient_dir: Path):
    """患者基本信息（性别/年龄/民族/婚姻/职业）必须完整抽出。"""

    doc = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    p = doc.parsed.get("patient") or {}
    assert p.get("inpatient_no") == "110000_01_01_0001"
    assert p.get("gender") == "男"
    age = p.get("age") or {}
    assert age.get("value") == 39
    assert age.get("unit") == "岁"
    assert p.get("marital") == "已婚"
    assert p.get("ethnic") == "汉族"
    assert p.get("occupation") == "国家公务员"


def test_hl7_encounter_department_extracted(sample_patient_dir: Path):
    """就诊科室（"冠心病一病区"）必须抽出 —— 关键诊断线索。"""

    doc = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    enc = doc.parsed.get("encounter") or {}
    assert "冠心病" in (enc.get("department") or ""), \
        f"科室应含 '冠心病'，实际 {enc.get('department')!r}"
    assert enc.get("admission_time") == "20250120085152"
    assert enc.get("bed_no") == "+05"


def test_hl7_authenticators_categorized(sample_patient_dir: Path):
    """4 位不同 role 的签名都应被识别。"""

    doc = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    auths = doc.parsed.get("authenticators") or []
    assert len(auths) >= 4
    roles = {a.get("role") for a in auths}
    # 至少这几种典型 role 中出现 3 种以上
    expected = {"审核医师", "接诊医师", "住院医师", "主治医师"}
    assert len(roles.intersection(expected)) >= 3, f"实际角色: {roles}"


def test_hl7_entryRelationship_recursion(sample_patient_dir: Path):
    """既往史里的 BL observation 应递归抽出内嵌 ST。"""

    doc = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    e = _find_entry_by_display(doc, "一般健康状况标志")
    related = e.get("related") or []
    # entryRelationship 里嵌套的疾病史
    assert related, "一般健康状况标志下应有 entryRelationship 嵌套"
    disease_hist = next(
        (r for r in related if r.get("code_display") == "疾病史（含外伤）"),
        None,
    )
    assert disease_hist is not None
    assert disease_hist.get("value_type") == "ST"


def test_hl7_present_illness_cdata_intact(sample_patient_dir: Path):
    """现病史 CDATA 长文本应完整保留（含 LAD/D1/LCX/PDA 关键内容）。"""

    doc = hl7_xml_parser.parse_file(_sample_admit_xml(sample_patient_dir))
    e = _find_entry_by_display(doc, "现病史")
    val = e.get("value") or ""
    assert len(val) > 300, "现病史 CDATA 应有长文本"
    for kw in ["LAD", "D1", "LCX", "PDA", "胸痛", "支架"]:
        assert kw in val, f"现病史缺少关键词 {kw!r}"


def test_hl7_imaging_conclusion_extracted(sample_patient_dir: Path):
    """X光/超声/心电报告的文字结论必须被抽出。"""

    x_ray = hl7_xml_parser.parse_file(_sample_x_ray_xml(sample_patient_dir))
    us = hl7_xml_parser.parse_file(_sample_ultrasound_xml(sample_patient_dir))
    ecg = hl7_xml_parser.parse_file(_sample_ecg_report_xml(sample_patient_dir))

    x_ray_obj = _find_entry_by_display(x_ray, "检查报告结果-客观所见")
    assert "心胸比" in (x_ray_obj.get("value") or "")

    us_sub = _find_entry_by_display(us, "检查报告结果-主观提示")
    assert "节段性室壁运动异常" in (us_sub.get("value") or "")

    ecg_obj = _find_entry_by_display(ecg, "检查报告结果-客观所见")
    assert "窦性心律" in (ecg_obj.get("value") or "")
    assert "ST-T改变" in (ecg_obj.get("value") or "")


def test_hl7_procedure_kind_recognized(sample_patient_dir: Path):
    """检查报告里的 procedure entry 应被识别为 kind=procedure。"""

    x_ray = hl7_xml_parser.parse_file(_sample_x_ray_xml(sample_patient_dir))
    procs: List[Dict[str, Any]] = []
    for sec in x_ray.parsed.get("sections") or []:
        for e in sec.get("entries") or []:
            if e.get("kind") == "procedure":
                procs.append(e)
    assert procs, "至少应识别一个 procedure entry"
    # 应有 related 展开
    assert any(p.get("related") for p in procs)


def test_specialist_raw_summary_covers_all_key_info(sample_patient_dir: Path):
    """端到端：raw_summary 必须包含 22 项关键临床信息（无遗漏契约）。"""

    from backend.agents.specialist_agent import _build_raw_summary
    from backend.core.state import RawDataBundle

    xmls: List = []
    for d in sample_patient_dir.iterdir():
        if d.is_dir() and any(k in d.name for k in ("文书", "检查报告", "检验报告")):
            xmls.extend(hl7_xml_parser.parse_directory(d))

    ecgs = ecg_parser.parse_directory(sample_patient_dir / "医学影像" / "心电原始波形")
    dcms = dicom_parser.parse_directory(sample_patient_dir / "医学影像")

    bundle = RawDataBundle(
        patient_id="110000_01_01_0001",
        xml_documents=xmls, dicom_series=dcms, ecg_records=ecgs,
    )
    summary = _build_raw_summary(bundle)

    assert 1000 < len(summary) < 24000, f"summary 长度异常: {len(summary)}"

    required_keywords = [
        # 患者与就诊上下文
        "冠心病一病区", "39岁", "男",
        # 主诉与现病史
        "胸痛", "LAD近中段狭窄", "PDA", "D1", "LCX",
        # 生命体征
        "129/81 mmHg", "36.2",
        # 化验（关键：cTnI 正常 → LLM 应据此判断急性期已过）
        "cTnI", "MYO", "NT-proBNP", "APTT", "0.004",
        # 尿检异常项
        "PRO", "RBC", "WBC",
        # 影像结论
        "心胸比", "两肺纹理", "节段性室壁运动异常", "左房增大",
        # 心电结论
        "窦性心律", "ST-T改变",
    ]
    missing = [kw for kw in required_keywords if kw not in summary]
    assert not missing, f"raw_summary 缺失关键信息: {missing}"
