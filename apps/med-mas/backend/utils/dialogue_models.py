"""Read-only bridge onto dialogue's model registry for med-mas."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SHARED_PYTHON = Path(__file__).resolve().parents[4] / "shared" / "python"
if str(_SHARED_PYTHON) not in sys.path:
    sys.path.insert(0, str(_SHARED_PYTHON))

from dialogue_model_registry import (  # noqa: E402
    default_model_name,
    effective_api_key,
    get_model_record,
    list_public_models,
    load_merged_models,
)


def list_models() -> Tuple[List[Dict[str, Any]], str]:
    return list_public_models()


def resolve_model(name: Optional[str] = None) -> Dict[str, Any]:
    return get_model_record(name)


__all__ = [
    "default_model_name",
    "effective_api_key",
    "list_models",
    "load_merged_models",
    "resolve_model",
]
