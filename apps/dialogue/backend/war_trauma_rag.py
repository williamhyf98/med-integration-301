"""Lightweight war-trauma textbook retrieval for the demo backend.

This module deliberately only retrieves evidence. Final answer generation stays
inside serve_vllm.py so the frontend's selected model remains authoritative.

Paths are resolved from environment variables (no machine-absolute defaults):
  WAR_TRAUMA_RAG_DIR       base dir with UltraRAG-style layout
  WAR_TRAUMA_CORPUS_PATH   optional explicit corpus jsonl
  WAR_TRAUMA_EMBEDDING_PATH optional explicit embedding .npy
  WAR_TRAUMA_EMB_BASE      embedding OpenAI-compatible API root
  WAR_TRAUMA_EMB_MODEL     embedding model id
"""

import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _env_path(name: str) -> Optional[Path]:
    raw = (os.environ.get(name) or "").strip()
    return Path(raw) if raw else None


def _resolve_base_rag_dir() -> Path:
    override = _env_path("WAR_TRAUMA_RAG_DIR")
    if override is not None:
        return override
    # Relative placeholder only; deploy/offline start scripts must set WAR_TRAUMA_RAG_DIR.
    return Path("data/rag")


BASE_RAG_DIR = _resolve_base_rag_dir()
DEFAULT_CORPUS_PATH = _env_path("WAR_TRAUMA_CORPUS_PATH") or (
    BASE_RAG_DIR / "output/corpus/war_trauma_books_chunks.jsonl"
)
DEFAULT_EMBEDDING_PATH = _env_path("WAR_TRAUMA_EMBEDDING_PATH") or (
    BASE_RAG_DIR / "embedding/war_trauma_books_embedding.npy"
)

EMB_BASE_URL = os.environ.get("WAR_TRAUMA_EMB_BASE", "http://127.0.0.1:65507/v1").rstrip("/")
EMB_MODEL = os.environ.get("WAR_TRAUMA_EMB_MODEL", "qwen3-vl-embedding")
DEFAULT_TOP_K = int(os.environ.get("WAR_TRAUMA_TOP_K", "3"))
MAX_TOP_K = int(os.environ.get("WAR_TRAUMA_MAX_TOP_K", "8"))
MIN_SCORE = float(os.environ.get("WAR_TRAUMA_MIN_SCORE", "0.75"))


class WarTraumaRAG:
    def __init__(
        self,
        corpus_path: Path = DEFAULT_CORPUS_PATH,
        embedding_path: Path = DEFAULT_EMBEDDING_PATH,
        emb_base_url: str = EMB_BASE_URL,
        emb_model: str = EMB_MODEL,
        min_score: float = MIN_SCORE,
    ):
        self.corpus_path = Path(corpus_path)
        self.embedding_path = Path(embedding_path)
        self.emb_base_url = emb_base_url.rstrip("/")
        self.emb_model = emb_model
        self.min_score = float(min_score)
        self._lock = threading.Lock()
        self._chunks: Optional[List[Dict[str, Any]]] = None
        self._embeddings = None

    def status(self, check_service: bool = True) -> Dict[str, Any]:
        service_ok = None
        service_error = None
        if check_service:
            try:
                service_ok = self.check_embedding_service()
            except Exception as exc:
                service_ok = False
                service_error = str(exc)
        return {
            "corpus": "war_trauma",
            "corpus_path": str(self.corpus_path),
            "embedding_path": str(self.embedding_path),
            "embedding_base_url": self.emb_base_url,
            "embedding_model": self.emb_model,
            "corpus_exists": self.corpus_path.exists(),
            "embedding_exists": self.embedding_path.exists(),
            "loaded": self._chunks is not None and self._embeddings is not None,
            "default_top_k": DEFAULT_TOP_K,
            "max_top_k": MAX_TOP_K,
            "min_score": self.min_score,
            "embedding_service_ok": service_ok,
            "embedding_service_error": service_error,
        }

    def check_embedding_service(self) -> bool:
        req = urllib.request.Request(f"{self.emb_base_url}/models", method="GET")
        with urllib.request.urlopen(req, timeout=5) as rsp:
            return rsp.status == 200

    def retrieve(self, question: str, image_urls: Optional[List[str]] = None, top_k: int = DEFAULT_TOP_K, query_override: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieve relevant chunks.  When *query_override* is supplied it is
        used as the embedding query text instead of *question*, allowing a
        VLM-generated image description to drive retrieval."""
        self._ensure_loaded()
        safe_top_k = max(1, min(int(top_k or DEFAULT_TOP_K), MAX_TOP_K))
        effective_query = query_override if query_override else question
        query_emb = self._embed_query(effective_query, image_urls or [])
        return self._search(query_emb, safe_top_k)

    def build_augmented_prompt(self, question: str, sources: List[Dict[str, Any]]) -> str:
        documents = format_sources_for_prompt(sources)
        return (
            "### 用户原始问题\n"
            f"{question}\n\n"
            "### 检索资料\n"
            "以下为检索资料，可能与用户问题相关：\n\n"
            f"{documents}\n\n"
            "### 回答要求\n"
            "1. 请结合用户上传的图片/多模态信息、用户原始问题和上述检索资料回答。\n"
            "2. 检索资料能支持的内容请优先引用；资料不足或与图片不一致时，请明确说明。\n"
            "3. 不要编造检索资料中没有的细节；必要时给出临床安全提醒。\n"
            "4. 回答末尾用“参考来源”列出采用的文档与章节；文档名须与各片段标注的文档来源一致。\n"
        )

    def _ensure_loaded(self):
        if self._chunks is not None and self._embeddings is not None:
            return
        with self._lock:
            if self._chunks is not None and self._embeddings is not None:
                return
            if not self.corpus_path.exists():
                raise FileNotFoundError(
                    f"RAG corpus not found: {self.corpus_path} "
                    f"(set WAR_TRAUMA_RAG_DIR or WAR_TRAUMA_CORPUS_PATH)"
                )
            if not self.embedding_path.exists():
                raise FileNotFoundError(
                    f"RAG embeddings not found: {self.embedding_path} "
                    f"(set WAR_TRAUMA_RAG_DIR or WAR_TRAUMA_EMBEDDING_PATH)"
                )

            import numpy as np

            chunks: List[Dict[str, Any]] = []
            with self.corpus_path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        chunks.append(json.loads(line))
            embeddings = np.load(str(self.embedding_path)).astype("float32")
            norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
            self._embeddings = embeddings / np.maximum(norms, 1e-10)
            self._chunks = chunks

    def _embed_query(self, question: str, image_urls: List[str]) -> List[float]:
        user_parts: List[Dict[str, Any]] = []
        for image_url in image_urls:
            if image_url:
                user_parts.append({"type": "image_url", "image_url": {"url": image_url}})
        user_text = (question or "").strip() or "请根据图片检索相关战创伤医学知识。"
        user_parts.append({"type": "text", "text": user_text})

        payload = {
            "model": self.emb_model,
            "messages": [
                {
                    "role": "system",
                    "content": [{"type": "text", "text": "Represent the user's input for retrieval."}],
                },
                {"role": "user", "content": user_parts},
                {"role": "assistant", "content": [{"type": "text", "text": ""}]},
            ],
            "continue_final_message": True,
            "add_special_tokens": True,
        }
        data = _post_json(f"{self.emb_base_url}/embeddings", payload, timeout=90)
        return data["data"][0]["embedding"]

    def _search(self, query_emb: List[float], top_k: int) -> List[Dict[str, Any]]:
        import numpy as np

        if self._chunks is None or self._embeddings is None:
            raise RuntimeError("RAG index is not loaded")

        query_vec = np.array(query_emb, dtype="float32").reshape(1, -1)
        query_vec = query_vec / np.maximum(np.linalg.norm(query_vec, axis=1, keepdims=True), 1e-10)
        scores = (query_vec @ self._embeddings.T).flatten()
        top_indices = np.argsort(scores)[::-1][:top_k]

        results: List[Dict[str, Any]] = []
        for idx in top_indices:
            score = float(scores[idx])
            # Layer A hard filter: only evidence strictly above the threshold
            # is injected into the model prompt or exposed as rag_sources.
            if score <= self.min_score:
                continue
            chunk = self._chunks[int(idx)]
            text = chunk.get("contents", chunk.get("text", ""))
            results.append(
                {
                    "score": score,
                    "chunk_id": chunk.get("chunk_id", ""),
                    "title": chunk.get("title", ""),
                    "volume": chunk.get("volume", ""),
                    "chapter_path": chunk.get("chapter_path", ""),
                    "source_file": chunk.get("source_file", ""),
                    "text": text,
                    "preview": compact_preview(text),
                }
            )
        return results


def compact_preview(text: str, max_chars: int = 240) -> str:
    compact = " ".join((text or "").strip().split())
    if len(compact) <= max_chars:
        return compact
    return compact[:max_chars].rstrip() + "..."


def document_source_label(source: Dict[str, Any]) -> str:
    """Prefer corpus title; fall back to volume when title is missing."""
    title = (source.get("title") or "").strip()
    if title:
        return title
    volume = (source.get("volume") or "").strip()
    if volume:
        return volume
    return "未知文档"


def format_sources_for_prompt(sources: List[Dict[str, Any]]) -> str:
    if not sources:
        return "未检索到可用资料。"
    blocks = []
    for i, source in enumerate(sources, start=1):
        doc = document_source_label(source)
        volume = source.get("volume") or "未知卷"
        chapter = source.get("chapter_path") or "未知章节"
        text = source.get("text") or ""
        blocks.append(f"[文献{i}] ({volume} - {chapter})\n{text}")
    return "\n\n".join(blocks)


def _post_json(url: str, payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    raw = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=raw, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rsp:
            body = rsp.read().decode("utf-8")
            if rsp.status >= 400:
                raise RuntimeError(f"HTTP {rsp.status}: {body}")
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


_rag_singleton: Optional[WarTraumaRAG] = None


def get_war_trauma_rag() -> WarTraumaRAG:
    global _rag_singleton
    if _rag_singleton is None:
        _rag_singleton = WarTraumaRAG()
    return _rag_singleton
