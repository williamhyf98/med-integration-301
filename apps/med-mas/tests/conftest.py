"""
tests/conftest.py
-----------------

pytest 全局 fixture 与配置。

- 每个测试自动清空环境变量污染，防止用例互相干扰。
- ``get_settings`` 是 lru_cache 单例，改 env 后必须清缓存才能重读。
- 提供 ``anyio_backend`` fixture 让 pytest-asyncio 走 asyncio 后端。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import pytest


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = PROJECT_ROOT / "data"


@pytest.fixture(scope="session")
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def sample_patient_dir() -> Path:
    return DATA_ROOT / "FA001" / "110000_01_01_0001"


# ---------------------------------------------------------------------------
# 环境变量隔离
# ---------------------------------------------------------------------------
# 每个测试开始前，先记录当前 env 里我们关注的 key 值；
# 结束后恢复，防止用例串扰。
_TRACKED_ENV_KEYS = (
    "LLM_API_BASE",
    "LLM_BASE_URL",
    "LLM_MODEL_NAME",
    "LLM_API_KEY",
    "LLM_TEMPERATURE",
    "RAG_API_BASE",
    "RAG_BASE_URL",
    "SYSTEM_MAX_RETRIES",
    "RETRY_MAX_ATTEMPTS",
    "MAX_REFLECTION_ITERATIONS",
    "REFLECTION_MAX_ITERATIONS",
    "APP_ENV",
    "APP_LOG_LEVEL",
    "APP_LOG_FORMAT",
)


@pytest.fixture(autouse=True)
def _isolate_env() -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in _TRACKED_ENV_KEYS}
    yield
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

    # 清空 settings 缓存，避免下个用例继承脏配置。
    try:
        from backend.core.config import get_settings

        get_settings.cache_clear()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 日志：测试期间用 human 格式，方便 pytest -s 查看
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True, scope="session")
def _configure_logging() -> None:
    os.environ.setdefault("APP_LOG_FORMAT", "human")
    from backend.utils.logger import configure_logging

    configure_logging(force=True)


# ---------------------------------------------------------------------------
# 通用 helper
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_features():
    """一份典型的异常特征集合。"""

    from backend.core.state import ClinicalFeature

    return [
        ClinicalFeature(
            specialty="nephrology",
            source="lab",
            name="血肌酐",
            value="210",
            unit="umol/L",
            reference_range="59-104",
            abnormality="high",
            severity="moderate",
            evidence_anchor="xml:检验报告#1",
        ),
        ClinicalFeature(
            specialty="cardiology",
            source="ecg",
            name="窦性心律不齐",
            value="不齐",
            abnormality="abnormal",
            severity="mild",
            evidence_anchor="ecg:record#0",
        ),
    ]


@pytest.fixture
def sample_evidence():
    """两条 evidence，其中一条 blocked=True。"""

    from backend.core.state import EvidenceItem

    return [
        EvidenceItem(
            evidence_id="ev_kdigo_ckd_1",
            source_title="KDIGO CKD 指南 2024",
            snippet="肾功能不全应避免 NSAID 类药物...",
            grade="A1",
            retrieval_blocked=False,
            score=0.92,
        ),
        EvidenceItem(
            evidence_id="ev_blocked_1",
            source_title="Radiology Atlas",
            snippet="表 3.2 造影剂剂量...",
            grade="A2",
            retrieval_blocked=True,
            blocked_reason="table 3.2 not manually reviewed",
            score=0.71,
        ),
    ]


@pytest.fixture
def sample_bundle(sample_patient_dir):
    """真实样本目录构造的 RawDataBundle。若 data 缺失则跳过。"""

    if not sample_patient_dir.exists():
        pytest.skip(f"sample data missing: {sample_patient_dir}")

    from scripts.run_from_data import _build_bundle_from_dirs

    return _build_bundle_from_dirs(
        patient_id=sample_patient_dir.name,
        root=sample_patient_dir,
    )
