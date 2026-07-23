"""tests.test_source_narrative — 报告白名单 + LLM 结果归类组装。"""

from __future__ import annotations

from pathlib import Path

from backend.core.state import RawDataBundle
from backend.parsers import dicom_parser, ecg_parser, hl7_xml_parser
from backend.parsers.source_narrative import (
    FALLBACK_LABEL,
    assemble_per_source_narrative,
    build_report_catalog,
    format_catalog_for_prompt,
)


def _load_fa001_bundle(sample_patient_dir: Path) -> RawDataBundle:
    xmls = []
    for d in sample_patient_dir.iterdir():
        if d.is_dir() and any(k in d.name for k in ("文书", "检查报告", "检验报告")):
            xmls.extend(hl7_xml_parser.parse_directory(d))

    ecgs = ecg_parser.parse_directory(sample_patient_dir / "医学影像" / "心电原始波形")
    dcms = dicom_parser.parse_directory(sample_patient_dir / "医学影像")

    return RawDataBundle(
        patient_id=sample_patient_dir.name,
        xml_documents=xmls,
        dicom_series=dcms,
        ecg_records=ecgs,
    )


def test_report_catalog_from_filenames(sample_patient_dir: Path):
    catalog = build_report_catalog(_load_fa001_bundle(sample_patient_dir))
    assert "尿液检验" in catalog["lab"]
    assert "生化检验" in catalog["lab"]
    assert "血常规" in catalog["lab"]
    assert "心电图" in catalog["exam"]
    assert "超声检查" in catalog["exam"]
    assert "X光检查" in catalog["exam"]
    assert "超声" in catalog["imaging"] or "X光" in catalog["imaging"]
    assert "主诉" in catalog["history"]
    assert "补充病史" in catalog["history"]

    block = format_catalog_for_prompt(catalog)
    assert "白名单" in block
    assert "生化检验" in block


def test_assemble_history_fields_only():
    llm = {
        "history": (
            "主诉：胸痛1月余\n"
            "现病史：急性心梗后支架植入\n"
            "过敏史：无\n"  # → 并入补充病史
            "体格检查：未见明显异常\n"  # → 检查结果
            "乱七八糟字段：不应单独成行"  # → 补充病史
        ),
        "lab": "",
        "exam": "",
        "imaging": "",
    }
    out = assemble_per_source_narrative(llm, {"lab": [], "exam": [], "imaging": []})
    lines = out["history"].split("\n")
    labels = [ln.split("：", 1)[0] for ln in lines]
    assert labels[0] == "主诉"
    assert "现病史" in labels
    assert "补充病史" in labels
    assert "检查结果" in labels
    assert "过敏史" not in labels
    assert "乱七八糟字段" not in labels


def test_assemble_maps_unknown_report_to_其他():
    catalog = {
        "lab": ["尿液检验", "生化检验"],
        "exam": ["心电图", "X光检查"],
        "imaging": ["超声", "X光"],
    }
    llm = {
        "history": "主诉：胸痛",
        "lab": (
            "生化检验：谷丙转氨酶 84 IU/L 升高\n"
            "肝功能：这项不应作为独立标签\n"  # 不在白名单 → 其他
            "尿液检验：尿蛋白+-升高"
        ),
        "exam": "心电图：窦性心律；ST-T改变",
        "imaging": "",
    }
    out = assemble_per_source_narrative(llm, catalog)
    lab_labels = [ln.split("：", 1)[0] for ln in out["lab"].split("\n") if "：" in ln]
    assert "生化检验" in lab_labels
    assert "尿液检验" in lab_labels
    assert "肝功能" not in lab_labels
    assert FALLBACK_LABEL in lab_labels
    assert "谷丙转氨酶" in out["lab"]
    assert "不应作为独立标签" in out["lab"]  # 内容保留在「其他」


def test_assemble_empty_llm_narrative():
    out = assemble_per_source_narrative({}, {"lab": ["血常规"]})
    assert out["history"] == "本次未提供"
    assert out["lab"] == "本次未提供"


def test_assemble_accepts_dict_form_history():
    llm = {
        "history": {"主诉": "胸痛1月余", "现病史": "支架术后"},
        "lab": {"生化检验": "ALT 升高"},
    }
    out = assemble_per_source_narrative(
        llm,
        {"lab": ["生化检验"], "exam": [], "imaging": []},
    )
    assert "主诉：胸痛1月余" in out["history"]
    assert out["lab"].startswith("生化检验：")
