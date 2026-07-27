"""Persistent runtime registry for external OpenAI-compatible model endpoints."""

from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Mapping, Optional
from urllib.parse import urlsplit


REGISTRY_VERSION = 1
MAX_TOKEN_VALUE = 131_072
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

MODEL_CONFIG_FIELDS = frozenset(
    {
        "name",
        "display_name",
        "api_base",
        "model_id",
        "api_key",
        "supports_think",
        "default_think",
        "recommended_params_instruct",
        "recommended_params_think",
        "recommended_max_tokens",
        "recommended_max_tokens_think",
        "benchmark_max_tokens",
    }
)
MODEL_CONFIG_REQUIRED_FIELDS = MODEL_CONFIG_FIELDS - {"api_key"}
PUBLIC_MODEL_CONFIG_FIELDS = MODEL_CONFIG_FIELDS - {"name"}
PUBLIC_MODEL_CONFIG_REQUIRED_FIELDS = MODEL_CONFIG_REQUIRED_FIELDS - {"name"}
MODEL_CONFIG_UPDATE_FIELDS = PUBLIC_MODEL_CONFIG_FIELDS | {"clear_api_key"}

_SAMPLING_RANGES = {
    "temperature": (0.0, 2.0),
    "top_p": (0.0, 1.0),
    "top_k": (-1.0, 1000.0),
    "min_p": (0.0, 1.0),
    "presence_penalty": (-2.0, 2.0),
    "frequency_penalty": (-2.0, 2.0),
    "repetition_penalty": (0.01, 2.0),
}


class ModelConfigValidationError(ValueError):
    """Raised when a model configuration does not satisfy the public contract."""


class RegistryConflictError(RuntimeError):
    """Raised when creating an entry whose name already exists."""


def _validation_error(message: str) -> ModelConfigValidationError:
    return ModelConfigValidationError(message)


def _require_mapping(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise _validation_error(f"{field_name} 必须是 JSON 对象")
    return value


def _require_string(
    value: Any,
    field_name: str,
    *,
    allow_empty: bool = False,
    max_length: int,
) -> str:
    if not isinstance(value, str):
        raise _validation_error(f"{field_name} 必须是字符串")
    normalized = value.strip()
    if not allow_empty and not normalized:
        raise _validation_error(f"{field_name} 不能为空")
    if len(normalized) > max_length:
        raise _validation_error(f"{field_name} 长度不能超过 {max_length}")
    return normalized


def _require_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise _validation_error(f"{field_name} 必须是布尔值")
    return value


def _require_token_count(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _validation_error(f"{field_name} 必须是整数")
    if not 1 <= value <= MAX_TOKEN_VALUE:
        raise _validation_error(
            f"{field_name} 必须在 1..{MAX_TOKEN_VALUE} 范围内"
        )
    return value


def validate_model_name(value: Any) -> str:
    name = _require_string(value, "name", max_length=128)
    if not NAME_PATTERN.fullmatch(name):
        raise _validation_error(
            "name 只能包含英文字母、数字、点、下划线和连字符，且必须以字母或数字开头"
        )
    return name


def generate_runtime_model_name(display_name: Any) -> str:
    """Generate a safe, opaque routing identifier from a public display name."""
    normalized = _require_string(display_name, "display_name", max_length=128)
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.casefold()).strip("-")
    slug = (slug[:80].rstrip("-") or "model")
    return validate_model_name(f"runtime-{slug}-{uuid.uuid4().hex[:12]}")


def normalize_api_base(value: Any) -> str:
    api_base = _require_string(value, "api_base", max_length=2048)
    if any(char.isspace() for char in api_base):
        raise _validation_error("api_base 不能包含空白字符")
    try:
        parsed = urlsplit(api_base)
        _ = parsed.port
    except ValueError as exc:
        raise _validation_error("api_base 不是有效的 URL") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise _validation_error("api_base 仅支持带主机名的 http/https URL")
    if parsed.username is not None or parsed.password is not None:
        raise _validation_error("api_base 不能包含用户名或密码")
    if parsed.query or parsed.fragment:
        raise _validation_error("api_base 不能包含查询参数或片段")

    normalized = api_base.rstrip("/")
    if not normalized.endswith("/v1"):
        normalized = f"{normalized}/v1"
    return normalized


def validate_api_key(value: Any) -> str:
    if value is None:
        return ""
    api_key = _require_string(
        value,
        "api_key",
        allow_empty=True,
        max_length=8192,
    )
    if "\r" in api_key or "\n" in api_key or "\x00" in api_key:
        raise _validation_error("api_key 包含非法控制字符")
    return api_key


def validate_model_id(value: Any) -> str:
    return _require_string(value, "model_id", max_length=1024)


def _validate_sampling_params(value: Any, field_name: str) -> Dict[str, Any]:
    params = _require_mapping(value, field_name)
    unknown = set(params) - set(_SAMPLING_RANGES)
    if unknown:
        names = ", ".join(sorted(str(item) for item in unknown))
        raise _validation_error(f"{field_name} 含未知字段：{names}")

    normalized: Dict[str, Any] = {}
    for key, raw_value in params.items():
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            raise _validation_error(f"{field_name}.{key} 必须是数字")
        numeric = float(raw_value)
        if not math.isfinite(numeric):
            raise _validation_error(f"{field_name}.{key} 必须是有限数字")
        minimum, maximum = _SAMPLING_RANGES[key]
        if not minimum <= numeric <= maximum:
            raise _validation_error(
                f"{field_name}.{key} 必须在 {minimum:g}..{maximum:g} 范围内"
            )
        if key == "top_k":
            if not numeric.is_integer():
                raise _validation_error(f"{field_name}.top_k 必须是整数")
            normalized[key] = int(numeric)
        else:
            normalized[key] = raw_value
    return normalized


def validate_model_config(payload: Any) -> Dict[str, Any]:
    config = _require_mapping(payload, "请求体")
    unknown = set(config) - MODEL_CONFIG_FIELDS
    if unknown:
        names = ", ".join(sorted(str(item) for item in unknown))
        raise _validation_error(f"请求体含未知字段：{names}")
    missing = MODEL_CONFIG_REQUIRED_FIELDS - set(config)
    if missing:
        names = ", ".join(sorted(missing))
        raise _validation_error(f"请求体缺少字段：{names}")

    name = validate_model_name(config["name"])
    display_name = _require_string(
        config["display_name"],
        "display_name",
        max_length=128,
    )
    supports_think = _require_bool(config["supports_think"], "supports_think")
    default_think = _require_bool(config["default_think"], "default_think")
    if default_think and not supports_think:
        raise _validation_error("default_think 为 true 时 supports_think 必须为 true")

    return {
        "name": name,
        "display_name": display_name,
        "api_base": normalize_api_base(config["api_base"]),
        "model_id": validate_model_id(config["model_id"]),
        "api_key": validate_api_key(config.get("api_key")),
        "supports_think": supports_think,
        "default_think": default_think,
        "recommended_params_instruct": _validate_sampling_params(
            config["recommended_params_instruct"],
            "recommended_params_instruct",
        ),
        "recommended_params_think": _validate_sampling_params(
            config["recommended_params_think"],
            "recommended_params_think",
        ),
        "recommended_max_tokens": _require_token_count(
            config["recommended_max_tokens"],
            "recommended_max_tokens",
        ),
        "recommended_max_tokens_think": _require_token_count(
            config["recommended_max_tokens_think"],
            "recommended_max_tokens_think",
        ),
        "benchmark_max_tokens": _require_token_count(
            config["benchmark_max_tokens"],
            "benchmark_max_tokens",
        ),
    }


def prepare_public_model_config_create(payload: Any) -> Dict[str, Any]:
    """Validate a client create payload and add a server-generated internal name."""
    config = _require_mapping(payload, "请求体")
    if "name" in config:
        raise _validation_error("name 为服务端内部字段，不允许客户端指定")
    unknown = set(config) - PUBLIC_MODEL_CONFIG_FIELDS
    if unknown:
        names = ", ".join(sorted(str(item) for item in unknown))
        raise _validation_error(f"请求体含未知字段：{names}")
    missing = PUBLIC_MODEL_CONFIG_REQUIRED_FIELDS - set(config)
    if missing:
        names = ", ".join(sorted(missing))
        raise _validation_error(f"请求体缺少字段：{names}")

    internal_config = dict(config)
    internal_config["name"] = generate_runtime_model_name(config["display_name"])
    return validate_model_config(internal_config)


def apply_model_config_update(
    existing: Mapping[str, Any],
    payload: Any,
    *,
    expected_name: str,
) -> Dict[str, Any]:
    updates = _require_mapping(payload, "请求体")
    if not updates:
        raise _validation_error("请求体不能为空")
    if "name" in updates:
        raise _validation_error("name 为服务端内部字段，不允许在请求体中指定")
    unknown = set(updates) - MODEL_CONFIG_UPDATE_FIELDS
    if unknown:
        names = ", ".join(sorted(str(item) for item in unknown))
        raise _validation_error(f"请求体含未知字段：{names}")

    expected_name = validate_model_name(expected_name)

    clear_api_key = updates.get("clear_api_key", False)
    if not isinstance(clear_api_key, bool):
        raise _validation_error("clear_api_key 必须是布尔值")
    supplied_api_key = updates.get("api_key")
    normalized_api_key: Optional[str] = None
    if supplied_api_key is not None:
        normalized_api_key = validate_api_key(supplied_api_key)
    if clear_api_key and normalized_api_key:
        raise _validation_error("clear_api_key 与非空 api_key 不能同时设置")

    merged = deepcopy(dict(existing))
    for field_name, value in updates.items():
        if field_name in {"api_key", "clear_api_key"}:
            continue
        merged[field_name] = value
    merged["name"] = expected_name
    if clear_api_key:
        merged["api_key"] = ""
    elif normalized_api_key:
        merged["api_key"] = normalized_api_key
    return validate_model_config(merged)


class RuntimeModelRegistry:
    """Thread-safe JSON-backed registry with atomic, mode-0600 writes."""

    def __init__(self, registry_file: Path | str):
        self.registry_file = Path(registry_file)
        self._lock = threading.RLock()
        self._records: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            records: Dict[str, Dict[str, Any]] = {}
            try:
                if not self.registry_file.exists():
                    self._records = {}
                    return {}
                try:
                    os.chmod(self.registry_file, 0o600)
                except OSError:
                    pass
                with self.registry_file.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                if not isinstance(payload, dict):
                    raise ValueError("registry root is not an object")
                if payload.get("version") != REGISTRY_VERSION:
                    raise ValueError("unsupported registry version")
                raw_models = payload.get("models")
                if not isinstance(raw_models, list):
                    raise ValueError("registry models is not a list")
                for raw_config in raw_models:
                    normalized = validate_model_config(raw_config)
                    name = normalized["name"]
                    if name in records:
                        raise ValueError("duplicate model name")
                    records[name] = normalized
            except Exception as exc:
                print(
                    f"[model-registry] 忽略无法读取的注册表（{type(exc).__name__}）",
                    flush=True,
                )
                records = {}
            self._records = records
            return deepcopy(records)

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return deepcopy(self._records)

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            value = self._records.get(name)
            return deepcopy(value) if value is not None else None

    def create(self, config: Any) -> Dict[str, Any]:
        normalized = validate_model_config(config)
        name = normalized["name"]
        with self._lock:
            if name in self._records:
                raise RegistryConflictError(f"模型 {name} 已存在")
            updated = deepcopy(self._records)
            updated[name] = normalized
            self._persist_locked(updated)
            self._records = updated
            return deepcopy(normalized)

    def upsert(self, config: Any) -> Dict[str, Any]:
        normalized = validate_model_config(config)
        with self._lock:
            updated = deepcopy(self._records)
            updated[normalized["name"]] = normalized
            self._persist_locked(updated)
            self._records = updated
            return deepcopy(normalized)

    def delete(self, name: str) -> bool:
        with self._lock:
            if name not in self._records:
                return False
            updated = deepcopy(self._records)
            del updated[name]
            self._persist_locked(updated)
            self._records = updated
            return True

    def _persist_locked(self, records: Mapping[str, Mapping[str, Any]]) -> None:
        parent = self.registry_file.parent
        parent.mkdir(parents=True, exist_ok=True)
        temp_file = parent / (
            f"{self.registry_file.name}.{os.getpid()}.{threading.get_ident()}."
            f"{uuid.uuid4().hex}.tmp"
        )
        payload = {
            "version": REGISTRY_VERSION,
            "models": [deepcopy(dict(config)) for config in records.values()],
        }
        fd: Optional[int] = None
        try:
            fd = os.open(
                temp_file,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = None
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_file, 0o600)
            os.replace(temp_file, self.registry_file)
            os.chmod(self.registry_file, 0o600)
            try:
                directory_fd = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        finally:
            if fd is not None:
                os.close(fd)
            try:
                temp_file.unlink()
            except FileNotFoundError:
                pass
