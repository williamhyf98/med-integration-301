"""
backend.prompts.registry
------------------------

Prompt override 中心。让专家可以在前端修改各 agent 的 prompt 模板，
保存后立刻热更新（无需重启后端）。

设计约束
~~~~~~~~
- **JSON 持久化**：``data/prompts_overrides.json``；schema =
  ``{"prompt_name": {"template": "...", "updated_at": "..."}}``
- **默认值不入库**：只有被专家覆盖过的 prompt 才写文件。删除某条
  即"恢复默认"。
- **热更新**：``build_*_messages`` 里所有引用统一走 :func:`get_prompt`；
  registry 内部 ``_load_if_stale()`` 每次读时检查文件 mtime，变化则
  重新 load。文件不存在 → 使用代码里的默认常量。
- **注册在导入时完成**：模块级 ``register_default(name, default_value,
  description=None)`` 声明所有可覆盖的 prompt；这样 :func:`list_prompts`
  能列出全部（含未被覆盖的）。

被 override 的 prompt 名列表
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
见 :data:`REGISTERED_PROMPTS`（在各 ``*_prompt`` 模块中通过
``register_default(...)`` 显式登记）。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.core.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger("prompts.registry")

# 已注册的默认 prompt：name → {"default": str, "description": str, "category": str}
# 由各 *_prompt.py 模块在 import 阶段调用 register_default() 填充
REGISTERED_PROMPTS: Dict[str, Dict[str, Any]] = {}

# 运行时缓存：从 JSON 文件加载的覆盖值
_overrides: Dict[str, Dict[str, Any]] = {}
_overrides_mtime: float = 0.0
_lock = threading.RLock()


def _overrides_path() -> Path:
    """约定：放在 ``<APP_DATA_ROOT>/prompts_overrides.json``。"""

    settings = get_settings()
    return Path(settings.app.data_root) / "prompts_overrides.json"


def _load_if_stale() -> None:
    """如果文件 mtime 变了（或首次加载），重新 load。线程安全。"""

    global _overrides, _overrides_mtime
    with _lock:
        path = _overrides_path()
        if not path.exists():
            if _overrides:  # 之前有值，现在文件被删了 → 清缓存
                _overrides = {}
                _overrides_mtime = 0.0
            return
        try:
            m = path.stat().st_mtime
        except OSError:
            return
        if m == _overrides_mtime and _overrides:
            return
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("prompts_overrides.json 顶层不是 dict")
            _overrides = data
            _overrides_mtime = m
            logger.info(
                "prompts.registry loaded overrides",
                extra={"path": str(path), "count": len(data)},
            )
        except (OSError, ValueError, TypeError) as exc:
            logger.exception(
                "prompts.registry failed to load overrides, keep in-memory",
                extra={"path": str(path), "err": str(exc)[:200]},
            )


def _save_overrides() -> None:
    """把 ``_overrides`` 原子写回文件。调用方需持 _lock。"""

    path = _overrides_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(_overrides, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def register_default(
    name: str,
    default_template: str,
    *,
    description: str = "",
    category: str = "",
    display_name: str = "",
    agent_node: str = "",
    hidden: bool = False,
) -> None:
    """在各 *_prompt.py 里 import 时登记默认 prompt。

    Parameters
    ----------
    name:
        prompt 唯一 id（英文常量名，前端 API 用）
    default_template:
        代码里的默认字符串
    description:
        写给专家看的说明：这段 prompt 具体控制哪个环节的模型行为、
        修改后可能影响什么（例如"影响 Scribe 撰写 9 段方案的严格度"）
    category:
        分组 tag（specialist/vision/scribe/critique/orchestrator）
    display_name:
        中文可读名称（前端 UI 顶部显示）
    agent_node:
        对应流程图节点 id（前端流程图高亮用）；可选值：
        ``orchestrator | specialist | vision | rag | scribe | critique``
    hidden:
        True 表示不在前端 :func:`list_prompts` API 里返回，供 workflow
        仍能通过 :func:`get_prompt` 读到 default 值，但前端 Prompt
        中心不显示（用于已停用 / 内部占位 prompt）。
    """

    REGISTERED_PROMPTS[name] = {
        "default": default_template,
        "description": description,
        "category": category,
        "display_name": display_name or name,
        "agent_node": agent_node or category,
        "hidden": bool(hidden),
    }


def get_prompt(name: str, fallback: Optional[str] = None) -> str:
    """获取 prompt 模板。优先返回 override；否则返回注册的 default；
    再兜底 ``fallback`` 参数；最后抛 KeyError。

    这是 build_*_messages 里应统一使用的入口。
    """

    _load_if_stale()
    ov = _overrides.get(name)
    if ov and isinstance(ov.get("template"), str):
        return ov["template"]
    reg = REGISTERED_PROMPTS.get(name)
    if reg and "default" in reg:
        return reg["default"]
    if fallback is not None:
        return fallback
    raise KeyError(f"prompt not registered and no fallback provided: {name}")


def set_prompt(name: str, template: str) -> Dict[str, Any]:
    """写入 override 并保存。返回该条最新 record。"""

    if name not in REGISTERED_PROMPTS:
        raise KeyError(f"prompt name not registered: {name}")
    if not isinstance(template, str):
        raise TypeError("template must be str")
    with _lock:
        global _overrides_mtime
        _overrides[name] = {
            "template": template,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _save_overrides()
        try:
            _overrides_mtime = _overrides_path().stat().st_mtime
        except OSError:
            _overrides_mtime = 0.0
        logger.info("prompts.registry set", extra={"prompt_name": name, "chars": len(template)})
        return dict(_overrides[name])


def reset_prompt(name: str) -> bool:
    """删除 override，恢复默认。返回是否有内容被删。"""

    with _lock:
        global _overrides_mtime
        if name not in _overrides:
            return False
        _overrides.pop(name, None)
        _save_overrides()
        try:
            _overrides_mtime = _overrides_path().stat().st_mtime
        except OSError:
            _overrides_mtime = 0.0
        logger.info("prompts.registry reset", extra={"prompt_name": name})
        return True


def list_prompts() -> List[Dict[str, Any]]:
    """列出所有已注册 prompt 的当前状态。用于 GET /api/prompts。

    ⚠ ``hidden=True`` 的 prompt 会被过滤掉（例如 SPLIT 模式下已停用的
    旧 MONO 单 specialist prompt），仅内部 :func:`get_prompt` 仍可读。
    """

    _load_if_stale()
    items: List[Dict[str, Any]] = []
    for name, reg in REGISTERED_PROMPTS.items():
        if reg.get("hidden"):
            continue
        ov = _overrides.get(name)
        items.append({
            "name": name,
            "display_name": reg.get("display_name", name),
            "category": reg.get("category", ""),
            "agent_node": reg.get("agent_node", ""),
            "description": reg.get("description", ""),
            "default": reg.get("default", ""),
            "current": (ov or {}).get("template", reg.get("default", "")),
            "is_override": bool(ov),
            "updated_at": (ov or {}).get("updated_at"),
        })
    # 按 category, name 排序，让前端 UI 分组稳定
    items.sort(key=lambda x: (x.get("category") or "", x.get("name") or ""))
    return items


def clear_all_overrides() -> None:
    """测试专用：清空所有 override（不落盘删文件）。"""

    with _lock:
        global _overrides, _overrides_mtime
        _overrides = {}
        _overrides_mtime = 0.0


__all__ = [
    "REGISTERED_PROMPTS",
    "register_default",
    "get_prompt",
    "set_prompt",
    "reset_prompt",
    "list_prompts",
    "clear_all_overrides",
]
