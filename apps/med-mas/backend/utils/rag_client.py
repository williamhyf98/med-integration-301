"""
backend.utils.rag_client
------------------------

UltraRAG 的 **唯一** 出站入口。对标 ARCHITECTURE.md §2.1 与 §2.3：

- 与 :class:`LLMClient` 对称的 3 次指数退避重试（1s / 3s / 7s + jitter）。
- 强制解析 ``evidence_id`` 与 ``retrieval_blocked``，作为 L2 围栏钩子。
- 任何解析异常都会写日志并回退成空结果 + errors，绝不静默吞掉。

铁律
~~~~
1. 业务代码禁止直接 ``httpx.post("http://127.0.0.1:8100/...")``；
   所有 RAG 调用统一走 :class:`RAGClient`。
2. 本模块不含任何业务查询 prompt；查询文本与 tags 由
   ``agents.rag_query_agent`` 组装后传入。
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, Iterable, List, Optional, Sequence

import httpx

from backend.core.config import RAGSettings, RetrySettings, get_settings
from backend.core.state import EvidenceItem
from backend.utils.logger import bind_context, get_logger, reset_context

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class RAGError(Exception):
    """RAG 相关错误的基类。"""


class RAGRetryExhaustedError(RAGError):
    """重试预算耗尽仍未成功。"""


class RAGBadRequestError(RAGError):
    """4xx 类不可重试错误。"""


class RAGResponseError(RAGError):
    """RAG 返回了不符合协议的载荷。"""


# ---------------------------------------------------------------------------
# 结果载体
# ---------------------------------------------------------------------------
@dataclass
class RAGRetrieveResult:
    """一次 ``retrieve`` 调用的完整结果。

    Attributes
    ----------
    query_id:
        对应的 :class:`backend.core.state.RAGQuery.query_id`。
    query_text / tags / top_k:
        本次请求的关键入参，便于日志与回归。
    items:
        已经通过校验的 :class:`EvidenceItem` 列表。
    retrieval_blocked:
        只要 ``items`` 中任何一条 ``retrieval_blocked=True`` 即为 True。
        RAG Query Agent 会据此把 State 的同名字段置 True，
        并触发 §2.1 L2 围栏文案。
    dropped:
        因缺失 evidence_id 或字段非法而被丢弃的条目数（写日志）。
    latency_ms / attempts / request_id:
        观测指标。
    raw:
        原始响应字典，仅调试模式下需要时保留。
    """

    query_id: str
    query_text: str
    tags: List[str]
    top_k: int
    items: List[EvidenceItem]
    retrieval_blocked: bool
    dropped: int
    latency_ms: int
    attempts: int
    request_id: str
    raw: Optional[Dict[str, Any]] = None

    @property
    def hit_count(self) -> int:
        return len(self.items)

    @property
    def blocked_count(self) -> int:
        return sum(1 for it in self.items if it.retrieval_blocked)


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------
# 允许重试的异常集合：网络层瞬时错误 + 5xx。
_RETRIABLE_HTTPX = (
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
)


class RAGClient:
    """UltraRAG 唯一入口。协程安全（内部使用 ``httpx.AsyncClient``）。"""

    def __init__(
        self,
        *,
        rag_settings: Optional[RAGSettings] = None,
        retry_settings: Optional[RetrySettings] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        settings = get_settings()
        self._rag = rag_settings or settings.rag
        self._retry = retry_settings or settings.retry
        self._client = httpx.AsyncClient(
            base_url=self._rag.base_url,
            timeout=self._rag.timeout_seconds,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        logger.info(
            "RAGClient initialized",
            extra={
                "base_url": self._rag.base_url,
                "retrieve_path": self._rag.retrieve_path,
                "timeout_s": self._rag.timeout_seconds,
                "default_top_k": self._rag.top_k,
                "max_attempts": self._retry.max_attempts,
                "backoff": self._retry.backoff_delays_seconds,
            },
        )

    # ------------------------------------------------------------------
    # 主入口：单次 retrieve
    # ------------------------------------------------------------------
    async def retrieve(
        self,
        *,
        query_text: str,
        tags: Optional[Sequence[str]] = None,
        top_k: Optional[int] = None,
        query_id: Optional[str] = None,
        purpose: Optional[str] = None,
        include_raw: bool = False,
    ) -> RAGRetrieveResult:
        """一次同步阻塞的 RAG 检索调用。

        Parameters
        ----------
        query_text:
            由 RAG Query Agent 组装的查询文本。
        tags:
            附加标签（例如 Critique 回调时叠加的 ``"肝功能不全"``）。
        top_k:
            返回条数上限；默认取配置。
        query_id:
            上游 RAGQuery.query_id；缺省则本地生成，供日志追踪。
        purpose:
            自由文本标签，仅用于日志分类（例如 ``"initial_search"``）。
        include_raw:
            是否在结果中保留原始响应（调试用，默认关闭以节省内存）。
        """

        tags_list: List[str] = list(tags or [])
        k = top_k or self._rag.top_k
        request_id = "rag_" + uuid.uuid4().hex[:10]
        qid = query_id or ("q_" + uuid.uuid4().hex[:8])

        payload = self._build_request_body(
            query_text=query_text,
            tags=tags_list,
            top_k=k,
        )

        token = bind_context(rag_request_id=request_id, rag_query_id=qid)
        try:
            logger.info(
                "rag.retrieve begin",
                extra={
                    "purpose": purpose or "retrieve",
                    "query_head": query_text[:200],
                    "query_len": len(query_text),
                    "tags": tags_list,
                    "top_k": k,
                    "url": self._rag.retrieve_path,
                    "request_style": self._rag.request_style,
                    "response_style": self._rag.response_style,
                },
            )
            t0 = time.perf_counter()
            data, attempts = await self._call_with_retry(
                method="POST",
                url=self._rag.retrieve_path,
                json_body=payload,
                request_id=request_id,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)

            items, dropped = self._parse_items(
                data, request_id=request_id, query_text=query_text,
            )
            any_blocked = any(it.retrieval_blocked for it in items)
            for it in items:
                # 打上查询归属，供 State 层追溯
                if not it.query_id:
                    it.query_id = qid

            logger.info(
                "rag.retrieve ok",
                extra={
                    "attempts": attempts,
                    "latency_ms": latency_ms,
                    "hit_count": len(items),
                    "dropped": dropped,
                    "blocked_count": sum(1 for it in items if it.retrieval_blocked),
                    "grades": _grade_histogram(items),
                    "any_blocked": any_blocked,
                },
            )
            return RAGRetrieveResult(
                query_id=qid,
                query_text=query_text,
                tags=tags_list,
                top_k=k,
                items=items,
                retrieval_blocked=any_blocked,
                dropped=dropped,
                latency_ms=latency_ms,
                attempts=attempts,
                request_id=request_id,
                raw=data if include_raw else None,
            )
        finally:
            reset_context(token)

    # ------------------------------------------------------------------
    # 便捷入口：多个查询并发
    # ------------------------------------------------------------------
    async def retrieve_many(
        self,
        queries: Iterable[Dict[str, Any]],
        *,
        concurrency: int = 4,
        purpose: Optional[str] = None,
    ) -> List[RAGRetrieveResult]:
        """并发执行多次 retrieve。

        每个 ``queries`` 元素形如：
        ``{"query_text": "...", "tags": [...], "top_k": 6, "query_id": "q1"}``

        并发度受 ``concurrency`` 限制，避免打爆 RAG 服务。
        """

        semaphore = asyncio.Semaphore(concurrency)

        async def _one(spec: Dict[str, Any]) -> RAGRetrieveResult:
            async with semaphore:
                return await self.retrieve(
                    query_text=spec["query_text"],
                    tags=spec.get("tags"),
                    top_k=spec.get("top_k"),
                    query_id=spec.get("query_id"),
                    purpose=purpose,
                )

        tasks: List[Awaitable[RAGRetrieveResult]] = [_one(q) for q in queries]
        results: List[RAGRetrieveResult] = []
        for coro in asyncio.as_completed(tasks):
            try:
                results.append(await coro)
            except Exception as exc:  # noqa: BLE001
                # 单条失败不影响其他并发查询；此处仅记录，不重抛。
                # RAG Query Agent 需要检查 hit_count/errors 决定是否触发 human_review。
                logger.exception(
                    "rag.retrieve_many one task failed",
                    extra={"exc_type": type(exc).__name__},
                )
        return results

    # ------------------------------------------------------------------
    # 内部：统一的 HTTP 重试壳
    # ------------------------------------------------------------------
    async def _call_with_retry(
        self,
        *,
        method: str,
        url: str,
        json_body: Dict[str, Any],
        request_id: str,
    ) -> tuple[Dict[str, Any], int]:
        max_attempts = self._retry.max_attempts
        last_exc: Optional[BaseException] = None

        for attempt in range(1, max_attempts + 1):
            token = bind_context(attempt=attempt)
            try:
                resp = await self._client.request(method, url, json=json_body)
                # 5xx 视为可重试；4xx 视为业务/调用错误立即失败。
                if 500 <= resp.status_code < 600:
                    raise _Retriable5xx(
                        f"[{request_id}] RAG {resp.status_code}: {resp.text[:200]}"
                    )
                if 400 <= resp.status_code < 500:
                    logger.error(
                        "rag.request 4xx non-retriable",
                        extra={
                            "status_code": resp.status_code,
                            "body_head": resp.text[:400],
                        },
                    )
                    raise RAGBadRequestError(
                        f"[{request_id}] RAG {resp.status_code}: {resp.text[:200]}"
                    )
                try:
                    data = resp.json()
                except ValueError as exc:
                    logger.error(
                        "rag.response invalid json",
                        extra={"body_head": resp.text[:400]},
                    )
                    raise RAGResponseError(
                        f"[{request_id}] RAG returned non-JSON payload"
                    ) from exc
                if not isinstance(data, dict):
                    logger.error(
                        "rag.response wrong shape",
                        extra={"type": type(data).__name__},
                    )
                    raise RAGResponseError(
                        f"[{request_id}] RAG payload must be a JSON object"
                    )
                return data, attempt
            except (_Retriable5xx, *_RETRIABLE_HTTPX, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt >= max_attempts:
                    logger.error(
                        "rag.request retries exhausted",
                        extra={
                            "attempts": attempt,
                            "exc_type": type(exc).__name__,
                            "exc": str(exc)[:400],
                        },
                    )
                    break
                delay = self._compute_backoff(attempt - 1)
                logger.warning(
                    "rag.request retriable failure, sleeping",
                    extra={
                        "attempt": attempt,
                        "max_attempts": max_attempts,
                        "delay_s": round(delay, 3),
                        "exc_type": type(exc).__name__,
                        "exc": str(exc)[:400],
                    },
                )
                await asyncio.sleep(delay)
            finally:
                reset_context(token)

        raise RAGRetryExhaustedError(
            f"[{request_id}] RAG retries exhausted after {max_attempts} attempts"
        ) from last_exc

    def _compute_backoff(self, failed_index: int) -> float:
        base = self._retry.get_backoff(failed_index)
        if self._retry.jitter_seconds > 0:
            base += random.uniform(0, self._retry.jitter_seconds)
        return base

    # ------------------------------------------------------------------
    # 请求体构造
    # ------------------------------------------------------------------
    def _build_request_body(
        self,
        *,
        query_text: str,
        tags: List[str],
        top_k: int,
    ) -> Dict[str, Any]:
        """按 :attr:`RAGSettings.request_style` 构造 POST body。

        - ``medras``  (默认): 团队 MedRAS 真实契约
          ``{"query": str, "top_k": int, "max_chars_per_chunk": int}``
        - ``ultrarag``: UltraRAG 官方 retriever_deploy_search 契约
          ``{"query_list": [str], "top_k": int, "query_instruction": str}``
        - ``custom``  : med-mas 自定义契约
          ``{"query": str, "top_k": int, "tags": [str]}``

        ``tags`` 是 med-mas 侧的概念；medras / ultrarag 官方接口都不消费。
        当上游有定制版时会额外附加到 body 里作为 hint。
        """

        style = (self._rag.request_style or "medras").lower()

        if style == "medras":
            body: Dict[str, Any] = {
                "query": query_text,
                "top_k": top_k,
                "max_chars_per_chunk": self._rag.max_chars_per_chunk,
            }
            if tags:
                # 官方 MedRAS 不消费；保留供上游定制版
                body["tags"] = tags
            return body

        if style == "ultrarag":
            body = {
                "query_list": [query_text],
                "top_k": top_k,
                "query_instruction": self._rag.query_instruction or "",
            }
            if tags:
                body["tags"] = tags
            return body

        # custom 契约（向后兼容）
        return {
            "query": query_text,
            "top_k": top_k,
            "tags": tags,
        }

    # ------------------------------------------------------------------
    # 响应解析
    # ------------------------------------------------------------------
    def _parse_items(
        self,
        data: Dict[str, Any],
        *,
        request_id: str,
        query_text: str = "",
    ) -> tuple[List[EvidenceItem], int]:
        """把 RAG 原始返回解析为 :class:`EvidenceItem` 列表。

        依据 :attr:`RAGSettings.response_style` 派发到具体解析器：

        - ``medras``   : MedRAS 团队真实契约（``results`` dict 数组含
          ``chunk_id / text / title / data_layer / retrieval_blocked_by_assets
          / evidence_ids`` 等）
        - ``ultrarag`` : UltraRAG 官方 ``ret_psg`` 字符串二维数组
        - ``custom``   : med-mas 自定义结构化风格（每条 evidence 自带
          ``evidence_id / retrieval_blocked / grade``）
        - ``auto``     : 依次探测 medras → ultrarag → custom
        """

        style = (self._rag.response_style or "auto").lower()

        if style == "medras":
            return self._parse_medras_results(data, request_id=request_id)
        if style == "ultrarag":
            return self._parse_ultrarag_ret_psg(
                data, request_id=request_id, query_text=query_text,
            )
        if style == "custom":
            return self._parse_custom_items(data, request_id=request_id)

        # ---- auto 探测 -------------------------------------------------
        # 1) MedRAS：results 数组中元素含 chunk_id / data_layer / retrieval_blocked_by_assets
        results = data.get("results")
        if isinstance(results, list) and results and isinstance(results[0], dict):
            first = results[0]
            if any(
                k in first
                for k in ("chunk_id", "data_layer", "retrieval_blocked_by_assets", "evidence_ids")
            ):
                return self._parse_medras_results(data, request_id=request_id)

        # 2) UltraRAG: ret_psg 二维列表
        if "ret_psg" in data:
            return self._parse_ultrarag_ret_psg(
                data, request_id=request_id, query_text=query_text,
            )

        # 3) 兜底 custom
        return self._parse_custom_items(data, request_id=request_id)

    def _parse_medras_results(
        self,
        data: Dict[str, Any],
        *,
        request_id: str,
    ) -> tuple[List[EvidenceItem], int]:
        """解析 MedRAS 团队真实响应：

        .. code-block:: json

            {
              "question": "...",
              "top_k": 6,
              "results": [
                {
                  "rank": 1,
                  "score": 0.87,
                  "chunk_id": "chunk_abc",
                  "doc_id": "doc_xyz",
                  "title": "《...指南》",
                  "section_title": "第 3 章 ...",
                  "data_layer": "A1",
                  "evidence_grade": "A",
                  "evidence_quality": "high",
                  "evidence_ids": ["ev_1", "ev_2"],
                  "retrieval_blocked_by_assets": false,
                  "text": "..."
                },
                ...
              ],
              "context": "..."
            }

        字段映射
        ~~~~~~~~
        - ``chunk_id``                       → ``evidence_id`` （主 ID；带 ``mr_`` 前缀标识来源）
        - ``text``                           → ``snippet``
        - ``title``                          → ``source_title``
        - ``data_layer``                     → ``grade`` (A1/A2 等)
        - ``retrieval_blocked_by_assets``    → ``retrieval_blocked``
        - ``score``                          → ``score``
        - ``evidence_ids / doc_id / section_title / rank / evidence_grade /
          evidence_quality``                 → ``metadata``
        """

        raw_items = data.get("results")
        if not isinstance(raw_items, list):
            logger.error(
                "rag.response medras 'results' not a list",
                extra={"got_type": type(raw_items).__name__ if raw_items is not None else "None"},
            )
            raise RAGResponseError(
                f"[{request_id}] MedRAS payload 'results' is not a list"
            )

        parsed: List[EvidenceItem] = []
        dropped = 0
        for idx, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                dropped += 1
                logger.warning(
                    "rag.item medras wrong shape",
                    extra={"idx": idx, "got_type": type(raw).__name__},
                )
                continue

            chunk_id = raw.get("chunk_id")
            if not chunk_id or not isinstance(chunk_id, str):
                dropped += 1
                logger.warning(
                    "rag.item medras missing chunk_id",
                    extra={"idx": idx, "keys": list(raw.keys())},
                )
                continue

            text = raw.get("text") or raw.get("snippet") or ""
            if not str(text).strip():
                dropped += 1
                logger.warning(
                    "rag.item medras empty text",
                    extra={"idx": idx, "chunk_id": chunk_id},
                )
                continue

            # chunk_id 若已带 ur_/ev_/mr_ 前缀则不再重复加
            eid = chunk_id.strip()
            if not any(eid.startswith(prefix) for prefix in ("mr_", "ur_", "ev_", "img_")):
                eid = f"mr_{eid}"

            evidence_ids_raw = raw.get("evidence_ids")
            evidence_ids: List[str] = []
            if isinstance(evidence_ids_raw, list):
                evidence_ids = [str(x) for x in evidence_ids_raw if x]

            blocked = bool(raw.get("retrieval_blocked_by_assets", False))
            blocked_reason = None
            if blocked:
                blocked_reason = str(
                    raw.get("blocked_reason") or "retrieval_blocked_by_assets=true"
                )

            metadata: Dict[str, Any] = {
                "rank": raw.get("rank"),
                "doc_id": raw.get("doc_id"),
                "section_title": raw.get("section_title"),
                "evidence_grade": raw.get("evidence_grade"),
                "evidence_quality": raw.get("evidence_quality"),
                "evidence_ids": evidence_ids,
                "chunk_id": chunk_id.strip(),
            }
            # 拷贝原始 metadata（若有）
            if isinstance(raw.get("metadata"), dict):
                metadata["extra"] = raw["metadata"]
            # 剔除 None 值防止 extra=forbid 报错
            metadata = {k: v for k, v in metadata.items() if v is not None}

            try:
                item = EvidenceItem(
                    evidence_id=eid,
                    source_title=str(raw.get("title") or "MedRAS"),
                    snippet=str(text).strip(),
                    grade=str(raw.get("data_layer")) if raw.get("data_layer") else None,
                    retrieval_blocked=blocked,
                    blocked_reason=blocked_reason,
                    score=_safe_float(raw.get("score")),
                    metadata=metadata,
                )
                parsed.append(item)
            except Exception as exc:  # noqa: BLE001
                dropped += 1
                logger.warning(
                    "rag.item medras parse failed",
                    extra={
                        "idx": idx,
                        "chunk_id": chunk_id,
                        "exc_type": type(exc).__name__,
                        "exc": str(exc)[:200],
                    },
                )

        return parsed, dropped

    def _parse_ultrarag_ret_psg(
        self,
        data: Dict[str, Any],
        *,
        request_id: str,
        query_text: str,
    ) -> tuple[List[EvidenceItem], int]:
        """解析 UltraRAG 官方响应：``{"ret_psg": [[str, str, ...], ...]}``

        我们发起的每次 retrieve 只发一个 query（query_list 长度 1），因此
        ret_psg 应为 ``[[psg1, psg2, ...]]``。为鲁棒，如果收到多批次
        （batch_search 风格），把所有 batch flatten。

        没有 evidence_id / retrieval_blocked / grade 字段；med-mas 侧：
        - evidence_id: ``"ur_" + sha1(passage)[:12]``（稳定、可回溯）
        - retrieval_blocked: False
        - grade: None
        - source_title: "UltraRAG"
        - snippet: 整条 passage 文本
        """

        ret_psg = data.get("ret_psg")
        if not isinstance(ret_psg, list):
            logger.error(
                "rag.response ret_psg not a list",
                extra={"got_type": type(ret_psg).__name__ if ret_psg is not None else "None"},
            )
            raise RAGResponseError(
                f"[{request_id}] RAG ret_psg is not a list"
            )

        # 兼容一维（单 query 直接返回 passages）与二维（每 query 一组 passages）
        flat_passages: List[Any] = []
        if ret_psg and isinstance(ret_psg[0], list):
            for batch in ret_psg:
                if isinstance(batch, list):
                    flat_passages.extend(batch)
        else:
            flat_passages = list(ret_psg)

        parsed: List[EvidenceItem] = []
        dropped = 0
        for idx, psg in enumerate(flat_passages):
            # UltraRAG 一般返回字符串；某些定制版可能返回 dict {"content": ..., "score": ..., ...}
            text: Optional[str] = None
            score: Optional[float] = None
            metadata: Dict[str, Any] = {}
            if isinstance(psg, str):
                text = psg
            elif isinstance(psg, dict):
                # 尽力提取
                text = (
                    psg.get("content")
                    or psg.get("contents")
                    or psg.get("text")
                    or psg.get("snippet")
                )
                score = _safe_float(psg.get("score"))
                metadata = {
                    k: v for k, v in psg.items()
                    if k not in ("content", "contents", "text", "snippet", "score")
                }
            else:
                dropped += 1
                logger.warning(
                    "rag.item ultrarag wrong element type",
                    extra={"idx": idx, "got_type": type(psg).__name__},
                )
                continue

            if not text or not str(text).strip():
                dropped += 1
                logger.warning(
                    "rag.item ultrarag empty passage",
                    extra={"idx": idx},
                )
                continue

            text_str = str(text).strip()
            # 用 sha1 生成稳定 evidence_id
            eid = "ur_" + hashlib.sha1(text_str.encode("utf-8")).hexdigest()[:12]
            item = EvidenceItem(
                evidence_id=eid,
                source_title="UltraRAG",
                snippet=text_str,
                grade=None,
                retrieval_blocked=False,
                blocked_reason=None,
                score=score,
                metadata=metadata,
            )
            parsed.append(item)

        return parsed, dropped

    def _parse_custom_items(
        self,
        data: Dict[str, Any],
        *,
        request_id: str,
    ) -> tuple[List[EvidenceItem], int]:
        """解析 med-mas 自定义风格：dict 数组，每条带 evidence_id/blocked/grade。"""

        # 兼容多种可能的顶层容器字段名。
        raw_items = (
            data.get("results")
            or data.get("items")
            or data.get("evidence")
            or data.get("hits")
            or []
        )
        if not isinstance(raw_items, list):
            logger.error(
                "rag.response items field not a list",
                extra={"got_type": type(raw_items).__name__},
            )
            raise RAGResponseError(
                f"[{request_id}] RAG payload has invalid items shape"
            )

        parsed: List[EvidenceItem] = []
        dropped = 0
        for idx, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                dropped += 1
                logger.warning(
                    "rag.item wrong shape",
                    extra={"idx": idx, "got_type": type(raw).__name__},
                )
                continue
            try:
                evidence_id = raw.get(self._rag.evidence_field)
                if not evidence_id or not isinstance(evidence_id, str):
                    dropped += 1
                    logger.warning(
                        "rag.item missing evidence_id",
                        extra={"idx": idx, "keys": list(raw.keys())},
                    )
                    continue
                blocked_raw = raw.get(self._rag.blocked_field, False)
                blocked = bool(blocked_raw)
                item = EvidenceItem(
                    evidence_id=evidence_id.strip(),
                    source_title=str(raw.get("source_title") or raw.get("title") or "unknown"),
                    snippet=str(raw.get("snippet") or raw.get("text") or ""),
                    grade=raw.get("grade"),
                    retrieval_blocked=blocked,
                    blocked_reason=raw.get("blocked_reason"),
                    score=_safe_float(raw.get("score")),
                    metadata=raw.get("metadata") or {},
                )
                parsed.append(item)
            except Exception as exc:  # noqa: BLE001
                dropped += 1
                logger.warning(
                    "rag.item parse failed",
                    extra={
                        "idx": idx,
                        "exc_type": type(exc).__name__,
                        "exc": str(exc)[:200],
                    },
                )
        return parsed, dropped

    # ------------------------------------------------------------------
    async def aclose(self) -> None:
        logger.info("RAGClient closing")
        await self._client.aclose()


# ---------------------------------------------------------------------------
# 内部：可重试的 5xx 包装异常
# ---------------------------------------------------------------------------
class _Retriable5xx(Exception):
    pass


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _safe_float(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _grade_histogram(items: Sequence[EvidenceItem]) -> Dict[str, int]:
    hist: Dict[str, int] = {}
    for it in items:
        key = (it.grade or "unknown").upper()
        hist[key] = hist.get(key, 0) + 1
    return hist


# ---------------------------------------------------------------------------
# 进程级单例
# ---------------------------------------------------------------------------
_client_singleton: Optional[RAGClient] = None
_singleton_lock = asyncio.Lock()


async def get_rag_client() -> RAGClient:
    """惰性构造进程级 RAGClient。FastAPI startup 中预热一次。"""

    global _client_singleton
    if _client_singleton is not None:
        return _client_singleton
    async with _singleton_lock:
        if _client_singleton is None:
            _client_singleton = RAGClient()
    return _client_singleton


def get_rag_client_sync() -> RAGClient:
    global _client_singleton
    if _client_singleton is None:
        _client_singleton = RAGClient()
    return _client_singleton


__all__ = [
    "RAGClient",
    "RAGRetrieveResult",
    "RAGError",
    "RAGRetryExhaustedError",
    "RAGBadRequestError",
    "RAGResponseError",
    "get_rag_client",
    "get_rag_client_sync",
]
