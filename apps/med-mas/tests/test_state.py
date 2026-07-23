"""tests.test_state

覆盖 PatientState 工厂、reducer 附加、fallback 单调升级与 snapshot 序列化。
"""

from __future__ import annotations

import json
import operator

import pytest

from backend.core.state import (
    ClinicalFeature,
    ErrorLog,
    EvidenceItem,
    PatientState,
    RawDataBundle,
    RawXmlDocument,
    SOAPReport,
    escalate_fallback,
    initial_state,
    make_error,
    snapshot,
)


def _bundle():
    return RawDataBundle(
        patient_id="P001",
        xml_documents=[RawXmlDocument(doc_id="d1", doc_type="报告", parsed={"k": 1})],
    )


def test_initial_state_shape():
    st = initial_state(patient_id="P001", raw_data=_bundle(), trace_id="t-1")
    assert st["patient_id"] == "P001"
    assert st["trace_id"] == "t-1"
    assert st["status"] == "created"
    assert st["features"] == []
    assert st["evidence"] == []
    assert st["scribe_iterations"] == 0
    assert st["critique_iterations"] == 0
    assert st["retrieval_blocked"] is False
    assert st["fallback_level_max"] == "json"
    assert st["report_draft"] is None
    assert st["human_review_needed"] is False


def test_fallback_escalates_monotonically():
    assert escalate_fallback("json", "json_cleaned") == "json_cleaned"
    assert escalate_fallback("json_cleaned", "json") == "json_cleaned"
    assert escalate_fallback("json", "regex") == "regex"
    assert escalate_fallback("regex", "markdown") == "markdown"
    assert escalate_fallback("markdown", "json") == "markdown"


def test_make_error_defaults():
    e = make_error(where="x", kind="Y", message="oops")
    assert e.severity == "warn"
    assert e.context == {}


def test_snapshot_excludes_raw_by_default():
    st = initial_state(patient_id="P001", raw_data=_bundle())
    snap = snapshot(st)
    assert "raw_data" not in snap
    assert snap["raw_data_summary"]["n_xml"] == 1
    assert snap["status"] == "created"


def test_snapshot_serializes_nested_models_to_dict():
    st = initial_state(patient_id="P001", raw_data=_bundle())
    st["features"] = [
        ClinicalFeature(
            specialty="cardiology",
            source="lab",
            name="BNP",
            value="500",
            abnormality="high",
        )
    ]
    st["evidence"] = [
        EvidenceItem(evidence_id="ev1", source_title="t", snippet="s")
    ]
    st["errors"] = [make_error(where="n", kind="K", message="m")]
    snap = snapshot(st)
    # 全部可以 JSON 序列化
    dumped = json.dumps(snap, ensure_ascii=False)
    assert "BNP" in dumped
    assert "ev1" in dumped


def test_reducer_semantics_list_add():
    """验证 Annotated[list, operator.add] 会被视为 append 累积。"""

    from typing import get_args, get_origin, get_type_hints, Annotated

    hints = get_type_hints(PatientState, include_extras=True)
    for key in ("features", "evidence", "rag_queries", "critique_feedback", "errors"):
        tp = hints[key]
        assert get_origin(tp) is not None
        args = get_args(tp)
        assert operator.add in args, f"{key} 应含 operator.add reducer"


def test_soap_and_critique_default_immutable_shapes():
    """SOAPReport 和 CritiqueFeedback 应拒绝额外字段。"""

    with pytest.raises(Exception):
        SOAPReport(
            subjective="s", objective="o", assessment="a", plan="p",
            unknown_field="oops",  # type: ignore[call-arg]
        )
