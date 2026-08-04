"""
backend.agents.orchestrator_agent
---------------------------------

主路由智能体。对标 ARCHITECTURE.md §三与 §2.1 L1 输入围栏：

    "Orchestrator Agent（主路由智能体）：
        - 接收标准输入。
        - 维护全局上下文 PatientState（包含：原始数据、中间特征、
          检索证据、最终报告、报错日志）。"

    L1 输入围栏：
        - 脱敏校验：强制拦截并清除传入 XML 或影像中未清洗干净的患者隐私信息。
        - 意图边界：识别并拒绝与医疗诊断无关的 Prompt 注入攻击。

节点职责
~~~~~~~~
1. 校验 :class:`PatientState.raw_data` 非空且形态合法（不做深度解析，
   避免与 parsers 层职责重叠）。
2. **执行 L1 输入围栏**（:mod:`backend.rules.security_filters`）：
   - 全量 PII 脱敏，并把脱敏后的 bundle 覆盖 State.raw_data；
   - Prompt 注入 severity=block 时直接进入 human_review。
3. 完成 ``status: created -> ingested`` 转移，写入 ``updated_at``。
4. 若原始数据严重缺失，写 :class:`ErrorLog` 并直接置
   ``human_review_needed=True``，让 workflow 提前跳转到人机协同。

本节点 **不** 调用 122B 与 RAG，是纯 Python 逻辑；因此不涉及重试或降级。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List

from backend.core.config import get_settings
from backend.core.event_bus import publish_event
from backend.core.state import (
    ErrorLog,
    PatientState,
    RawDataBundle,
    RawEcgRecord,
    make_error,
)
from backend.parsers.dicom_parser import convert_bundle
from backend.parsers.ecg_parser import (
    _merge_signal_and_image,
    render_ecg_from_xml_as_image,
    render_ecg_from_xml_as_signal,
)
from backend.rules.security_filters import scrub_bundle
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)

NODE_NAME = "orchestrator"


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def orchestrator_node(state: PatientState) -> Dict[str, Any]:
    """LangGraph 入口节点。

    Returns
    -------
    dict:
        partial state。至少包含 ``status`` 与 ``updated_at``；若发现问题
        另外追加 ``errors``、``human_review_needed``、``human_review_reason``；
        L1 脱敏后会覆盖 ``raw_data``。
    """

    token = bind_context(
        node=NODE_NAME,
        agent="orchestrator_agent",
        patient_id=state.get("patient_id"),
        trace_id=state.get("trace_id"),
    )
    try:
        patient_id = state.get("patient_id")
        raw_data = state.get("raw_data")

        logger.info(
            "orchestrator.begin",
            extra={
                "has_raw_data": raw_data is not None,
                "raw_data_type": type(raw_data).__name__ if raw_data else None,
            },
        )
        publish_event("orchestrator.begin", {})

        # ---- 校验：raw_data 必须存在且为 RawDataBundle -----------------
        if raw_data is None or not isinstance(raw_data, RawDataBundle):
            logger.error(
                "orchestrator.raw_data missing or malformed",
                extra={"raw_data_type": type(raw_data).__name__ if raw_data else None},
            )
            return {
                "status": "failed",
                "updated_at": _utcnow_iso(),
                "human_review_needed": True,
                "human_review_reason": "orchestrator: raw_data missing",
                "errors": [
                    make_error(
                        where=NODE_NAME,
                        kind="RawDataMissing",
                        message="raw_data is None or not RawDataBundle",
                        severity="critical",
                        context={"patient_id": patient_id},
                    )
                ],
            }

        n_xml = len(raw_data.xml_documents)
        n_dicom = len(raw_data.dicom_series)
        n_ecg = len(raw_data.ecg_records)
        total = n_xml + n_dicom + n_ecg

        logger.info(
            "orchestrator.raw_data summary",
            extra={
                "n_xml": n_xml,
                "n_dicom": n_dicom,
                "n_ecg": n_ecg,
                "intake_meta_keys": list(raw_data.intake_meta.keys()),
            },
        )

        # ---- 全量缺失：直接进入 human review ---------------------------
        if total == 0:
            logger.error("orchestrator.no data at all")
            return {
                "status": "failed",
                "updated_at": _utcnow_iso(),
                "human_review_needed": True,
                "human_review_reason": "orchestrator: empty raw data",
                "errors": [
                    make_error(
                        where=NODE_NAME,
                        kind="EmptyRawData",
                        message="patient bundle contains no xml/dicom/ecg",
                        severity="critical",
                        context={"patient_id": patient_id},
                    )
                ],
            }

        # ---- L1 输入围栏：PII 脱敏 + Prompt 注入检测 ------------------
        soft_errors: List[ErrorLog] = []
        try:
            scrubbed, scrub_report = scrub_bundle(raw_data)
        except Exception as exc:  # noqa: BLE001
            logger.exception("orchestrator.L1 scrub crashed")
            return {
                "status": "failed",
                "updated_at": _utcnow_iso(),
                "human_review_needed": True,
                "human_review_reason": "orchestrator: L1 scrub crashed",
                "errors": [
                    make_error(
                        where=NODE_NAME,
                        kind="L1ScrubCrash",
                        message=f"{type(exc).__name__}: {str(exc)[:200]}",
                        severity="critical",
                    )
                ],
            }

        logger.info(
            "orchestrator.L1 done",
            extra={
                "pii_total": scrub_report.pii_total,
                "pii_by_kind": scrub_report.pii_by_kind,
                "injection_block_count": scrub_report.injection.block_count,
                "injection_warn_count": scrub_report.injection.warn_count,
                "is_safe": scrub_report.is_safe,
            },
        )

        # 命中的 PII 只做审计，不阻断（架构文档：清除即可）。
        if scrub_report.pii_total > 0:
            soft_errors.append(
                make_error(
                    where=NODE_NAME,
                    kind="PIIRedacted",
                    message=f"redacted {scrub_report.pii_total} PII item(s) in raw data",
                    severity="warn",
                    context={"pii_by_kind": scrub_report.pii_by_kind},
                )
            )

        # 命中的 Prompt 注入告警都记入 errors；block 级别直接拒绝。
        for m in scrub_report.injection.matches:
            soft_errors.append(
                make_error(
                    where=NODE_NAME,
                    kind=f"PromptInjection.{m.severity}",
                    message=f"{m.rule}: {m.description}",
                    severity="critical" if m.severity == "block" else "warn",
                    context={"rule": m.rule, "excerpt": m.excerpt},
                )
            )

        if not scrub_report.is_safe:
            logger.error(
                "orchestrator.L1 injection blocked",
                extra={"block_count": scrub_report.injection.block_count},
            )
            return {
                "status": "failed",
                "updated_at": _utcnow_iso(),
                "human_review_needed": True,
                "human_review_reason": (
                    f"L1 injection block: {scrub_report.injection.block_count} "
                    "critical pattern(s) detected in raw input"
                ),
                "errors": soft_errors,
            }

        # ---- 部分缺失：不阻塞，但记录 warn ------------------------------
        if n_xml == 0:
            soft_errors.append(
                make_error(
                    where=NODE_NAME,
                    kind="MissingXml",
                    message="no XML document present; SOAP subjective may be weak",
                    severity="warn",
                )
            )
        # DICOM / ECG 缺失是常态，不写 error，仅日志留痕。

        # ---- DICOM 转换（生成 PNG + 元信息 caption）---------------------
        # 每个 RawDicomSeries.source_path 指向它所在的目录（X光/ 或 超声影像/）；
        # 按 source_path 分组分别调 convert_bundle，避免漏掉不同模态的 series
        pending_by_src: Dict[str, List[int]] = {}
        for i, s in enumerate(scrubbed.dicom_series):
            if s.image_assets or not s.source_path:
                continue
            pending_by_src.setdefault(s.source_path, []).append(i)

        if pending_by_src:
            logger.info(
                "orchestrator.dicom_conversion begin",
                extra={
                    "n_src_dirs": len(pending_by_src),
                    "src_dirs": list(pending_by_src.keys()),
                    "n_series_pending": sum(len(v) for v in pending_by_src.values()),
                },
            )
            publish_event("orchestrator.dicom.begin", {
                "n_src_dirs": len(pending_by_src),
                "n_series_pending": sum(len(v) for v in pending_by_src.values()),
            })
            new_dicom_series = list(scrubbed.dicom_series)
            n_touched = 0
            for src_idx, src_dir in enumerate(pending_by_src.keys(), start=1):
                # 广播「开始处理某个 src_dir」+ 目录名（便于前端展示"超声影像 1/2 转换中…"）
                src_label = src_dir.rstrip("/").split("/")[-1] or src_dir
                publish_event("orchestrator.dicom.src.begin", {
                    "idx": src_idx,
                    "total": len(pending_by_src),
                    "src_dir": src_dir,
                    "label": src_label,
                    "n_series": len(pending_by_src[src_dir]),
                })
                try:
                    # convert_bundle 内部会跑 PIL/ffmpeg（US 视频编码非常耗时），
                    # 若直接同步调用会 block 整个 event loop 让 SSE 事件全部
                    # 排队等待。用 asyncio.to_thread 卸载到线程池，SSE 心跳与
                    # 其他事件不受影响。convert_bundle 是纯函数（不 touch
                    # ContextVar 等 asyncio 相关），线程安全。
                    converted = await asyncio.to_thread(
                        convert_bundle,
                        src_dir,
                        patient_id=str(patient_id or "unknown"),
                        force=False,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "orchestrator.dicom_conversion crashed for src_dir",
                        extra={"src_dir": src_dir},
                    )
                    publish_event("orchestrator.dicom.src.done", {
                        "idx": src_idx,
                        "total": len(pending_by_src),
                        "label": src_label,
                        "error": f"{type(exc).__name__}: {str(exc)[:120]}",
                    })
                    soft_errors.append(
                        make_error(
                            where=NODE_NAME,
                            kind="DicomConversionFailed",
                            message=f"{src_dir}: {type(exc).__name__}: {str(exc)[:160]}",
                            severity="warn",
                        )
                    )
                    continue
                converted_map = {s.series_id: s for s in converted}
                touched_this = 0
                # 覆盖对应 series 的资产字段
                for i, s in enumerate(new_dicom_series):
                    if s.source_path != src_dir:
                        continue
                    new_s = converted_map.get(s.series_id)
                    if new_s is None:
                        continue
                    new_dicom_series[i] = s.model_copy(update={
                        "image_assets": new_s.image_assets,
                        "video_assets": new_s.video_assets,
                        "study_uid": new_s.study_uid or s.study_uid,
                        "series_description":
                            new_s.series_description or s.series_description,
                        "manufacturer": new_s.manufacturer or s.manufacturer,
                    })
                    n_touched += 1
                    touched_this += 1
                publish_event("orchestrator.dicom.src.done", {
                    "idx": src_idx,
                    "total": len(pending_by_src),
                    "label": src_label,
                    "n_series_touched": touched_this,
                })

            scrubbed = scrubbed.model_copy(update={"dicom_series": new_dicom_series})

            logger.info(
                "orchestrator.dicom_conversion done",
                extra={
                    "n_series_touched": n_touched,
                    "n_images_total": sum(len(s.image_assets) for s in new_dicom_series),
                    "n_videos_total": sum(len(s.video_assets) for s in new_dicom_series),
                },
            )
            publish_event("orchestrator.dicom.done", {
                "n_series_touched": n_touched,
                "n_images_total": sum(len(s.image_assets) for s in new_dicom_series),
                "n_videos_total": sum(len(s.video_assets) for s in new_dicom_series),
            })

        # ---- ECG 双模式渲染（signal 数字 / image 12-lead PNG）-----------
        # 触发条件：aECG XML 记录（source_path 以 .xml 结尾）且尚未挂 signal_artifact
        # 与 image_assets。按 EcgProcessingSettings.render_mode 决定生成哪一路。
        ecg_settings = get_settings().ecg
        ecg_mode = (ecg_settings.render_mode or "both").lower()
        pending_ecg: List[int] = []
        for i, rec in enumerate(scrubbed.ecg_records):
            if not rec.source_path or not rec.source_path.lower().endswith(".xml"):
                continue
            if rec.signal_artifact is not None or rec.image_assets:
                continue
            pending_ecg.append(i)

        if pending_ecg and ecg_mode in {"signal", "image", "both"}:
            logger.info(
                "orchestrator.ecg_rendering begin",
                extra={
                    "n_pending": len(pending_ecg),
                    "mode": ecg_mode,
                    "output_dir": ecg_settings.output_dir,
                },
            )
            publish_event("orchestrator.ecg.begin", {
                "n_pending": len(pending_ecg),
                "mode": ecg_mode,
            })
            new_ecg_records: List[RawEcgRecord] = list(scrubbed.ecg_records)
            n_ecg_touched = 0
            for pos, i in enumerate(pending_ecg, start=1):
                rec = new_ecg_records[i]
                publish_event("orchestrator.ecg.rec.begin", {
                    "idx": pos, "total": len(pending_ecg),
                    "record_id": getattr(rec, "record_id", None),
                })
                signal_rendered = None
                image_rendered = None
                if ecg_mode in {"signal", "both"}:
                    try:
                        # signal 渲染是 numpy/scipy 计算，同样 to_thread
                        signal_rendered = await asyncio.to_thread(
                            render_ecg_from_xml_as_signal, rec.source_path,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.exception(
                            "orchestrator.ecg signal render crashed",
                            extra={"path": rec.source_path},
                        )
                        soft_errors.append(
                            make_error(
                                where=NODE_NAME,
                                kind="EcgSignalRenderFailed",
                                message=f"{rec.source_path}: {type(exc).__name__}: {str(exc)[:160]}",
                                severity="warn",
                            )
                        )
                if ecg_mode in {"image", "both"}:
                    try:
                        # matplotlib 绘图，同样 to_thread
                        image_rendered = await asyncio.to_thread(
                            render_ecg_from_xml_as_image,
                            rec.source_path,
                            patient_id=str(patient_id or "unknown"),
                            force=False,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.exception(
                            "orchestrator.ecg image render crashed",
                            extra={"path": rec.source_path},
                        )
                        soft_errors.append(
                            make_error(
                                where=NODE_NAME,
                                kind="EcgImageRenderFailed",
                                message=f"{rec.source_path}: {type(exc).__name__}: {str(exc)[:160]}",
                                severity="warn",
                            )
                        )

                # 走 ecg_parser._merge_signal_and_image 得到 bimodal 记录
                # （record_id / source_kind / render_mode 一并规范化），再把结果
                # 中的新字段（signal_artifact / image_assets / summary）灌回原
                # RawEcgRecord，**保留原 record_id 与 source_path 供上游追溯**。
                if signal_rendered is None and image_rendered is None:
                    continue
                merged = _merge_signal_and_image(
                    signal_rendered, image_rendered, mode=ecg_mode,
                )
                if merged is None:
                    continue

                update: Dict[str, Any] = {}
                if merged.signal_artifact is not None:
                    update["signal_artifact"] = merged.signal_artifact
                if merged.image_assets:
                    update["image_assets"] = list(merged.image_assets)
                if not update:
                    continue

                # 合并 summary：以 merged.summary 为主（已含 render_mode /
                # source_kind=aecg_xml_bimodal 等规范字段），叠加原 summary
                # 里已有的领域信息（例如 orchestrator 前置补的字段）。
                merged_summary = dict(rec.summary or {})
                merged_summary.update(merged.summary or {})
                update["summary"] = merged_summary

                new_ecg_records[i] = rec.model_copy(update=update)
                n_ecg_touched += 1
                publish_event("orchestrator.ecg.rec.done", {
                    "idx": pos, "total": len(pending_ecg),
                    "record_id": getattr(rec, "record_id", None),
                })

            scrubbed = scrubbed.model_copy(update={"ecg_records": new_ecg_records})

            logger.info(
                "orchestrator.ecg_rendering done",
                extra={
                    "n_touched": n_ecg_touched,
                    "n_with_signal": sum(
                        1 for r in new_ecg_records if r.signal_artifact is not None
                    ),
                    "n_with_images": sum(
                        1 for r in new_ecg_records if r.image_assets
                    ),
                    "mode": ecg_mode,
                },
            )
            publish_event("orchestrator.ecg.done", {
                "n_touched": n_ecg_touched,
                "mode": ecg_mode,
            })

        logger.info(
            "orchestrator.done",
            extra={
                "next_status": "ingested",
                "soft_error_count": len(soft_errors),
                "soft_error_kinds": sorted({e.kind for e in soft_errors}),
            },
        )
        publish_event("orchestrator.done", {
            "soft_error_count": len(soft_errors),
        })

        result: Dict[str, Any] = {
            "status": "ingested",
            "updated_at": _utcnow_iso(),
            # 覆盖 raw_data 为脱敏版本；后续所有 Agent 都只能看到清洗过的数据。
            "raw_data": scrubbed,
        }
        if soft_errors:
            result["errors"] = soft_errors
        return result
    finally:
        reset_context(token)


__all__ = ["orchestrator_node", "NODE_NAME"]
