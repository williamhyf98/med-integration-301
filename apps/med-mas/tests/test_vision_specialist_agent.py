"""tests.test_vision_specialist_agent

覆盖 vision_specialist_node 的 3 条关键路径：

1. 有 image_assets 的 series → 输出 DicomAiFinding + 派生 ClinicalFeature(source=imaging)
2. 无 image_assets → 直接跳过
3. DICOM_ENABLE_VISION_SPECIALIST=false → 完全禁用

用 fake LLMClient 提供预制多模态响应。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest
from PIL import Image

from backend.core.state import (
    DicomImageAsset,
    RawDataBundle,
    RawDicomSeries,
    initial_state,
)


# ---------------------------------------------------------------------------
# Fake multimodal LLM
# ---------------------------------------------------------------------------
class _FakeMMResponse:
    def __init__(self, *, data: Dict[str, Any], fallback_level: str = "json"):
        self.content = json.dumps(data, ensure_ascii=False)
        self.data = data
        self.fallback_level = fallback_level
        self.model = "fake-vl"
        self.usage = {}
        self.latency_ms = 5
        self.attempts = 1
        self.request_id = "llm_fake_vl"
        self.is_degraded = fallback_level != "json"


class _FakeMMClient:
    def __init__(self, sequence: List[Dict[str, Any]]):
        self._seq = list(sequence)
        self.calls: List[Dict[str, Any]] = []

    async def chat_multimodal_json(self, **kwargs):
        self.calls.append(kwargs)
        if not self._seq:
            return _FakeMMResponse(data={"modality": "?",
                                        "narrative": "no more preset",
                                        "consistency_with_xml_report": "no_report"})
        return self._seq.pop(0)

    async def chat_multimodal(self, **kwargs):
        return await self.chat_multimodal_json(**kwargs)

    async def chat_json(self, **kwargs):
        # 兼容其他 agent（不用到）
        return _FakeMMResponse(data={})

    async def chat(self, **kwargs):
        return _FakeMMResponse(data={})

    async def aclose(self):
        pass


def _install_fake_mm(monkeypatch, sequence: List[Dict[str, Any]]) -> _FakeMMClient:
    fake = _FakeMMClient(sequence)

    async def _get():
        return fake

    # 注意：vision_specialist_agent.py 里 `from backend.utils.llm_client
    # import get_llm_client` 是 name binding，必须 patch 目标模块自身的名字。
    monkeypatch.setattr(
        "backend.agents.vision_specialist_agent.get_llm_client",
        _get,
    )
    return fake


@pytest.fixture
def tiny_png(tmp_path):
    img = Image.new("RGB", (16, 16), color=(0, 128, 0))
    p = tmp_path / "series1_frame0.png"
    img.save(p)
    return p


def _state_with_series(png_path) -> Dict[str, Any]:
    ser = RawDicomSeries(
        series_id="1.2.3.4",
        modality="CR",
        body_part="CHEST",
        meta={"instance_count": 1},
        series_description="W CHEST PA",
        manufacturer="SIEMENS",
        image_assets=[
            DicomImageAsset(
                path=str(png_path),
                kind="still",
                caption="CR image of the chest (W CHEST PA) [lung window].",
                modality_category="X-ray",
            )
        ],
    )
    bundle = RawDataBundle(
        patient_id="P_VS",
        dicom_series=[ser],
    )
    return initial_state(patient_id="P_VS", raw_data=bundle, trace_id="t_vs")


# ---------------------------------------------------------------------------
# 用例
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_specialist_generates_finding_and_features(monkeypatch, tiny_png):
    """典型路径：fake VL 返回结构化 JSON，node 应产出 finding + 派生 features。"""

    from backend.agents.vision_specialist_agent import vision_specialist_node

    fake = _install_fake_mm(monkeypatch, [
        _FakeMMResponse(data={
            "modality": "CR",
            "body_part": "CHEST",
            "narrative": "双肺纹理清晰，心影不大，心胸比约 0.49",
            "quantitative": [
                {"metric": "cardiothoracic_ratio", "value": 0.49,
                 "unit": None, "reference_range": "<0.50", "abnormality": "normal"},
            ],
            "detected_findings": [
                {"category": "cardiomegaly", "location": "none",
                 "severity": None, "narrative": "未见心影扩大"}
            ],
            "consistency_with_xml_report": "consistent",
            "retrieval_blocked": False,
            "blocked_reason": None,
        })
    ])

    state = _state_with_series(tiny_png)
    partial = await vision_specialist_node(state)

    # LLM 被调用一次
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["image_paths"], "image_paths 应传给 LLM"

    # partial 里带回新的 raw_data 与派生的 features
    assert "raw_data" in partial
    assert "features" in partial
    new_series = partial["raw_data"].dicom_series[0]
    assert new_series.ai_findings, "ai_findings 应写回"
    finding = new_series.ai_findings[0]
    assert finding.finding_id.startswith("img_")
    assert finding.narrative
    assert finding.quantitative[0]["metric"] == "cardiothoracic_ratio"
    assert finding.consistency_with_xml_report == "consistent"

    # 派生 features 至少 2 条（1 quantitative + 1 detected）
    features = partial["features"]
    assert len(features) >= 2
    assert all(f.source == "imaging" for f in features)
    # 所有 features 都携带 evidence_anchor=dicom:<finding_id>
    for f in features:
        assert f.evidence_anchor == f"dicom:{finding.finding_id}"


@pytest.mark.asyncio
async def test_vision_specialist_skipped_when_disabled(monkeypatch, tiny_png):
    """DICOM_ENABLE_VISION_SPECIALIST=false 时直接跳过。"""

    from backend.agents.vision_specialist_agent import vision_specialist_node
    from backend.core.config import get_settings

    monkeypatch.setenv("DICOM_ENABLE_VISION_SPECIALIST", "false")
    get_settings.cache_clear()

    fake = _install_fake_mm(monkeypatch, [])

    state = _state_with_series(tiny_png)
    partial = await vision_specialist_node(state)

    # LLM 不被调用
    assert fake.calls == []
    # 只回 updated_at，不动 features / raw_data
    assert "features" not in partial
    assert "raw_data" not in partial


@pytest.mark.asyncio
async def test_vision_specialist_skipped_when_no_images(monkeypatch):
    """无 image_assets 的 series → 完全跳过 LLM 调用。"""

    from backend.agents.vision_specialist_agent import vision_specialist_node

    fake = _install_fake_mm(monkeypatch, [])

    bundle = RawDataBundle(
        patient_id="P_NOIMG",
        dicom_series=[
            RawDicomSeries(series_id="X", modality="CR", meta={}, image_assets=[]),
        ],
    )
    state = initial_state(patient_id="P_NOIMG", raw_data=bundle, trace_id="t_noimg")

    partial = await vision_specialist_node(state)
    assert fake.calls == []
    assert "features" not in partial


@pytest.mark.asyncio
async def test_vision_specialist_marks_retrieval_blocked(monkeypatch, tiny_png):
    """LLM 判断图像质量差，返回 retrieval_blocked=true → State.retrieval_blocked 置 True。"""

    from backend.agents.vision_specialist_agent import vision_specialist_node

    _install_fake_mm(monkeypatch, [
        _FakeMMResponse(data={
            "modality": "CR",
            "body_part": "CHEST",
            "narrative": "图像模糊，无法准确判读心影大小",
            "quantitative": [],
            "detected_findings": [],
            "consistency_with_xml_report": "no_report",
            "retrieval_blocked": True,
            "blocked_reason": "image quality insufficient",
        })
    ])

    state = _state_with_series(tiny_png)
    partial = await vision_specialist_node(state)

    assert partial.get("retrieval_blocked") is True
    ser = partial["raw_data"].dicom_series[0]
    assert ser.ai_findings[0].retrieval_blocked is True


@pytest.mark.asyncio
async def test_vision_specialist_llm_failure_does_not_break_workflow(
    monkeypatch, tiny_png
):
    """单 series LLM 崩溃，node 应记 error，不重抛。"""

    from backend.agents.vision_specialist_agent import vision_specialist_node

    class _Boom:
        async def chat_multimodal_json(self, **_):
            raise RuntimeError("simulated VL failure")

        async def aclose(self): pass

    async def _get():
        return _Boom()

    monkeypatch.setattr(
        "backend.agents.vision_specialist_agent.get_llm_client",
        _get,
    )

    state = _state_with_series(tiny_png)
    partial = await vision_specialist_node(state)
    assert "errors" in partial
    kinds = {e.kind for e in partial["errors"]}
    assert "VisionLLMFailed" in kinds
