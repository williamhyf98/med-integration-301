"""Read-only sync of dialogue's effective model registry for trauma / med-mas.

Mirrors dialogue's merge of:
  1) builtin model from DIALOGUE_MODEL_* (and related) env vars
  2) runtime entries in apps/dialogue/backend/runtime_model_registry.json

Trauma / med-mas must not mutate this registry; CRUD stays in dialogue only.
The JSON file is re-read on every call so newly added models appear without
restarting trauma / med-mas.
"""

from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_PKG_ROOT = Path(__file__).resolve().parents[2]
# 301: <repo>/apps/dialogue/backend/... ; offline: <pkg>/app/dialogue-backend/...
_DEFAULT_REGISTRY_CANDIDATES = (
    _PKG_ROOT / "apps" / "dialogue" / "backend" / "runtime_model_registry.json",
    _PKG_ROOT / "app" / "dialogue-backend" / "runtime_model_registry.json",
)
_DEFAULT_REGISTRY_FILE = next(
    (p for p in _DEFAULT_REGISTRY_CANDIDATES if p.exists()),
    _DEFAULT_REGISTRY_CANDIDATES[0],
)

_QWEN35_INSTRUCT_PRESET: Dict[str, Any] = {
    "temperature": 0.0,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}
_QWEN35_THINK_PRESET: Dict[str, Any] = {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}

_BUILTIN_DISPLAY_OVERRIDES = {
    "G9-V-Med-0417-49000": "G9-V-Med",
    "Qwen3.5-122B-A10B-stage3-16k-ckpt212": "122B-stage3-ckpt212",
}

_lock = threading.RLock()


def _norm_base(url: str) -> str:
    value = (url or "").strip().rstrip("/")
    if not value:
        return value
    return value if value.endswith("/v1") else f"{value}/v1"


def registry_file_path() -> Path:
    configured = os.environ.get("DIALOGUE_MODEL_REGISTRY_FILE", "").strip()
    return Path(configured) if configured else _DEFAULT_REGISTRY_FILE


def _builtin_record() -> Dict[str, Any]:
    name = os.environ.get(
        "DIALOGUE_MODEL_NAME", "Qwen3.5-122B-A10B-stage3-16k-ckpt212"
    ).strip()
    api_base = _norm_base(
        os.environ.get(
            "DIALOGUE_MODEL_API_BASE",
            os.environ.get("VLLM_122B_API_BASE", "http://10.31.112.47:8000/v1"),
        )
    )
    model_id = os.environ.get("DIALOGUE_MODEL_ID", name).strip() or name
    api_key = (
        os.environ.get("DIALOGUE_MODEL_API_KEY")
        or os.environ.get("VLLM_API_KEY")
        or "EMPTY"
    )
    display_name = os.environ.get("DIALOGUE_MODEL_DISPLAY_NAME", "").strip() or (
        _BUILTIN_DISPLAY_OVERRIDES.get(name, name)
    )
    return {
        "name": name,
        "display_name": display_name,
        "api_base": api_base,
        "model_id": model_id,
        "api_key": api_key,
        "supports_think": True,
        "default_think": False,
        "recommended_params_instruct": deepcopy(_QWEN35_INSTRUCT_PRESET),
        "recommended_params_think": deepcopy(_QWEN35_THINK_PRESET),
        "recommended_max_tokens": 4096,
        "recommended_max_tokens_think": 4096,
        "benchmark_max_tokens": 32768,
        "source": "builtin",
    }


def _read_runtime_records(path: Path) -> Dict[str, Dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return {}
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return {}
    raw_models = payload.get("models")
    if not isinstance(raw_models, list):
        return {}

    records: Dict[str, Dict[str, Any]] = {}
    for raw in raw_models:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        api_base = _norm_base(str(raw.get("api_base") or ""))
        model_id = str(raw.get("model_id") or "").strip()
        display_name = str(raw.get("display_name") or name).strip() or name
        if not name or not api_base or not model_id:
            continue
        records[name] = {
            "name": name,
            "display_name": display_name,
            "api_base": api_base,
            "model_id": model_id,
            "api_key": str(raw.get("api_key") or ""),
            "supports_think": bool(raw.get("supports_think", True)),
            "default_think": bool(raw.get("default_think", False)),
            "recommended_params_instruct": deepcopy(
                raw.get("recommended_params_instruct") or _QWEN35_INSTRUCT_PRESET
            ),
            "recommended_params_think": deepcopy(
                raw.get("recommended_params_think") or _QWEN35_THINK_PRESET
            ),
            "recommended_max_tokens": int(raw.get("recommended_max_tokens") or 16384),
            "recommended_max_tokens_think": int(
                raw.get("recommended_max_tokens_think") or 16384
            ),
            "benchmark_max_tokens": int(raw.get("benchmark_max_tokens") or 32768),
            "source": "runtime",
        }
    return records


def load_merged_models() -> Dict[str, Dict[str, Any]]:
    """Return name -> full routing record (includes api_key). Reloads JSON each call."""
    with _lock:
        merged: Dict[str, Dict[str, Any]] = {}
        builtin = _builtin_record()
        merged[builtin["name"]] = builtin
        for name, record in _read_runtime_records(registry_file_path()).items():
            item = deepcopy(record)
            if name == builtin["name"]:
                item["source"] = "runtime_override"
            merged[name] = item
        return merged


def default_model_name(models: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    records = models if models is not None else load_merged_models()
    preferred = os.environ.get("DEMO_DEFAULT_MODEL", "").strip()
    if preferred and preferred in records:
        return preferred
    builtin_name = os.environ.get(
        "DIALOGUE_MODEL_NAME", "Qwen3.5-122B-A10B-stage3-16k-ckpt212"
    ).strip()
    if builtin_name in records:
        return builtin_name
    if records:
        return next(iter(records))
    return ""


def list_public_models() -> Tuple[List[Dict[str, Any]], str]:
    """Models safe to return to the browser (no api_key)."""
    records = load_merged_models()
    default = default_model_name(records)
    items = sorted(
        records.values(),
        key=lambda item: (0 if item["name"] == default else 1, item["name"]),
    )
    public = [
        {
            "name": item["name"],
            "display_name": item["display_name"],
            "path": item["model_id"],
            "model_id": item["model_id"],
            "api_base": item["api_base"],
            "supports_think": item["supports_think"],
            "default_think": item["default_think"],
            "recommended_params_instruct": deepcopy(item["recommended_params_instruct"]),
            "recommended_params_think": deepcopy(item["recommended_params_think"]),
            "recommended_max_tokens": item["recommended_max_tokens"],
            "recommended_max_tokens_think": item["recommended_max_tokens_think"],
            "benchmark_max_tokens": item["benchmark_max_tokens"],
            "source": item.get("source", "runtime"),
            "provider": "vllm",
        }
        for item in items
    ]
    return public, default


def get_model_record(name: Optional[str]) -> Dict[str, Any]:
    """Resolve a model name to a routing record; fall back to default."""
    records = load_merged_models()
    if not records:
        raise KeyError("dialogue model registry is empty")
    key = (name or "").strip()
    if key and key in records:
        return deepcopy(records[key])
    default = default_model_name(records)
    if default in records:
        return deepcopy(records[default])
    return deepcopy(next(iter(records.values())))


def effective_api_key(record: Dict[str, Any]) -> str:
    key = str(record.get("api_key") or "").strip()
    if key:
        return key
    return (
        os.environ.get("VLLM_API_KEY")
        or os.environ.get("DIALOGUE_MODEL_API_KEY")
        or "EMPTY"
    )


__all__ = [
    "default_model_name",
    "effective_api_key",
    "get_model_record",
    "list_public_models",
    "load_merged_models",
    "registry_file_path",
]
