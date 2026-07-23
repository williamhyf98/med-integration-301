"""
scripts/run_from_data.py
------------------------

从 ``data/`` 目录中的一例患者数据一键拉起 med-mas 状态机。

设计
~~~~
- 自动识别子目录并派发到三个 parser：
    * ``文书资料 / 检查报告 / 检验报告 / *.xml`` → hl7_xml_parser
    * ``医学影像/X光 / 超声影像 / *.dcm``       → dicom_parser
    * ``医学影像/心电原始波形 / *.xml``          → ecg_parser
- 组装 :class:`RawDataBundle`，交给 ``run_workflow`` 跑完整链路。
- 双模式：
    * ``--mode mock`` （默认）  LLM 与 RAG 都用内置 fake，本机可跑
    * ``--mode live``           两个都真调（vLLM + UltraRAG）
    * ``--llm live --rag mock`` 只真调 vLLM（本地开发 + 公网 vLLM 场景）
    * ``--llm mock --rag live`` 只真调 UltraRAG（罕见场景）

用法
~~~~
::

    # 本机 mock 模式（默认，无需 LLM/RAG）
    python scripts/run_from_data.py

    # 指定患者目录
    python scripts/run_from_data.py --data-dir data/FA001/110000_01_01_0001

    # 本地开发：公网 vLLM 可达，但 RAG 只有服务器可达
    python scripts/run_from_data.py --llm live --rag mock

    # 服务器上完全真实调用
    python scripts/run_from_data.py --mode live

    # 输出最终 State 快照
    python scripts/run_from_data.py --out out/FA001.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# 保证 backend 包在 sys.path 上（脚本从任意 cwd 运行都 OK）。
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


# ---------------------------------------------------------------------------
# 目录识别（按关键字模糊匹配，兼容中英文命名）
# ---------------------------------------------------------------------------
_XML_DOC_KEYWORDS = ("文书", "检查报告", "检验报告", "documents", "reports")
_ECG_KEYWORDS = ("心电", "ecg", "waveform", "aecg")
_DICOM_KEYWORDS = ("影像", "imaging", "dicom", "x光", "超声", "us", "ct", "mr")


def _match_any(name: str, keywords: tuple) -> bool:
    lname = name.lower()
    return any(k.lower() in lname for k in keywords)


def _classify_dirs(root: Path) -> Dict[str, List[Path]]:
    """把患者目录下的子目录分类为 xml_docs / dicom / ecg / wsi / pdf / raster。

    智能识别（2026-07-16 起）：
    - **目录名** 用作 xml_docs/dicom/ecg 传统三分类（对接 CDA / DICOM / aECG XML）
    - **文件后缀** 用作新格式的兜底探测（不依赖目录名，兼容比赛"扔一堆文件"场景）：
      - 任何目录内含 .pdf → 归入 ``pdf``
      - 任何目录内含 .svs/.ndpi → 归入 ``wsi``
      - 任何目录内含 .png/.jpg/.jpeg/.bmp 但**不含**其他专门格式 → 归入 ``raster``

    XML 心电目录会被优先归到 ``ecg``，避免被 xml_docs 抓走。
    """

    result: Dict[str, List[Path]] = {
        "xml_docs": [], "dicom": [], "ecg": [], "wsi": [],
        "pdf": [], "raster": [], "text": [], "json": [],
    }

    # 候选目录集：root 本身 + 所有子目录（rglob 不返回 root）
    # 兼容"文件全平铺在 root，没有分类子目录"的场景 —— 也算一个"目录"参与探测
    candidate_dirs: List[Path] = [root]
    for path in root.rglob("*"):
        if path.is_dir():
            candidate_dirs.append(path)

    for path in candidate_dirs:
        try:
            children = list(path.iterdir())
        except OSError:
            continue

        # ---- 智能后缀探测：优先级 wsi > pdf > raster > text ----------
        has_wsi = any(
            x.is_file() and x.suffix.lower() in (".svs", ".ndpi") for x in children
        )
        if has_wsi:
            result["wsi"].append(path)
            continue

        has_pdf = any(
            x.is_file() and x.suffix.lower() == ".pdf" for x in children
        )
        if has_pdf:
            result["pdf"].append(path)
            # pdf 目录里可能还混着 xml/其他，不 continue —— 让下面目录名判定继续

        has_raster = any(
            x.is_file() and x.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp")
            for x in children
        )
        has_dicom_files = any(
            x.is_file() and x.suffix.lower() in (".dcm", ".dicom") for x in children
        )
        has_xml_files = any(
            x.is_file() and x.suffix.lower() == ".xml" for x in children
        )
        # raster 只在目录里"没别的专门格式"时才归入 raster（避免把 DICOM/aECG
        # 生成的辅助 PNG 误抓；实际这些辅助 PNG 落在 data/derived 不在案例目录里）
        if has_raster and not (has_dicom_files or has_wsi):
            result["raster"].append(path)
            # 不 continue：让目录名判定继续（若目录名匹配 xml_docs/dicom，也保留）

        # 纯文本文书（.txt/.md）：与其他分类正交，独立探测
        has_text = any(
            x.is_file() and x.suffix.lower() in (".txt", ".md", ".markdown")
            for x in children
        )
        if has_text:
            result["text"].append(path)

        # JSON 文档（.json / .xml1 伪装 JSON）：与其他分类正交
        #   demodata 里的门诊问诊对话、书写要点、检查报告 JSON 都走这里
        has_json = any(
            x.is_file() and x.suffix.lower() in (".json", ".xml1")
            for x in children
        )
        if has_json:
            result.setdefault("json", []).append(path)

        # ---- 传统目录名判定（xml_docs/dicom/ecg） -----------------------
        name = path.name
        if _match_any(name, _ECG_KEYWORDS):
            result["ecg"].append(path)
        elif _match_any(name, _XML_DOC_KEYWORDS):
            result["xml_docs"].append(path)
        elif _match_any(name, _DICOM_KEYWORDS):
            # 影像根目录本身可能同时含 X 光/超声/心电 子目录；
            # 只在里面没有更专门的分类子目录时才作为 dicom 兜底。
            if not any(_match_any(c.name, _ECG_KEYWORDS + _DICOM_KEYWORDS)
                       for c in path.iterdir() if c.is_dir()):
                result["dicom"].append(path)
            else:
                # 进一步细分子目录
                for child in path.iterdir():
                    if not child.is_dir():
                        continue
                    if _match_any(child.name, _ECG_KEYWORDS):
                        result["ecg"].append(child)
                    elif _match_any(child.name, _DICOM_KEYWORDS):
                        result["dicom"].append(child)
        else:
            # 后缀兜底：目录名不匹配任何关键字，但里面确有 .xml 或 .dcm
            # 时也应该被扫到（例如 flat 平铺目录、名字乱起的目录）。
            # 双注册 xml_docs + ecg：hl7_xml_parser 会跳过 aECG XML（parse
            # 失败不 fatal），ecg_parser 也会跳过非 aECG XML —— 都是 safe。
            if has_xml_files:
                result["xml_docs"].append(path)
                result["ecg"].append(path)
            if has_dicom_files:
                result["dicom"].append(path)

    # 去重保序
    for k in result:
        seen: Dict[str, None] = {}
        for p in result[k]:
            seen.setdefault(str(p), None)
        result[k] = [Path(s) for s in seen.keys()]

    return result


# ---------------------------------------------------------------------------
# Bundle 组装
# ---------------------------------------------------------------------------
def _build_bundle_from_dirs(
    *,
    patient_id: str,
    root: Path,
) -> "RawDataBundle":
    """使用 3 个 parser 从子目录组装 :class:`RawDataBundle`。"""

    from backend.core.state import RawDataBundle
    from backend.parsers import dicom_parser, ecg_parser, hl7_xml_parser
    from backend.parsers.pdf_parser import convert_pdf_bundle
    from backend.parsers.raster_parser import convert_raster_bundle
    from backend.parsers.text_parser import convert_text_bundle
    from backend.parsers.wsi_parser import convert_wsi_bundle
    from backend.utils.logger import get_logger

    log = get_logger("scripts.run_from_data")

    dirs = _classify_dirs(root)
    log.info(
        "scanner classified",
        extra={
            "xml_dirs": [str(p) for p in dirs["xml_docs"]],
            "dicom_dirs": [str(p) for p in dirs["dicom"]],
            "ecg_dirs": [str(p) for p in dirs["ecg"]],
            "wsi_dirs": [str(p) for p in dirs["wsi"]],
            "pdf_dirs": [str(p) for p in dirs.get("pdf", [])],
            "raster_dirs": [str(p) for p in dirs.get("raster", [])],
            "text_dirs": [str(p) for p in dirs.get("text", [])],
            "json_dirs": [str(p) for p in dirs.get("json", [])],
        },
    )

    xml_docs = []
    for d in dirs["xml_docs"]:
        try:
            # 同时扫 .xml 和 .xml1（demodata 里 .xml1 是伪装的 JSON，
            # 但 hl7_xml_parser.parse_directory 单文件解析失败会 log warn 跳过，
            # 后面的 json_parser 会正确处理这些 .xml1）
            xml_docs.extend(hl7_xml_parser.parse_directory(d))
        except Exception as exc:  # noqa: BLE001
            log.exception("xml parse failed for dir", extra={"dir": str(d)})

    # JSON 文档（.json + .xml1 伪装 JSON）：走 json_parser 门面
    # 输出 RawXmlDocument，直接并入 xml_documents，让 specialist 通吃
    for d in dirs.get("json", []):
        try:
            from backend.parsers.json_parser import convert_json_bundle
            json_docs = convert_json_bundle(d, patient_id=patient_id)
            if json_docs:
                xml_docs.extend(json_docs)
        except Exception as exc:  # noqa: BLE001
            log.exception("json parse failed for dir", extra={"dir": str(d)})

    dicom_series = []
    for d in dirs["dicom"]:
        try:
            dicom_series.extend(dicom_parser.parse_directory(d))
        except Exception as exc:  # noqa: BLE001
            log.exception("dicom parse failed for dir", extra={"dir": str(d)})

    # WSI（病理全切片）：走 wsi_parser 门面渲染 thumbnail + level 缩略图
    # 返回值同样是 List[RawDicomSeries]（modality="WSI"），直接并入 dicom_series
    # 即可让 vision_specialist_agent 通吃（它只按 image_assets 过滤，不看 modality）
    for d in dirs.get("wsi", []):
        try:
            wsi_series = convert_wsi_bundle(d, patient_id=patient_id)
            if wsi_series:
                dicom_series.extend(wsi_series)
        except Exception as exc:  # noqa: BLE001
            log.exception("wsi parse failed for dir", extra={"dir": str(d)})

    # PDF：智能双路径 —— 有文本层走文本（快）→ xml_documents；扫描版
    # fallback pymupdf render 每页 PNG → dicom_series(modality="PDF") 走 VLM
    for d in dirs.get("pdf", []):
        try:
            pdf_out = convert_pdf_bundle(d, patient_id=patient_id)
            if pdf_out.get("xml_documents"):
                xml_docs.extend(pdf_out["xml_documents"])
            if pdf_out.get("dicom_series"):
                dicom_series.extend(pdf_out["dicom_series"])
        except Exception as exc:  # noqa: BLE001
            log.exception("pdf parse failed for dir", extra={"dir": str(d)})

    # 普通位图（PNG/JPG/BMP）：走 raster_parser 门面 → RawDicomSeries(modality="OTHER")
    # 让 vision_specialist_agent 直接把普通图当作影像判读
    for d in dirs.get("raster", []):
        try:
            raster_series = convert_raster_bundle(d, patient_id=patient_id)
            if raster_series:
                dicom_series.extend(raster_series)
        except Exception as exc:  # noqa: BLE001
            log.exception("raster parse failed for dir", extra={"dir": str(d)})

    # 纯文本文书（.txt/.md）：走 text_parser 门面 → RawXmlDocument（同 PDF 文本路径）
    # specialist_agent._render_document 通吃 CDA 通路
    for d in dirs.get("text", []):
        try:
            text_docs = convert_text_bundle(d, patient_id=patient_id)
            if text_docs:
                xml_docs.extend(text_docs)
        except Exception as exc:  # noqa: BLE001
            log.exception("text parse failed for dir", extra={"dir": str(d)})

    ecg_records = []
    for d in dirs["ecg"]:
        try:
            ecg_records.extend(ecg_parser.parse_directory(d))
        except Exception as exc:  # noqa: BLE001
            log.exception("ecg parse failed for dir", extra={"dir": str(d)})

    bundle = RawDataBundle(
        patient_id=patient_id,
        xml_documents=xml_docs,
        dicom_series=dicom_series,
        ecg_records=ecg_records,
        intake_meta={
            "source_dir": str(root),
            "scanned_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    log.info(
        "bundle assembled",
        extra={
            "patient_id": patient_id,
            "n_xml": len(xml_docs),
            "n_dicom": len(dicom_series),
            "n_ecg": len(ecg_records),
            "n_wsi": sum(1 for s in dicom_series if s.modality == "WSI"),
            "n_pdf_series": sum(1 for s in dicom_series if s.modality == "PDF"),
            "n_raster_series": sum(1 for s in dicom_series if s.modality == "OTHER"),
            "n_text_docs": sum(1 for d in xml_docs if (d.doc_type or "").lower() == "text"),
        },
    )
    return bundle


# ---------------------------------------------------------------------------
# Mock LLM / RAG（用于本机演示；生产/测试用 --mode live）
# ---------------------------------------------------------------------------
class FakeLLMResponse:
    """兼容 :class:`backend.utils.llm_client.LLMResponse` 的最小结构。"""

    def __init__(self, *, content: str, data: Dict[str, Any], fallback_level: str = "json"):
        self.content = content
        self.data = data
        self.fallback_level = fallback_level
        self.model = "fake-mock-model"
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.latency_ms = 5
        self.attempts = 1
        self.request_id = "llm_mock_" + uuid.uuid4().hex[:6]
        self.is_degraded = fallback_level != "json"


class FakeLLMClient:
    """按 ``purpose`` 参数分派预制响应，覆盖 specialist / scribe / critique。

    Critique 首次返回 ``reroute_to=rag_query`` 演示回调，第二次返回
    ``passed=True`` 让 workflow 顺利收敛。
    """

    def __init__(self):
        self._critique_call_count = 0

    async def chat_json(
        self,
        *,
        messages,
        regex_fallbacks=None,
        temperature=None,
        max_tokens=None,
        json_schema=None,
        extra=None,
        purpose=None,
    ):
        purpose_str = purpose or ""

        if "specialist" in purpose_str:
            return self._specialist_response()

        if "scribe" in purpose_str:
            return self._scribe_response(messages)

        if "critique" in purpose_str:
            self._critique_call_count += 1
            return self._critique_response(self._critique_call_count)

        return FakeLLMResponse(content="{}", data={}, fallback_level="json")

    async def chat(self, messages, **kwargs):
        return FakeLLMResponse(content="ok", data={"raw": "ok"}, fallback_level="json")

    async def chat_multimodal(self, **kwargs):
        """Mock 多模态：直接返回一个可用的占位 JSON。"""

        return FakeLLMResponse(
            content='{"modality":"?","narrative":"mock","consistency_with_xml_report":"no_report"}',
            data={"modality": "?", "narrative": "mock",
                  "consistency_with_xml_report": "no_report"},
            fallback_level="json",
        )

    async def chat_multimodal_json(self, *, purpose=None, **kwargs):
        """Mock 视觉专科：返回一份浅色影像所见 + 派生的 quantitative/detected。"""

        n_images = len(kwargs.get("image_paths") or [])
        data = {
            "modality": "CR" if n_images and "CR" in str(kwargs.get("text_parts") or "") else "US",
            "body_part": "CHEST",
            "narrative": (
                f"[mock-vlm] 已收到 {n_images} 张图；系统未真实调用视觉模型，"
                "此为占位描述。真实链路请用 --llm live。"
            ),
            "quantitative": [
                {"metric": "cardiothoracic_ratio", "value": 0.49,
                 "unit": None, "reference_range": "<0.50", "abnormality": "normal"}
            ] if n_images else [],
            "detected_findings": [
                {"category": "mock_finding", "location": None,
                 "severity": None,
                 "narrative": "占位 finding"}
            ] if n_images else [],
            "consistency_with_xml_report": "consistent" if n_images else "no_report",
            "retrieval_blocked": False,
            "blocked_reason": None,
        }
        import json as _json
        return FakeLLMResponse(
            content=_json.dumps(data, ensure_ascii=False),
            data=data,
            fallback_level="json",
        )

    async def stream(self, messages, **kwargs):
        # 返回一个占位 async generator
        async def _gen():
            for token in ["mock", "-", "stream"]:
                yield token
        return _gen()

    async def aclose(self):
        pass

    # ------------------------------------------------------------------
    def _specialist_response(self) -> FakeLLMResponse:
        data = {
            "features": [
                {
                    "specialty": "cardiology",
                    "source": "ecg",
                    "name": "窦性心律不齐",
                    "value": "不齐",
                    "unit": None,
                    "reference_range": None,
                    "abnormality": "abnormal",
                    "severity": "mild",
                    "evidence_anchor": "ecg:record#0",
                },
                {
                    "specialty": "respiratory",
                    "source": "imaging",
                    "name": "双肺纹理增多",
                    "value": "增多",
                    "unit": None,
                    "reference_range": None,
                    "abnormality": "abnormal",
                    "severity": "mild",
                    "evidence_anchor": "dcm:CR/CHEST",
                },
                {
                    "specialty": "general",
                    "source": "history",
                    "name": "既往高血压",
                    "value": "3 年",
                    "unit": None,
                    "reference_range": None,
                    "abnormality": "abnormal",
                    "severity": "moderate",
                    "evidence_anchor": "xml:入院记录#既往史",
                },
            ]
        }
        return FakeLLMResponse(
            content=json.dumps(data, ensure_ascii=False),
            data=data,
        )

    def _scribe_response(self, messages) -> FakeLLMResponse:
        """按新契约（9 段 Markdown + 数字 citations）造 mock 回复。

        - 从 user message 中扫描 ``[N]`` 编号清单里出现过的 evidence/finding
          编号（1..N）作为 citations 数字；避免虚构。
        - 造一份 9 段小标题齐全的 Markdown。
        - blocked 情况附加规定 warning。
        """

        import re
        # 抓编号清单最大序号，用来生成合法数字 citations
        legal_indices: List[int] = []
        for m in messages:
            content = m.get("content") if isinstance(m, dict) else ""
            if isinstance(content, str):
                for match in re.finditer(r"^\s*\[(\d+)\]\s", content, re.M):
                    try:
                        legal_indices.append(int(match.group(1)))
                    except ValueError:
                        continue
        legal_indices = sorted(set(legal_indices))
        # citations 取前 5 个合法序号
        cited = legal_indices[:5] if legal_indices else []

        # 若上下文含 retrieval_blocked=true 则加告警
        blocked = any(
            isinstance(m, dict)
            and "retrieval_blocked】: true" in (m.get("content") or "")
            for m in messages
        )
        warnings = []
        if blocked:
            warnings.append(
                "涉及关键药物剂量/分级，因依赖图像暂未核查，请查阅指南原件"
            )

        # 构造 9 段 Markdown（每节 2-3 条要点；缺资料段落写占位）
        cite_str = "".join(f"[{n}]" for n in cited[:2]) if cited else ""
        report_md = (
            "### 【病例综合摘要】\n"
            "- 中老年患者以胸闷、活动后气促主诉入院。\n"
            f"- 既往高血压 3 年，规律服药控制不详。{cite_str}\n\n"
            "### 【主要问题列表】\n"
            "- 胸闷伴气促（考虑心源性）。\n"
            "- 高血压未达标。\n"
            "- 心电图窦性心律不齐 + 胸片双肺纹理增多。\n\n"
            "### 【风险分层与危急提示】\n"
            "- 心血管高危，建议 24h 内完成 BNP 与心脏超声评估。\n"
            "- 若出现急性胸痛或血压 >180/110 mmHg 立即急诊处理。\n\n"
            "### 【建议诊断方向】\n"
            f"- 冠心病、心功能不全待排。{cite_str}\n"
            "- 高血压 2 级（很高危）。\n"
            "- 呼吸道慢性病待排。\n\n"
            "### 【建议检查与补充资料】\n"
            "- 心脏超声、BNP、动态心电图。\n"
            "- 胸部 CT 平扫（若胸片提示可疑病灶）。\n\n"
            "### 【初步治疗与处置建议】\n"
            f"- 血压监测并优化降压方案，目标 <130/80 mmHg。{cite_str}\n"
            "- 严密观察出入量与体重变化。\n\n"
            "### 【转诊/分级救治建议】\n"
            "- 心内科门诊 1 周内随访。\n"
            "- 出现胸痛加重或呼吸困难需急诊。\n\n"
            "### 【待确认项】\n"
            "- 服用降压药具体品种与剂量不详，需补充用药史。\n"
            "- 无近期检验数据核对肾功能。\n\n"
            "### 【不确定性声明】\n"
            "- 本方案基于当前已有资料生成，最终决策请结合临床。\n"
        )

        data = {
            "report_md": report_md,
            "citations": cited,
            "warnings": warnings,
        }
        return FakeLLMResponse(
            content=json.dumps(data, ensure_ascii=False),
            data=data,
        )

    def _critique_response(self, call_index: int) -> FakeLLMResponse:
        if call_index == 1:
            # 演示外环回调
            data = {
                "passed": False,
                "severity": "warn",
                "issues": ["建议进一步检索心衰急性加重与既往高血压合并的诊疗指南"],
                "guidance": "在下一次 RAG 检索中叠加 '心力衰竭 急性加重' 标签",
                "reroute_to": "rag_query",
                "add_tags": ["心力衰竭", "急性加重"],
                "invalid_citations": [],
                "triggers_human_review": False,
                "human_review_reason": None,
            }
        else:
            data = {
                "passed": True,
                "severity": "info",
                "issues": [],
                "guidance": "",
                "reroute_to": None,
                "add_tags": [],
                "invalid_citations": [],
                "triggers_human_review": False,
                "human_review_reason": None,
            }
        return FakeLLMResponse(
            content=json.dumps(data, ensure_ascii=False),
            data=data,
        )


class FakeRAGRetrieveResult:
    def __init__(self, *, query_id: str, query_text: str, tags: List[str], items):
        self.query_id = query_id
        self.query_text = query_text
        self.tags = tags
        self.top_k = len(items)
        self.items = items
        self.retrieval_blocked = any(i.retrieval_blocked for i in items)
        self.dropped = 0
        self.latency_ms = 3
        self.attempts = 1
        self.request_id = "rag_mock_" + uuid.uuid4().hex[:6]
        self.raw = None
        self.hit_count = len(items)
        self.blocked_count = sum(1 for i in items if i.retrieval_blocked)


class FakeRAGClient:
    def __init__(self):
        self._call_count = 0

    async def retrieve(
        self,
        *,
        query_text: str,
        tags=None,
        top_k=None,
        query_id=None,
        purpose=None,
        include_raw: bool = False,
    ):
        from backend.core.state import EvidenceItem

        self._call_count += 1
        qid = query_id or f"q_mock_{self._call_count}"

        items = [
            EvidenceItem(
                evidence_id=f"mock_ev_hf_{self._call_count}_1",
                source_title="中国心力衰竭诊断和治疗指南 2024",
                snippet="对于伴发心力衰竭的高血压患者，首选 ACEI/ARB 与利尿剂联用...",
                grade="A1",
                # 首次查询演示 blocked
                retrieval_blocked=(self._call_count == 1),
                blocked_reason="依赖表格 3.2" if self._call_count == 1 else None,
                score=0.91,
                query_id=qid,
            ),
            EvidenceItem(
                evidence_id=f"mock_ev_htn_{self._call_count}_2",
                source_title="中国高血压防治指南 2024",
                snippet="血压 2 级伴高危患者应严格控制在 130/80 mmHg 以下...",
                grade="A1",
                retrieval_blocked=False,
                score=0.87,
                query_id=qid,
            ),
            EvidenceItem(
                evidence_id=f"mock_ev_ecg_{self._call_count}_3",
                source_title="临床心电图学（第 6 版）",
                snippet="窦性心律不齐多与呼吸周期相关，一般无病理意义...",
                grade="A2",
                retrieval_blocked=False,
                score=0.72,
                query_id=qid,
            ),
        ]
        return FakeRAGRetrieveResult(
            query_id=qid,
            query_text=query_text,
            tags=list(tags or []),
            items=items,
        )

    async def retrieve_many(self, queries, concurrency=4, purpose=None):
        return [await self.retrieve(**q) for q in queries]

    async def aclose(self):
        pass


def _install_llm_mock() -> None:
    """只把 LLM 客户端替换为 fake，RAG 保持原样（真调 UltraRAG）。"""

    from backend.utils import llm_client as _llm_mod

    fake_llm = FakeLLMClient()

    async def _get_llm_client():
        return fake_llm

    def _get_llm_client_sync():
        return fake_llm

    _llm_mod._client_singleton = fake_llm  # type: ignore[attr-defined]
    _llm_mod.get_llm_client = _get_llm_client  # type: ignore[assignment]
    _llm_mod.get_llm_client_sync = _get_llm_client_sync  # type: ignore[assignment]


def _install_rag_mock() -> None:
    """只把 RAG 客户端替换为 fake，LLM 保持原样（真调 vLLM）。"""

    from backend.utils import rag_client as _rag_mod

    fake_rag = FakeRAGClient()

    async def _get_rag_client():
        return fake_rag

    def _get_rag_client_sync():
        return fake_rag

    _rag_mod._client_singleton = fake_rag  # type: ignore[attr-defined]
    _rag_mod.get_rag_client = _get_rag_client  # type: ignore[assignment]
    _rag_mod.get_rag_client_sync = _get_rag_client_sync  # type: ignore[assignment]


def _install_mocks() -> None:
    """把 llm_client / rag_client 的 factory 都替换为 fake。

    必须在导入 workflow / agents **之前** 完成，否则 lru_cache 会
    抓住真实实例。这里我们直接改 module 级全局。
    """

    _install_llm_mock()
    _install_rag_mock()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
async def _run(args: argparse.Namespace) -> int:
    # 1) 日志配置
    if args.log_format:
        os.environ["APP_LOG_FORMAT"] = args.log_format
    from backend.utils.logger import configure_logging, get_logger, log_context
    configure_logging(force=True)
    log = get_logger("scripts.run_from_data")

    # 2) 目录准备
    data_dir = Path(args.data_dir).resolve()
    if not data_dir.exists() or not data_dir.is_dir():
        log.error("data_dir not found", extra={"data_dir": str(data_dir)})
        return 2
    patient_id = args.patient_id or data_dir.name

    # 3) 组 bundle
    bundle = _build_bundle_from_dirs(patient_id=patient_id, root=data_dir)
    if (len(bundle.xml_documents) + len(bundle.dicom_series) + len(bundle.ecg_records)) == 0:
        log.error("empty bundle; nothing to run")
        return 3

    # 4) 解析客户端模式（LLM 与 RAG 独立开关）
    llm_mode, rag_mode = _resolve_modes(args)
    if llm_mode == "mock":
        _install_llm_mock()
    if rag_mode == "mock":
        _install_rag_mock()
    log.warning(
        "client modes resolved",
        extra={"llm_mode": llm_mode, "rag_mode": rag_mode},
    )
    if llm_mode == "live":
        from backend.core.config import get_settings
        log.info("LLM live target", extra={"endpoint": get_settings().llm.base_url,
                                             "model": get_settings().llm.model_name})
    if rag_mode == "live":
        from backend.core.config import get_settings
        log.info("RAG live target", extra={"endpoint": get_settings().rag.base_url})

    # 5) 编译 workflow 并运行
    from backend.core.workflow import build_workflow, run_workflow, summarize_final_state
    graph = build_workflow(checkpointer=None)

    trace_id = args.trace_id or ("t_" + uuid.uuid4().hex[:12])
    with log_context(trace_id=trace_id, patient_id=patient_id):
        log.info("workflow start",
                 extra={"llm_mode": llm_mode, "rag_mode": rag_mode})
        final_state = await run_workflow(
            patient_id=patient_id,
            raw_data=bundle,
            trace_id=trace_id,
            compiled_graph=graph,
        )

    # 6) 摘要
    summary = summarize_final_state(final_state)
    summary["llm_mode"] = llm_mode
    summary["rag_mode"] = rag_mode
    log.info("workflow summary", extra=summary)

    print("\n=========== WORKFLOW SUMMARY ===========")
    print(f"llm_mode = {llm_mode} / rag_mode = {rag_mode}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    draft = final_state.get("report_draft")
    if draft is not None:
        print("\n=========== DIAGNOSIS REPORT (9 段) ===========")
        # 优先打新 9 段 markdown；缺失时回退到旧 SOAP 4 字段
        if getattr(draft, "report_md", "") and getattr(draft, "sections_md", None):
            print(draft.report_md)
        else:
            print("Subjective : ", draft.subjective)
            print("Objective  : ", draft.objective)
            print("Assessment : ", draft.assessment)
            print("Plan       : ", draft.plan)
        print("\n----- meta -----")
        print("Citations  : ", draft.citations)
        print("Warnings   : ", draft.warnings)
        print("Fallback   : ", draft.fallback_level)

    # 7) 可选 dump
    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        from backend.core.state import snapshot
        payload = {
            "summary": summary,
            "state": snapshot(final_state, include_raw=False),
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        log.info("state dumped", extra={"out": str(out_path)})
        print(f"\n>>> dumped to {out_path}")

    return 0


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Run the med-mas workflow against a patient bundle under data/",
    )
    p.add_argument(
        "--data-dir",
        default="data/FA001/110000_01_01_0001",
        help="Patient bundle directory (contains 文书资料/检查报告/... subdirs)",
    )
    p.add_argument("--patient-id", default=None, help="override patient id (defaults to dir name)")
    p.add_argument("--trace-id", default=None, help="override trace_id")
    p.add_argument(
        "--mode",
        choices=("mock", "live"),
        default=None,
        help="快捷模式：mock=LLM/RAG 都 mock；live=都真调。"
             "若同时给了 --llm/--rag，后者优先。默认 mock。",
    )
    p.add_argument(
        "--llm",
        choices=("mock", "live"),
        default=None,
        help="LLM 客户端模式。live 会真调 122B（LLM_API_BASE）。"
             "默认继承 --mode，或 mock。",
    )
    p.add_argument(
        "--rag",
        choices=("mock", "live"),
        default=None,
        help="RAG 客户端模式。live 会真调 UltraRAG（RAG_API_BASE）。"
             "默认继承 --mode，或 mock。",
    )
    p.add_argument("--out", default=None, help="dump final state snapshot to this JSON file")
    p.add_argument("--log-format", choices=("human", "json"), default=None,
                   help="override APP_LOG_FORMAT (default: json in prod, human in tty)")
    return p


def _resolve_modes(args: argparse.Namespace) -> tuple:
    """把 --mode / --llm / --rag 汇总为最终 (llm_mode, rag_mode)。

    优先级：``--llm/--rag`` > ``--mode`` > 默认 mock。
    """

    default_mode = args.mode or "mock"
    llm_mode = args.llm or default_mode
    rag_mode = args.rag or default_mode
    return llm_mode, rag_mode


def main() -> int:
    args = _build_argparser().parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
