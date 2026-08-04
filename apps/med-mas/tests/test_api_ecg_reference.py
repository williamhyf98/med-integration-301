"""tests.test_api_ecg_reference

覆盖 routes._project_state 对 raw_data.ecg_records 的投影：
- 有 ai_findings 时，EcgReferencePayload 应含 finding_id / narrative /
  quantitative / detected_findings / image_paths / lead_count 等
- 无 ai_findings 但有 signal/image 产物时，仍应暴露一条精简 reference
- 完全无 ECG 数据时，ecg_references 应为空列表
- imaging_references 与 ecg_references 相互独立，不串通
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from backend.api.routes import _project_state
from backend.api.schemas import (
    DiagnoseResponse,
    EcgReferencePayload,
    ImagingReferencePayload,
)
from backend.core.state import (
    DicomAiFinding,
    EcgAiFinding,
    EcgImageAsset,
    EcgSignalArtifact,
    PatientState,
    RawDataBundle,
    RawDicomSeries,
    RawEcgRecord,
    initial_state,
)


def _make_state(bundle: RawDataBundle) -> PatientState:
    st = initial_state(patient_id=bundle.patient_id, raw_data=bundle)
    st["status"] = "done"
    return st


# ---------------------------------------------------------------------------
# 有 ai_findings 的完整 ECG 记录
# ---------------------------------------------------------------------------
def test_ecg_reference_populated_from_ai_finding():
    record_id = "ecg:bimodal:demo:00000000"
    finding_id = "ecg_abcdef012345"
    rec = RawEcgRecord(
        record_id=record_id,
        lead_count=12,
        duration_seconds=10.0,
        sampling_rate_hz=500.0,
        summary={"source_kind": "aecg_xml_bimodal"},
        signal_artifact=EcgSignalArtifact(
            num_leads=12,
            samples_per_lead=5000,
            sampling_frequency_hz=500.0,
            duration_seconds=10.0,
            sample_interval_seconds=0.002,
            lead_names=["I", "II", "III"],
        ),
        image_assets=[EcgImageAsset(
            path="/tmp/ecg.png", kind="standard_12lead",
            caption="Standard 12-lead ECG (25 mm/s, 10 mm/mV)",
            num_leads=12, duration_seconds=10.0, sampling_frequency_hz=500.0,
        )],
        ai_findings=[EcgAiFinding(
            finding_id=finding_id,
            record_id=record_id,
            narrative="窦性心律不齐，心率 78 次/分",
            quantitative=[
                {"metric": "heart_rate_bpm", "value": 78, "unit": "bpm",
                 "reference_range": "60-100", "abnormality": "normal"},
            ],
            detected_findings=[
                {"category": "rhythm_abnormality", "narrative": "呼吸性窦性心律不齐",
                 "location": None, "severity": "mild"},
            ],
            consistency_with_xml_report="consistent",
            retrieval_blocked=False,
            source_image_paths=["/tmp/ecg.png"],
        )],
    )
    bundle = RawDataBundle(patient_id="P_ECG", ecg_records=[rec])
    resp = _project_state(_make_state(bundle), trace_id="t1")

    assert isinstance(resp, DiagnoseResponse)
    assert resp.imaging_references == []
    assert len(resp.ecg_references) == 1

    ref = resp.ecg_references[0]
    assert isinstance(ref, EcgReferencePayload)
    assert ref.record_id == record_id
    assert ref.finding_id == finding_id
    assert "窦性" in ref.narrative
    assert ref.quantitative[0]["metric"] == "heart_rate_bpm"
    assert ref.detected_findings[0]["category"] == "rhythm_abnormality"
    assert ref.consistency_with_xml_report == "consistent"
    assert ref.retrieval_blocked is False
    assert ref.image_paths == ["/tmp/ecg.png"]
    assert ref.lead_count == 12
    assert ref.sampling_frequency_hz == 500.0
    assert ref.duration_seconds == 10.0


# ---------------------------------------------------------------------------
# 无 ai_findings 但有 signal/image：仍应暴露一条精简 reference
# ---------------------------------------------------------------------------
def test_ecg_reference_from_signal_only_no_findings():
    rec = RawEcgRecord(
        record_id="ecg:signal:only:11111111",
        lead_count=12,
        duration_seconds=10.0,
        sampling_rate_hz=500.0,
        summary={"source_kind": "aecg_xml_signal"},
        signal_artifact=EcgSignalArtifact(
            num_leads=12,
            samples_per_lead=5000,
            sampling_frequency_hz=500.0,
            duration_seconds=10.0,
            sample_interval_seconds=0.002,
        ),
        image_assets=[],
        ai_findings=[],
    )
    bundle = RawDataBundle(patient_id="P_SIG", ecg_records=[rec])
    resp = _project_state(_make_state(bundle), trace_id="t2")

    assert len(resp.ecg_references) == 1
    ref = resp.ecg_references[0]
    assert ref.finding_id is None
    assert ref.narrative is None
    assert ref.image_paths == []
    assert ref.lead_count == 12
    assert ref.sampling_frequency_hz == 500.0


def test_ecg_reference_from_image_only_no_findings():
    rec = RawEcgRecord(
        record_id="ecg:image:only:22222222",
        lead_count=12,
        duration_seconds=10.0,
        sampling_rate_hz=500.0,
        summary={"source_kind": "aecg_xml_image"},
        image_assets=[EcgImageAsset(
            path="/tmp/img.png", kind="standard_12lead",
            caption="c", num_leads=12,
            duration_seconds=10.0, sampling_frequency_hz=500.0,
        )],
        ai_findings=[],
    )
    bundle = RawDataBundle(patient_id="P_IMG", ecg_records=[rec])
    resp = _project_state(_make_state(bundle), trace_id="t3")

    assert len(resp.ecg_references) == 1
    ref = resp.ecg_references[0]
    assert ref.image_paths == ["/tmp/img.png"]
    assert ref.lead_count == 12


# ---------------------------------------------------------------------------
# 无 ECG 数据:ecg_references 为空
# ---------------------------------------------------------------------------
def test_ecg_reference_empty_when_no_ecg():
    bundle = RawDataBundle(patient_id="P_NONE")
    resp = _project_state(_make_state(bundle), trace_id="t4")
    assert resp.ecg_references == []


# ---------------------------------------------------------------------------
# imaging & ecg 相互独立
# ---------------------------------------------------------------------------
def test_imaging_and_ecg_references_independent():
    series = RawDicomSeries(
        series_id="1.2.3", modality="CR", body_part="CHEST",
        image_assets=[],  # 无图片资产也无 finding，应不出现在 imaging_refs
        ai_findings=[DicomAiFinding(
            finding_id="img_fedcba987654",
            series_id="1.2.3",
            modality="CR",
            body_part="CHEST",
            narrative="dicom finding",
        )],
    )
    rec = RawEcgRecord(
        record_id="ecg:x:y:z", lead_count=12,
        duration_seconds=10.0, sampling_rate_hz=500.0,
        summary={},
        ai_findings=[EcgAiFinding(
            finding_id="ecg_9999abcdef00",
            record_id="ecg:x:y:z",
            narrative="ecg finding",
        )],
    )
    bundle = RawDataBundle(
        patient_id="P_MIX", dicom_series=[series], ecg_records=[rec],
    )
    resp = _project_state(_make_state(bundle), trace_id="t5")

    assert len(resp.imaging_references) == 1
    assert len(resp.ecg_references) == 1
    assert resp.imaging_references[0].finding_id.startswith("img_")
    assert resp.ecg_references[0].finding_id.startswith("ecg_")


# ---------------------------------------------------------------------------
# imaging_ecg cap：ecg image_paths 至多 8 条
# ---------------------------------------------------------------------------
def test_ecg_image_paths_capped():
    rec = RawEcgRecord(
        record_id="ecg:many:paths:33333333", lead_count=12,
        duration_seconds=10.0, sampling_rate_hz=500.0,
        summary={},
        image_assets=[
            EcgImageAsset(path=f"/tmp/{i}.png", kind="standard_12lead",
                          num_leads=12, duration_seconds=10.0,
                          sampling_frequency_hz=500.0)
            for i in range(15)
        ],
        ai_findings=[EcgAiFinding(
            finding_id="ecg_capdemo0abcd",
            record_id="ecg:many:paths:33333333",
            narrative="finding with many images",
        )],
    )
    bundle = RawDataBundle(patient_id="P_CAP", ecg_records=[rec])
    resp = _project_state(_make_state(bundle), trace_id="t6")

    assert len(resp.ecg_references) == 1
    assert len(resp.ecg_references[0].image_paths) == 8
