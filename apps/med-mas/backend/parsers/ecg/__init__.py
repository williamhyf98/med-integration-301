"""
backend.parsers.ecg
-------------------

同事贡献的 HL7 aECG XML → 12-lead ECG PNG 适配器（二次封装）。

对外稳定入口
~~~~~~~~~~~~
- :func:`parse_ecg_xml`               —— HL7 aECG XML → EcgLead list + metadata
- :func:`render_standard_12lead_ecg`  —— EcgLead list → 标准 12-lead PNG
- :func:`convert_ecg_xml`             —— 完整流水线（目录 → PNG + manifest.json）
- :data:`STANDARD_LAYOUT`             —— 3×4 布局常量（I/aVR/V1/V4 三行）

上层模块（:mod:`backend.parsers.ecg_parser`）负责把这些原语拼装成
:class:`backend.core.state.RawEcgRecord`。业务代码不建议直接 import
本子包内部实现。
"""

from __future__ import annotations

from backend.parsers.ecg.adapter import (
    HL7_NS,
    LEAD_CODE_PREFIX,
    STANDARD_LAYOUT,
    EcgLead,
    EcgXmlRecord,
    convert_ecg_xml,
    parse_ecg_xml,
    render_standard_12lead_ecg,
)

__all__ = [
    "HL7_NS",
    "LEAD_CODE_PREFIX",
    "STANDARD_LAYOUT",
    "EcgLead",
    "EcgXmlRecord",
    "convert_ecg_xml",
    "parse_ecg_xml",
    "render_standard_12lead_ecg",
]
