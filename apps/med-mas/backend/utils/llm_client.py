"""
backend.utils.llm_client
------------------------

122B 大模型的 **唯一** 出站入口。对标 ARCHITECTURE.md §2.3 与 §四。

铁律
~~~~
1. 除本模块外，代码库中禁止出现 ``from openai import ...`` 或
   ``httpx.post("http://10.31.112.47...")`` 之类的直接调用。
2. 本模块 **不含任何业务 prompt**；调用方从 :mod:`backend.prompts`
   加载模板，组装成标准 OpenAI messages 列表后传入。
3. 所有对 122B 的请求默认经过 :meth:`LLMClient._call_with_retry`，
   实施指数退避与结构化降级。

日志约定
~~~~~~~~
每次入口调用会通过 :func:`backend.utils.logger.log_context` 注入
``llm_request_id`` / ``attempt`` / ``fallback_level`` 字段，
配合业务侧已绑定的 ``request_id / patient_id / node`` 即可在日志中
一路串起：``FastAPI 请求 → LangGraph 节点 → LLM 单次调用``。

对外主要 API
~~~~~~~~~~~~
* :meth:`LLMClient.chat`         —— 普通聊天补全，返回 :class:`LLMResponse`。
* :meth:`LLMClient.chat_json`    —— 强制 JSON 输出 + 三段降级梯度。
* :meth:`LLMClient.stream`       —— 服务器发送事件流，用于前端流式。
* :func:`get_llm_client`         —— 进程级单例。
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import random
import re
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional, Sequence

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)

from backend.core.config import LLMSettings, RetrySettings, get_settings
from backend.utils.logger import bind_context, get_logger, redact, reset_context

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 类型与异常
# ---------------------------------------------------------------------------
# OpenAI Chat Completions 标准消息结构（role/content）。
Message = Mapping[str, Any]


class LLMError(Exception):
    """所有 LLM 相关错误的基类。"""


class LLMRetryExhaustedError(LLMError):
    """经历完整重试预算后依然失败。"""


class LLMBadRequestError(LLMError):
    """4xx 类不可重试错误（例如上下文超长、参数非法）。"""


class LLMStructuredOutputError(LLMError):
    """连续多次无法产出可解析结构，也无 regex 兜底可用。"""


# 允许重试的异常集合：全部为瞬时性或服务端可恢复错误。
_RETRIABLE_EXC = (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    RateLimitError,
    asyncio.TimeoutError,
    ConnectionError,
)


# ---------------------------------------------------------------------------
# 响应载体
# ---------------------------------------------------------------------------
FALLBACK_JSON_STRICT = "json"
FALLBACK_JSON_CLEANED = "json_cleaned"
FALLBACK_REGEX = "regex"
FALLBACK_MARKDOWN = "markdown"


@dataclass
class LLMResponse:
    """一次完整调用的返回，供上层（Agent / Critique）识别降级级别。

    Attributes
    ----------
    content:
        对话补全的原始文本（未做 JSON parse）。
    data:
        当调用 :meth:`chat_json` 时，为解析后的结构化字典；否则为 ``None``。
    fallback_level:
        取值范围 ``{"json", "json_cleaned", "regex", "markdown"}``。
        任何 ``"json"`` 之外的值都意味着已发生 **降级**，
        Critique Agent 需要据此提升人工介入等级。
    model:
        实际服务端返回的模型标识。
    usage:
        token 消耗字典（若 vLLM 未返回则为空）。
    latency_ms:
        端到端耗时。
    attempts:
        网络层实际尝试的次数（1 表示一次成功）。
    request_id:
        本地生成的请求追踪号，写日志用。
    """

    content: str
    data: Optional[Dict[str, Any]] = None
    fallback_level: str = FALLBACK_JSON_STRICT
    model: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0
    attempts: int = 1
    request_id: str = ""

    @property
    def is_degraded(self) -> bool:
        return self.fallback_level != FALLBACK_JSON_STRICT


# ---------------------------------------------------------------------------
# LLM 客户端
# ---------------------------------------------------------------------------
_CODE_FENCE_RE = re.compile(
    r"```(?:json|JSON)?\s*(.*?)```",
    re.DOTALL,
)
# 用于从模型自由回复中兜底抓最外层的 { ... } / [ ... ]
_BRACE_RE = re.compile(r"(\{.*\}|\[.*\])", re.DOTALL)

# 日志中 raw content 的最大展示长度，避免污染日志文件。
_LOG_RAW_HEAD = 400


class LLMClient:
    """122B 唯一入口。线程/协程安全（内部委托给 AsyncOpenAI）。"""

    def __init__(
        self,
        *,
        llm_settings: Optional[LLMSettings] = None,
        retry_settings: Optional[RetrySettings] = None,
    ) -> None:
        settings = get_settings()
        self._llm = llm_settings or settings.llm
        self._retry = retry_settings or settings.retry

        # httpx 语义：connect / read / write / pool 可独立配置。
        # 我们把整体 timeout_seconds 用作 connect / write / pool，
        # 单独把 stream_read_timeout_seconds 用作 read（流式响应期望更短的
        # 分片间隔上限；非流式请求同样受这个 read 影响，若上游整体推理慢
        # 请把 stream_read_timeout_seconds 一并提到 ≥ timeout_seconds）。
        import httpx as _httpx
        _timeout = _httpx.Timeout(
            connect=self._llm.timeout_seconds,
            read=max(
                self._llm.stream_read_timeout_seconds,
                # 非流式一次性响应有可能占用整个 timeout，read 取二者较大值
                self._llm.timeout_seconds,
            ),
            write=self._llm.timeout_seconds,
            pool=self._llm.timeout_seconds,
        )
        self._client = AsyncOpenAI(
            base_url=self._llm.base_url,
            api_key=self._llm.api_key,
            timeout=_timeout,
            # openai SDK 自带重试；关闭之，避免与我们外层重试叠加放大延迟。
            max_retries=0,
        )
        # 全局并发 Semaphore：保护 vLLM 上游不被打爆。
        # 所有 chat / chat_json / chat_multimodal / chat_multimodal_json / stream
        # 底层都通过 _acquire_slot() 抢占 slot，实际 in-flight ≤ max_concurrent_requests。
        # NOTE: 懒初始化 —— 不在 __init__ 里直接 asyncio.Semaphore() 是为了避免
        # 绑定到 import 时的 event loop（进程可能没有活动 loop 或多 loop 场景）。
        self._sem: Optional[asyncio.Semaphore] = None
        self._sem_size: int = int(self._llm.max_concurrent_requests)
        logger.info(
            "LLMClient initialized",
            extra={
                "base_url": self._llm.base_url,
                "model": self._llm.model_name,
                "api_key": redact(self._llm.api_key),
                "timeout_s": self._llm.timeout_seconds,
                "stream_read_timeout_s": self._llm.stream_read_timeout_seconds,
                "max_attempts": self._retry.max_attempts,
                "backoff": self._retry.backoff_delays_seconds,
                "max_concurrent_requests": self._sem_size,
            },
        )

    def _get_sem(self) -> asyncio.Semaphore:
        """懒初始化全局 Semaphore（绑定到首次调用时的 event loop）。"""

        if self._sem is None:
            self._sem = asyncio.Semaphore(self._sem_size)
        return self._sem

    @asynccontextmanager
    async def _acquire_slot(self, *, purpose: str):
        """获取一个 in-flight slot；未拿到会 asyncio.Semaphore 排队等待。

        当队列有等待时打日志，方便观察 vLLM 侧是否成为瓶颈。
        """

        sem = self._get_sem()
        waited = 0
        if sem.locked():
            waited_start = time.perf_counter()
            logger.debug(
                "llm.slot waiting",
                extra={"purpose": purpose, "slot_size": self._sem_size},
            )
            await sem.acquire()
            waited = int((time.perf_counter() - waited_start) * 1000)
            logger.info(
                "llm.slot acquired after wait",
                extra={"purpose": purpose, "waited_ms": waited, "slot_size": self._sem_size},
            )
        else:
            await sem.acquire()
        try:
            yield
        finally:
            sem.release()

    # ------------------------------------------------------------------
    # 基础聊天：单次业务调用 = 一轮完整的指数退避重试
    # ------------------------------------------------------------------
    async def chat(
        self,
        messages: Sequence[Message],
        *,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, Any]] = None,
        stop: Optional[Sequence[str]] = None,
        extra: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> LLMResponse:
        """执行一次 Chat Completion，含 3 次指数退避重试。

        Parameters
        ----------
        messages:
            OpenAI 标准 messages，禁止在此拼接业务提示词字面量。
        response_format:
            透传至 vLLM，例如 ``{"type": "json_object"}``。
        extra:
            透传至 SDK 的额外字段（例如 ``guided_json`` / ``top_k``）。
        purpose:
            自由文本标签，仅用于日志分类（例如 ``"specialist_extract"``）。
        """

        payload: Dict[str, Any] = {
            "model": self._llm.model_name,
            "messages": list(messages),
            "temperature": self._llm.temperature if temperature is None else temperature,
            "top_p": self._llm.top_p if top_p is None else top_p,
            "max_tokens": self._llm.max_tokens if max_tokens is None else max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if stop:
            payload["stop"] = list(stop)
        if extra:
            payload.update(extra)

        request_id = _new_request_id()
        token = bind_context(llm_request_id=request_id)
        try:
            logger.info(
                "llm.chat begin",
                extra={
                    "purpose": purpose or "chat",
                    "n_messages": len(payload["messages"]),
                    "temperature": payload["temperature"],
                    "max_tokens": payload["max_tokens"],
                    "response_format": (response_format or {}).get("type"),
                    "prompt_head": _preview_messages(payload["messages"]),
                },
            )

            t0 = time.perf_counter()
            completion, attempts = await self._call_with_retry(
                payload=payload,
                request_id=request_id,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)

            try:
                content = completion.choices[0].message.content or ""
            except (AttributeError, IndexError) as exc:
                logger.exception("llm.chat malformed completion payload")
                raise LLMError(
                    f"[{request_id}] Malformed completion payload: {completion!r}"
                ) from exc

            usage = _extract_usage(completion)
            logger.info(
                "llm.chat ok",
                extra={
                    "attempts": attempts,
                    "latency_ms": latency_ms,
                    "usage": usage,
                    "content_head": content[:_LOG_RAW_HEAD],
                    "content_len": len(content),
                },
            )
            return LLMResponse(
                content=content,
                model=getattr(completion, "model", self._llm.model_name),
                usage=usage,
                latency_ms=latency_ms,
                attempts=attempts,
                request_id=request_id,
            )
        finally:
            reset_context(token)

    # ------------------------------------------------------------------
    # 结构化输出（含三段降级梯）
    # ------------------------------------------------------------------
    async def chat_json(
        self,
        messages: Sequence[Message],
        *,
        regex_fallbacks: Optional[Mapping[str, str]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        extra: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> LLMResponse:
        """强制 JSON 输出，失败则按 ARCHITECTURE.md §2.3 逐级降级。

        降级梯度
        ~~~~~~~~
        Level 1  ``json``          —— ``json.loads`` 直接成功。
        Level 2  ``json_cleaned``  —— 剥离 ```code fence``` 或抓取最外层
                                      ``{...}/[...]`` 后解析成功。
        Level 3  ``regex``         —— 连续 N 次 JSON 均失败，改用调用方
                                      提供的 ``regex_fallbacks`` 抽取核心字段。
        Level 4  ``markdown``      —— 再无救援手段，直接返回原始文本，
                                      ``data`` = ``{"_raw_markdown": <content>}``。

        Parameters
        ----------
        regex_fallbacks:
            ``{"field_name": r"pattern with 1 capturing group", ...}``
            由业务方（通常是 Agent）根据其目标字段传入。
        json_schema:
            若 vLLM 支持 ``response_format={"type":"json_schema", ...}`` 则透传。
        purpose:
            自由文本标签，用于日志分类与观测（例如 ``"scribe_soap"``）。
        """

        rf_response_format: Optional[Dict[str, Any]] = None
        if self._llm.enable_response_format_json:
            if json_schema is not None:
                rf_response_format = {"type": "json_schema", "json_schema": json_schema}
            else:
                rf_response_format = {"type": "json_object"}

        last_response: Optional[LLMResponse] = None
        max_attempts = self._retry.max_json_parse_attempts
        parse_history: List[str] = []

        logger.info(
            "llm.chat_json begin",
            extra={
                "purpose": purpose or "chat_json",
                "max_parse_attempts": max_attempts,
                "regex_fields": list(regex_fallbacks.keys()) if regex_fallbacks else [],
                "response_format": (rf_response_format or {}).get("type"),
            },
        )

        # ---- Level 1 & 2: 反复请求 + strict / cleaned 解析 -----------------
        for attempt in range(1, max_attempts + 1):
            token = bind_context(attempt=attempt)
            try:
                resp = await self.chat(
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=rf_response_format,
                    extra=extra,
                    purpose=(purpose or "chat_json") + f".try{attempt}",
                )
            finally:
                reset_context(token)

            last_response = resp
            parsed, level = _try_parse_json(resp.content)
            if parsed is not None:
                resp.data = parsed
                resp.fallback_level = level
                if level != FALLBACK_JSON_STRICT:
                    logger.warning(
                        "llm.chat_json degraded to json_cleaned",
                        extra={
                            "attempt": attempt,
                            "fallback_level": level,
                            "top_keys": _describe_parsed(parsed),
                        },
                    )
                else:
                    logger.info(
                        "llm.chat_json ok",
                        extra={
                            "attempt": attempt,
                            "fallback_level": level,
                            "top_keys": _describe_parsed(parsed),
                        },
                    )
                return resp

            parse_history.append(resp.content[:_LOG_RAW_HEAD])
            logger.warning(
                "llm.chat_json parse failed",
                extra={
                    "attempt": attempt,
                    "max_parse_attempts": max_attempts,
                    "raw_head": resp.content[:_LOG_RAW_HEAD],
                    "raw_len": len(resp.content),
                },
            )

        # ---- Level 3: regex 抽取 -----------------------------------------
        assert last_response is not None  # 逻辑保证
        if regex_fallbacks:
            extracted = _regex_extract(last_response.content, regex_fallbacks)
            if extracted:
                logger.error(
                    "llm.chat_json degraded to regex",
                    extra={
                        "fallback_level": FALLBACK_REGEX,
                        "matched_fields": list(extracted.keys()),
                        "missing_fields": [
                            k for k in regex_fallbacks if k not in extracted
                        ],
                        "parse_history_heads": parse_history,
                    },
                )
                last_response.data = extracted
                last_response.fallback_level = FALLBACK_REGEX
                return last_response

        # ---- Level 4: markdown 兜底 --------------------------------------
        logger.error(
            "llm.chat_json degraded to markdown",
            extra={
                "fallback_level": FALLBACK_MARKDOWN,
                "raw_head": last_response.content[:_LOG_RAW_HEAD],
                "raw_len": len(last_response.content),
                "parse_history_heads": parse_history,
            },
        )
        last_response.data = {"_raw_markdown": last_response.content}
        last_response.fallback_level = FALLBACK_MARKDOWN
        return last_response

    # ------------------------------------------------------------------
    # 多模态：图片 + 文本 → 122B（vLLM OpenAI-compatible 视觉接口）
    # ------------------------------------------------------------------
    async def chat_multimodal(
        self,
        *,
        system_prompt: str,
        text_parts: Sequence[str],
        image_paths: Optional[Sequence[str]] = None,
        video_paths: Optional[Sequence[str]] = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> LLMResponse:
        """一次多模态调用：system + [text, image_url, ..., video_url, ...] 顺序拼装。

        - **图片**：本地文件 → base64 data URL（``type: image_url``）
        - **视频**：本地文件 → base64 data URL（``type: video_url``）；由
          :attr:`DicomProcessingSettings.send_video_to_llm` 控制是否实际发送
          （默认开启；同事验证 Qwen3.5-VL 对超声 cine 视频判读效果好于 keyframe grid）
        - 继承现有 3 次退避重试与 :func:`bind_context` 日志上下文

        Parameters
        ----------
        system_prompt:
            系统提示词（vision_prompt.py 集中管理）
        text_parts:
            文本内容列表，将顺序合并为 ``type: text`` 消息（每段一个 block）
        image_paths:
            本地图片文件路径列表（PNG/JPEG）；顺序被保留
        video_paths:
            本地视频文件路径列表（MP4/WebM）；顺序被保留；``send_video_to_llm=false``
            时会被强制忽略
        response_format:
            透传，如 ``{"type": "json_object"}``；配合 :meth:`chat_multimodal_json` 使用
        """

        # 视频发送开关（config 里独立控制，方便 vLLM 侧兼容性问题时快速禁用）
        dicom_settings = get_settings().dicom
        send_video = bool(getattr(dicom_settings, "send_video_to_llm", True))

        content: List[Dict[str, Any]] = []
        for part in text_parts:
            if not part:
                continue
            content.append({"type": "text", "text": str(part)})

        img_bytes_total = 0
        for path in image_paths or []:
            data_url, n_bytes = _encode_image_to_data_url(path)
            if data_url is None:
                logger.warning(
                    "llm.multimodal image skipped (unreadable)",
                    extra={"path": str(path)[:200]},
                )
                continue
            content.append({"type": "image_url", "image_url": {"url": data_url}})
            img_bytes_total += n_bytes

        vid_bytes_total = 0
        n_videos_skipped = 0
        if video_paths and not send_video:
            n_videos_skipped = len(list(video_paths))
            logger.info(
                "llm.multimodal videos suppressed (DICOM_SEND_VIDEO_TO_LLM=false)",
                extra={"n_video_paths": n_videos_skipped},
            )
        elif video_paths:
            for path in video_paths:
                data_url, n_bytes = _encode_video_to_data_url(path)
                if data_url is None:
                    logger.warning(
                        "llm.multimodal video skipped (unreadable)",
                        extra={"path": str(path)[:200]},
                    )
                    continue
                content.append({"type": "video_url", "video_url": {"url": data_url}})
                vid_bytes_total += n_bytes

        if not content:
            raise LLMError("chat_multimodal: no valid text or image/video content")

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ]

        payload: Dict[str, Any] = {
            "model": self._llm.model_name,
            "messages": messages,
            "temperature": self._llm.temperature if temperature is None else temperature,
            "top_p": self._llm.top_p if top_p is None else top_p,
            "max_tokens": self._llm.max_tokens if max_tokens is None else max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        request_id = _new_request_id()
        token = bind_context(llm_request_id=request_id)
        try:
            logger.info(
                "llm.chat_multimodal begin",
                extra={
                    "purpose": purpose or "multimodal",
                    "n_text_parts": sum(1 for c in content if c["type"] == "text"),
                    "n_images": sum(1 for c in content if c["type"] == "image_url"),
                    "n_videos": sum(1 for c in content if c["type"] == "video_url"),
                    "n_videos_suppressed": n_videos_skipped,
                    "image_bytes_total": img_bytes_total,
                    "video_bytes_total": vid_bytes_total,
                    "temperature": payload["temperature"],
                    "max_tokens": payload["max_tokens"],
                    "response_format": (response_format or {}).get("type"),
                },
            )
            t0 = time.perf_counter()
            completion, attempts = await self._call_with_retry(
                payload=payload,
                request_id=request_id,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)

            try:
                text = completion.choices[0].message.content or ""
            except (AttributeError, IndexError) as exc:
                raise LLMError(
                    f"[{request_id}] Malformed multimodal completion: {completion!r}"
                ) from exc

            usage = _extract_usage(completion)
            logger.info(
                "llm.chat_multimodal ok",
                extra={
                    "attempts": attempts,
                    "latency_ms": latency_ms,
                    "usage": usage,
                    "content_head": text[:_LOG_RAW_HEAD],
                    "content_len": len(text),
                },
            )
            return LLMResponse(
                content=text,
                model=getattr(completion, "model", self._llm.model_name),
                usage=usage,
                latency_ms=latency_ms,
                attempts=attempts,
                request_id=request_id,
            )
        finally:
            reset_context(token)

    async def chat_multimodal_json(
        self,
        *,
        system_prompt: str,
        text_parts: Sequence[str],
        image_paths: Optional[Sequence[str]] = None,
        video_paths: Optional[Sequence[str]] = None,
        regex_fallbacks: Optional[Mapping[str, str]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> LLMResponse:
        """多模态 + JSON 三段降级梯度（strict → cleaned → regex → markdown）。

        与 :meth:`chat_json` 语义完全一致，仅入参改为多模态签名。
        ``video_paths`` 直接透传给 :meth:`chat_multimodal`，由
        :attr:`DicomProcessingSettings.send_video_to_llm` 决定是否实际发送。
        """

        rf_response_format: Optional[Dict[str, Any]] = None
        if self._llm.enable_response_format_json:
            if json_schema is not None:
                rf_response_format = {"type": "json_schema", "json_schema": json_schema}
            else:
                rf_response_format = {"type": "json_object"}

        last_response: Optional[LLMResponse] = None
        max_attempts = self._retry.max_json_parse_attempts
        parse_history: List[str] = []

        logger.info(
            "llm.chat_multimodal_json begin",
            extra={
                "purpose": purpose or "multimodal_json",
                "max_parse_attempts": max_attempts,
                "n_images": len(image_paths or []),
                "n_videos": len(video_paths or []),
                "regex_fields": list(regex_fallbacks.keys()) if regex_fallbacks else [],
                "response_format": (rf_response_format or {}).get("type"),
            },
        )

        # Level 1 & 2
        for attempt in range(1, max_attempts + 1):
            attempt_token = bind_context(attempt=attempt)
            try:
                resp = await self.chat_multimodal(
                    system_prompt=system_prompt,
                    text_parts=text_parts,
                    image_paths=image_paths,
                    video_paths=video_paths,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=rf_response_format,
                    purpose=(purpose or "multimodal_json") + f".try{attempt}",
                )
            finally:
                reset_context(attempt_token)

            last_response = resp
            parsed, level = _try_parse_json(resp.content)
            if parsed is not None:
                resp.data = parsed
                resp.fallback_level = level
                if level != FALLBACK_JSON_STRICT:
                    logger.warning(
                        "llm.chat_multimodal_json degraded to json_cleaned",
                        extra={"attempt": attempt, "fallback_level": level,
                               "top_keys": _describe_parsed(parsed)},
                    )
                else:
                    logger.info(
                        "llm.chat_multimodal_json ok",
                        extra={"attempt": attempt, "top_keys": _describe_parsed(parsed)},
                    )
                return resp

            parse_history.append(resp.content[:_LOG_RAW_HEAD])
            logger.warning(
                "llm.chat_multimodal_json parse failed",
                extra={
                    "attempt": attempt,
                    "max_parse_attempts": max_attempts,
                    "raw_head": resp.content[:_LOG_RAW_HEAD],
                    "raw_len": len(resp.content),
                },
            )

        # Level 3: regex
        assert last_response is not None
        if regex_fallbacks:
            extracted = _regex_extract(last_response.content, regex_fallbacks)
            if extracted:
                logger.error(
                    "llm.chat_multimodal_json degraded to regex",
                    extra={
                        "fallback_level": FALLBACK_REGEX,
                        "matched_fields": list(extracted.keys()),
                        "missing_fields": [k for k in regex_fallbacks if k not in extracted],
                    },
                )
                last_response.data = extracted
                last_response.fallback_level = FALLBACK_REGEX
                return last_response

        # Level 4: markdown 兜底
        logger.error(
            "llm.chat_multimodal_json degraded to markdown",
            extra={
                "fallback_level": FALLBACK_MARKDOWN,
                "raw_head": last_response.content[:_LOG_RAW_HEAD],
                "raw_len": len(last_response.content),
            },
        )
        last_response.data = {"_raw_markdown": last_response.content}
        last_response.fallback_level = FALLBACK_MARKDOWN
        return last_response

    # ------------------------------------------------------------------
    # 流式：仅连接阶段允许重试；已下发首 chunk 后错误直接抛出
    # ------------------------------------------------------------------
    async def stream(
        self,
        messages: Sequence[Message],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        stop: Optional[Sequence[str]] = None,
        extra: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """异步生成 token 增量，直接对接 FastAPI SSE。

        重试策略
        ~~~~~~~~
        - 若在建立连接 / 收到首 chunk 之前失败，按 :class:`RetrySettings` 退避重试。
        - 一旦已经 yield 过任何内容，视为对前端产生了可见副作用，
          此时的异常将直接抛出，由上层 Critique / API 层决定如何提示用户。
        """

        payload: Dict[str, Any] = {
            "model": self._llm.model_name,
            "messages": list(messages),
            "temperature": self._llm.temperature if temperature is None else temperature,
            "top_p": self._llm.top_p,
            "max_tokens": self._llm.max_tokens if max_tokens is None else max_tokens,
            "stream": True,
        }
        if stop:
            payload["stop"] = list(stop)
        if extra:
            payload.update(extra)

        request_id = _new_request_id()
        max_attempts = self._retry.max_attempts

        yielded_any = False
        yielded_chars = 0
        last_exc: Optional[BaseException] = None

        token = bind_context(llm_request_id=request_id)
        try:
            logger.info(
                "llm.stream begin",
                extra={
                    "purpose": purpose or "stream",
                    "n_messages": len(payload["messages"]),
                    "temperature": payload["temperature"],
                    "prompt_head": _preview_messages(payload["messages"]),
                },
            )
            t0 = time.perf_counter()

            # stream 期间持续占据 slot（防止一路 yield 时上游其它请求把 vLLM 打爆）
            async with self._acquire_slot(purpose="stream"):
                for attempt in range(1, max_attempts + 1):
                    try:
                        stream_ctx = await self._client.chat.completions.create(**payload)
                        async for chunk in stream_ctx:
                            delta = _extract_delta_text(chunk)
                            if delta:
                                yielded_any = True
                                yielded_chars += len(delta)
                                yield delta
                        latency_ms = int((time.perf_counter() - t0) * 1000)
                        logger.info(
                            "llm.stream done",
                            extra={
                                "attempts": attempt,
                                "latency_ms": latency_ms,
                                "yielded_chars": yielded_chars,
                            },
                        )
                        return
                    except _RETRIABLE_EXC as exc:
                        last_exc = exc
                        if yielded_any:
                            logger.exception(
                                "llm.stream broke mid-flight",
                                extra={
                                    "attempt": attempt,
                                    "yielded_chars": yielded_chars,
                                    "exc_type": type(exc).__name__,
                                },
                            )
                            raise LLMError(
                                f"[{request_id}] stream interrupted after partial output"
                            ) from exc
                        if attempt >= max_attempts:
                            break
                        delay = self._compute_backoff(attempt - 1)
                        logger.warning(
                            "llm.stream connect failed, retrying",
                            extra={
                                "attempt": attempt,
                                "max_attempts": max_attempts,
                                "delay_s": round(delay, 3),
                                "exc_type": type(exc).__name__,
                                "exc": str(exc)[:200],
                            },
                        )
                        await asyncio.sleep(delay)
                    except BadRequestError as exc:
                        logger.error(
                            "llm.stream 4xx non-retriable",
                            extra={"exc": str(exc)[:200]},
                        )
                        raise LLMBadRequestError(f"[{request_id}] {exc}") from exc

            logger.error(
                "llm.stream retries exhausted",
                extra={
                    "attempts": max_attempts,
                    "last_exc_type": type(last_exc).__name__ if last_exc else None,
                    "last_exc": str(last_exc)[:200] if last_exc else None,
                },
            )
            raise LLMRetryExhaustedError(
                f"[{request_id}] stream retries exhausted"
            ) from last_exc
        finally:
            reset_context(token)

    # ------------------------------------------------------------------
    # 内部：统一的重试壳
    # ------------------------------------------------------------------
    async def _call_with_retry(
        self,
        *,
        payload: Dict[str, Any],
        request_id: str,
    ):
        """执行一次 completion，遇到瞬时错误按序列退避重试。

        受全局 :attr:`_sem` 保护：任意时刻活跃请求 ≤ ``LLM_MAX_CONCURRENT_REQUESTS``。

        Returns
        -------
        (completion, attempts):
            成功的响应对象与实际尝试次数。
        """

        max_attempts = self._retry.max_attempts
        last_exc: Optional[BaseException] = None

        async with self._acquire_slot(purpose="chat"):
            for attempt in range(1, max_attempts + 1):
                attempt_token = bind_context(attempt=attempt)
                try:
                    completion = await self._client.chat.completions.create(**payload)
                    return completion, attempt
                except BadRequestError as exc:
                    # 4xx：请求本身有问题（例如上下文超长），重试无意义。
                    logger.error(
                        "llm.request 4xx non-retriable",
                        extra={"exc": str(exc)[:400]},
                    )
                    raise LLMBadRequestError(f"[{request_id}] {exc}") from exc
                except _RETRIABLE_EXC as exc:
                    last_exc = exc
                    if attempt >= max_attempts:
                        logger.error(
                            "llm.request retries exhausted",
                            extra={
                                "attempts": attempt,
                                "exc_type": type(exc).__name__,
                                "exc": str(exc)[:400],
                            },
                        )
                        break
                    delay = self._compute_backoff(attempt - 1)
                    logger.warning(
                        "llm.request retriable failure, sleeping",
                        extra={
                            "attempt": attempt,
                            "max_attempts": max_attempts,
                            "delay_s": round(delay, 3),
                            "exc_type": type(exc).__name__,
                            "exc": str(exc)[:400],
                        },
                    )
                    await asyncio.sleep(delay)
                except APIStatusError as exc:
                    logger.error(
                        "llm.request unexpected api status",
                        extra={
                            "status_code": getattr(exc, "status_code", None),
                            "exc": str(exc)[:400],
                        },
                    )
                    raise LLMError(f"[{request_id}] api error: {exc}") from exc
                except APIError as exc:
                    last_exc = exc
                    if attempt >= max_attempts:
                        logger.error(
                            "llm.request generic APIError exhausted",
                            extra={"exc": str(exc)[:400]},
                        )
                        break
                    delay = self._compute_backoff(attempt - 1)
                    logger.warning(
                        "llm.request generic APIError, retrying",
                        extra={
                            "attempt": attempt,
                            "delay_s": round(delay, 3),
                            "exc": str(exc)[:400],
                        },
                    )
                    await asyncio.sleep(delay)
                finally:
                    reset_context(attempt_token)

        raise LLMRetryExhaustedError(
            f"[{request_id}] retries exhausted after {max_attempts} attempts"
        ) from last_exc

    def _compute_backoff(self, failed_index: int) -> float:
        base = self._retry.get_backoff(failed_index)
        if self._retry.jitter_seconds > 0:
            base += random.uniform(0, self._retry.jitter_seconds)
        return base

    async def aclose(self) -> None:
        logger.info("LLMClient closing")
        await self._client.close()


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------
def _encode_image_to_data_url(path: Any) -> tuple[Optional[str], int]:
    """把本地图片文件读成 ``data:image/<fmt>;base64,<...>`` URL。

    Returns
    -------
    (data_url_or_None, byte_count):
        读取失败时 data_url 为 None、byte_count 为 0；调用方应记 warn 并跳过。
    """

    import base64
    import os

    try:
        p = str(path)
        if not os.path.isfile(p):
            return None, 0
        with open(p, "rb") as fh:
            data = fh.read()
        if not data:
            return None, 0
        ext = os.path.splitext(p)[1].lower().lstrip(".")
        if ext in ("jpg", "jpe"):
            mime = "image/jpeg"
        elif ext in ("jpeg", "png", "webp", "bmp", "gif"):
            mime = f"image/{ext}"
        else:
            mime = "image/png"  # 兜底
        b64 = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{b64}", len(data)
    except Exception:  # noqa: BLE001
        return None, 0


def _encode_video_to_data_url(path: Any) -> tuple[Optional[str], int]:
    """把本地视频文件读成 ``data:video/<fmt>;base64,<...>`` URL。

    Qwen3.5-VL 的 vLLM 部署遵循 OpenAI 视觉扩展约定：
    ``{"type": "video_url", "video_url": {"url": data_url}}``。

    Returns
    -------
    (data_url_or_None, byte_count):
        读取失败时 data_url 为 None、byte_count 为 0。
    """

    import base64
    import os

    try:
        p = str(path)
        if not os.path.isfile(p):
            return None, 0
        with open(p, "rb") as fh:
            data = fh.read()
        if not data:
            return None, 0
        ext = os.path.splitext(p)[1].lower().lstrip(".")
        if ext == "mp4":
            mime = "video/mp4"
        elif ext == "webm":
            mime = "video/webm"
        elif ext == "mov":
            mime = "video/quicktime"
        elif ext in ("m4v",):
            mime = "video/x-m4v"
        elif ext in ("avi",):
            mime = "video/x-msvideo"
        else:
            mime = "video/mp4"  # 兜底
        b64 = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{b64}", len(data)
    except Exception:  # noqa: BLE001
        return None, 0


def _new_request_id() -> str:
    return "llm_" + uuid.uuid4().hex[:10]


def _extract_usage(completion: Any) -> Dict[str, int]:
    usage = getattr(completion, "usage", None)
    if usage is None:
        return {}
    if hasattr(usage, "model_dump"):
        return {k: int(v) for k, v in usage.model_dump().items() if isinstance(v, (int, float))}
    if isinstance(usage, dict):
        return {k: int(v) for k, v in usage.items() if isinstance(v, (int, float))}
    return {}


def _extract_delta_text(chunk: Any) -> str:
    try:
        choices = chunk.choices
        if not choices:
            return ""
        delta = choices[0].delta
        return getattr(delta, "content", "") or ""
    except Exception:  # noqa: BLE001 - 流式解析容忍偶发异常字段
        return ""


def _try_parse_json(raw: str):
    """(parsed_dict_or_None, fallback_level)."""

    text = raw.strip()
    if not text:
        return None, FALLBACK_JSON_STRICT

    # Level 1: strict
    try:
        return json.loads(text), FALLBACK_JSON_STRICT
    except json.JSONDecodeError:
        pass

    # Level 2a: 剥离 ```json ... ```
    fence = _CODE_FENCE_RE.search(text)
    if fence:
        candidate = fence.group(1).strip()
        try:
            return json.loads(candidate), FALLBACK_JSON_CLEANED
        except json.JSONDecodeError:
            pass

    # Level 2b: 抓取最外层 { ... } / [ ... ]
    brace = _BRACE_RE.search(text)
    if brace:
        candidate = brace.group(1).strip()
        try:
            return json.loads(candidate), FALLBACK_JSON_CLEANED
        except json.JSONDecodeError:
            pass

    return None, FALLBACK_JSON_STRICT


def _regex_extract(raw: str, patterns: Mapping[str, str]) -> Dict[str, str]:
    """按调用方声明的正则表达式抽取字段。

    - 每个 pattern 必须含 **恰好一个** 捕获组，否则忽略该条。
    - 命中即 strip，未命中则不写入返回字典。
    """

    result: Dict[str, str] = {}
    for field_name, pattern in patterns.items():
        try:
            compiled = re.compile(pattern, re.DOTALL | re.MULTILINE)
        except re.error as exc:
            logger.error(
                "regex fallback pattern invalid",
                extra={"field": field_name, "pattern": pattern, "exc": str(exc)},
            )
            continue
        m = compiled.search(raw)
        if not m or not m.groups():
            continue
        value = m.group(1).strip()
        if value:
            result[field_name] = value
    return result


def _preview_messages(messages: Sequence[Message], limit: int = 240) -> List[Dict[str, str]]:
    """摘要 messages，用于 DEBUG 日志。避免把完整 prompt 塞进日志。"""

    preview: List[Dict[str, str]] = []
    for m in messages:
        role = str(m.get("role", "?"))
        content = m.get("content", "")
        if isinstance(content, list):
            # multi-modal content list
            content = " | ".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in content
            )
        content = str(content)
        preview.append({"role": role, "head": content[:limit], "len": len(content)})
    return preview


def _describe_parsed(parsed: Any) -> Any:
    """轻量描述解析结果的顶层结构，用于日志。"""

    if isinstance(parsed, dict):
        return list(parsed.keys())
    if isinstance(parsed, list):
        return {"list_len": len(parsed)}
    return type(parsed).__name__


# ---------------------------------------------------------------------------
# 进程级单例 + 请求级覆盖（trauma/mas 与 dialogue 模型选择同步）
# ---------------------------------------------------------------------------
_client_singleton: Optional[LLMClient] = None
_singleton_lock = asyncio.Lock()
_request_client: contextvars.ContextVar[Optional[LLMClient]] = contextvars.ContextVar(
    "med_mas_request_llm_client",
    default=None,
)


def build_llm_client_for_model(model_name: Optional[str] = None) -> LLMClient:
    """Construct an LLMClient routed to a dialogue-registered model."""

    from backend.utils.dialogue_models import effective_api_key, resolve_model

    record = resolve_model(model_name)
    instruct = record.get("recommended_params_instruct") or {}
    base = get_settings().llm
    override = LLMSettings(
        base_url=record["api_base"],
        api_key=effective_api_key(record) or base.api_key,
        model_name=record["model_id"],
        temperature=float(instruct.get("temperature", base.temperature)),
        timeout_seconds=base.timeout_seconds,
        stream_read_timeout_seconds=base.stream_read_timeout_seconds,
        top_p=float(instruct.get("top_p", base.top_p)),
        max_tokens=int(record.get("recommended_max_tokens") or base.max_tokens),
        enable_response_format_json=base.enable_response_format_json,
        max_concurrent_requests=base.max_concurrent_requests,
    )
    return LLMClient(llm_settings=override)


@asynccontextmanager
async def use_llm_model(model_name: Optional[str] = None):
    """Bind a per-request LLMClient so agents honor the UI model selection."""

    client = build_llm_client_for_model(model_name)
    token = _request_client.set(client)
    try:
        yield client
    finally:
        _request_client.reset(token)
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001
            logger.exception("failed to close request-scoped LLMClient")


async def get_llm_client() -> LLMClient:
    """惰性构造进程级 LLMClient；若当前请求绑定了模型覆盖则优先返回覆盖实例。"""

    override = _request_client.get()
    if override is not None:
        return override

    global _client_singleton
    if _client_singleton is not None:
        return _client_singleton
    async with _singleton_lock:
        if _client_singleton is None:
            # Default singleton also follows dialogue registry default model.
            try:
                _client_singleton = build_llm_client_for_model(None)
            except Exception:  # noqa: BLE001
                logger.exception(
                    "dialogue registry unavailable; falling back to LLM_* env settings"
                )
                _client_singleton = LLMClient()
    return _client_singleton


def get_llm_client_sync() -> LLMClient:
    """同步构造入口，供无事件循环的模块（例如 CLI 脚本）使用。"""

    override = _request_client.get()
    if override is not None:
        return override

    global _client_singleton
    if _client_singleton is None:
        try:
            _client_singleton = build_llm_client_for_model(None)
        except Exception:  # noqa: BLE001
            _client_singleton = LLMClient()
    return _client_singleton


__all__ = [
    "LLMClient",
    "LLMResponse",
    "LLMError",
    "LLMBadRequestError",
    "LLMRetryExhaustedError",
    "LLMStructuredOutputError",
    "FALLBACK_JSON_STRICT",
    "FALLBACK_JSON_CLEANED",
    "FALLBACK_REGEX",
    "FALLBACK_MARKDOWN",
    "build_llm_client_for_model",
    "get_llm_client",
    "get_llm_client_sync",
    "use_llm_model",
]
