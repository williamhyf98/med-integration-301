"""
backend.agents._specialist_common
---------------------------------

**SPLIT 模式**下 4 个专科 agent 共用的小工具与解析函数。

不是一个 LangGraph node —— 只是把 specialist_agent.py 里已有的
``_parse_features`` / ``_fail`` / ``_utcnow_iso`` 等静态辅助函数抽到独立
模块，供 history_specialist / lab_specialist / exam_specialist / 未来
可能的其他专科 agent 复用；同时避免每个新 agent 都从旧 specialist_agent
反向 import 造成耦合。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from backend.core.state import (
    ClinicalFeature,
    RawDataBundle,
    RawEcgRecord,
    RawXmlDocument,
    make_error,
)
from backend.utils.llm_client import LLMResponse
from backend.utils.logger import get_logger

logger = get_logger(__name__)


def utcnow_iso() -> str:
    """标准 UTC 时间戳（与旧 specialist_agent._utcnow_iso 一致）。"""

    return datetime.now(timezone.utc).isoformat()


def make_fail(node_name: str, *, reason: str, error: Any) -> Dict[str, Any]:
    """agent 早退失败：返回统一的 partial state。"""

    return {
        "status": "failed",
        "updated_at": utcnow_iso(),
        "human_review_needed": True,
        "human_review_reason": reason,
        "errors": [error],
    }


def parse_features(
    response: LLMResponse,
    *,
    node_name: str,
    expected_source: Optional[str] = None,
) -> Tuple[List[ClinicalFeature], List[Any]]:
    """把 LLM 结构化返回解析为 :class:`ClinicalFeature` 列表。

    支持三种输入形态（与旧 specialist_agent 保持一致）：
      Level 1/2：``data`` 形如 ``{"features": [...]}``
      Level 3 (regex)：``data`` 形如 ``{"features_raw": "[...]"}``
      Level 4 (markdown)：``data`` 无 features 字段

    Parameters
    ----------
    expected_source:
        若给定（如 "history" / "lab" / "exam"），则对每条 feature 强制把
        ``source`` 归一为该值（防 LLM 偶发违反 enum）。传 None 表示不检查。
    """

    data = response.data or {}
    errors: List[Any] = []
    features_raw: List[Dict[str, Any]] = []

    if "features" in data and isinstance(data["features"], list):
        features_raw = data["features"]
    elif "features_raw" in data:
        try:
            features_raw = json.loads(data["features_raw"])
            if not isinstance(features_raw, list):
                raise ValueError("features_raw is not a list")
        except (json.JSONDecodeError, ValueError) as exc:
            logger.error(
                f"{node_name}.features_raw parse failed",
                extra={"exc": str(exc)[:200]},
            )
            errors.append(make_error(
                where=node_name,
                kind="FeaturesRawParseError",
                message=str(exc),
                severity="warn",
                context={"fallback_level": response.fallback_level},
            ))
            features_raw = []
    else:
        logger.error(
            f"{node_name}.no features field in LLM response",
            extra={
                "fallback_level": response.fallback_level,
                "top_keys": list(data.keys()),
            },
        )
        errors.append(make_error(
            where=node_name,
            kind="NoFeaturesField",
            message=f"LLM data missing 'features' at level={response.fallback_level}",
            severity="warn",
            context={"top_keys": list(data.keys())},
        ))
        features_raw = []

    features: List[ClinicalFeature] = []
    for idx, raw in enumerate(features_raw):
        if not isinstance(raw, dict):
            errors.append(make_error(
                where=node_name,
                kind="FeatureShapeError",
                message=f"feature[{idx}] is not a dict",
                severity="warn",
            ))
            continue
        # 强制修正 source（防 LLM 偶发违反 enum，SPLIT 模式核心保证）
        if expected_source and raw.get("source") != expected_source:
            raw = dict(raw)
            raw["source"] = expected_source
        try:
            features.append(ClinicalFeature.model_validate(raw))
        except ValidationError as exc:
            logger.warning(
                f"{node_name}.feature validation failed",
                extra={"idx": idx, "raw_keys": list(raw.keys()), "exc": str(exc)[:400]},
            )
            errors.append(make_error(
                where=node_name,
                kind="FeatureValidationError",
                message=str(exc)[:400],
                severity="warn",
                context={"idx": idx, "raw": raw},
            ))
    return features, errors


def extract_per_source_narrative_raw(response: LLMResponse) -> Any:
    """从 LLM response 取出 per_source_narrative 原始 dict（供 assemble 归类）。"""

    data = response.data or {}
    if not isinstance(data, dict):
        return {}
    raw = data.get("per_source_narrative")
    if raw is None:
        raw_str = data.get("per_source_narrative_raw")
        if isinstance(raw_str, str) and raw_str.strip():
            try:
                raw = json.loads(raw_str)
            except (json.JSONDecodeError, ValueError):
                return {}
    return raw if raw is not None else {}


# ---------------------------------------------------------------------------
# raw_summary 分片构造器：只把 raw_data 里属于对应"类"的文书渲染成文本
# ---------------------------------------------------------------------------
def _classify_xml_docs(raw: RawDataBundle) -> Dict[str, List[RawXmlDocument]]:
    """把 raw.xml_documents 按 4 大类分组（复用 specialist_agent 里的判定）。"""

    admit_docs: List[RawXmlDocument] = []   # 入院记录 / 病历（→ history）
    exam_docs: List[RawXmlDocument] = []    # 检查报告文字结论
    lab_docs: List[RawXmlDocument] = []     # 检验报告化验数据
    other_docs: List[RawXmlDocument] = []   # 其他文书（→ history 兜底）

    for doc in raw.xml_documents:
        doc_type = (doc.doc_type or "").upper()
        title = (doc.parsed.get("title") or "").strip() if isinstance(doc.parsed, dict) else ""
        src = doc.source_path or ""
        if "C0034" in doc_type or "入院" in title or "病历" in title:
            admit_docs.append(doc)
        elif "C0006" in doc_type or "C0007" in doc_type or "检查" in title:
            if "检验" in src:
                lab_docs.append(doc)
            else:
                exam_docs.append(doc)
        elif "检验" in title or "STUDIES" in doc_type.upper():
            lab_docs.append(doc)
        else:
            other_docs.append(doc)
    return {
        "admit": admit_docs,
        "exam": exam_docs,
        "lab": lab_docs,
        "other": other_docs,
    }


def build_history_summary(raw: RawDataBundle, max_chars: int = 12000) -> str:
    """构造 history_specialist 的 raw_summary：患者上下文 + 入院/病历 + 其他文书。"""

    # 用旧模块里的辅助（避免重复实现）
    from backend.agents.specialist_agent import (
        _merge_patient_context,
        _render_document,
        _clip_by_boundary,
    )
    groups = _classify_xml_docs(raw)
    parts: List[str] = ["【病史/文书】"]

    patient_ctx = _merge_patient_context(raw.xml_documents)
    if patient_ctx:
        parts.append("── 患者上下文 ──")
        parts.append(patient_ctx)

    if groups["admit"]:
        parts.append("── 入院记录 / 病历文书 ──")
        for doc in groups["admit"]:
            parts.append(_render_document(doc))
    if groups["other"]:
        parts.append("── 其他文书 ──")
        for doc in groups["other"]:
            parts.append(_render_document(doc))
    if not patient_ctx and not groups["admit"] and not groups["other"]:
        parts.append("（本次未提供病史文书）")

    return _clip_by_boundary(parts, max_chars)


def build_lab_summary(raw: RawDataBundle, max_chars: int = 12000) -> str:
    """构造 lab_specialist 的 raw_summary：只含检验报告类 XML。"""

    from backend.agents.specialist_agent import _render_document, _clip_by_boundary
    groups = _classify_xml_docs(raw)
    parts: List[str] = ["【检验报告】"]
    if groups["lab"]:
        for doc in groups["lab"]:
            parts.append(_render_document(doc))
    else:
        parts.append("（本次未提供检验报告）")
    return _clip_by_boundary(parts, max_chars)


def build_exam_summary(raw: RawDataBundle, max_chars: int = 12000) -> str:
    """构造 exam_specialist 的 raw_summary：只含检查报告文字类 XML。"""

    from backend.agents.specialist_agent import _render_document, _clip_by_boundary
    groups = _classify_xml_docs(raw)
    parts: List[str] = ["【检查报告文字结论】"]
    if groups["exam"]:
        for doc in groups["exam"]:
            parts.append(_render_document(doc))
    else:
        parts.append("（本次未提供检查报告文字结论）")
    return _clip_by_boundary(parts, max_chars)


__all__ = [
    "utcnow_iso",
    "make_fail",
    "parse_features",
    "extract_per_source_narrative_raw",
    "build_history_summary",
    "build_lab_summary",
    "build_exam_summary",
]
