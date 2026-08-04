"""
backend.api.prompts_routes
--------------------------

Prompt 管理 API：让专家在前端编辑各 agent 的 System/User Prompt。

端点
~~~~
- ``GET /api/prompts``               列出所有已注册 prompt 及当前值/是否 override
- ``GET /api/prompts/{name}``        取单个
- ``PUT /api/prompts/{name}``        更新（body: ``{"template": "..."}``）
- ``DELETE /api/prompts/{name}``     删除 override，恢复默认

- 由 :mod:`backend.prompts.registry` 提供持久化（``data/
  prompts_overrides.json``）+ 热更新（build_*_messages 下次调用取新值）
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.prompts.registry import (
    REGISTERED_PROMPTS,
    list_prompts,
    reset_prompt,
    set_prompt,
)

router = APIRouter(prefix="/api", tags=["prompts"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class PromptItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    display_name: str = ""
    category: str = ""
    agent_node: str = ""
    description: str = ""
    default: str
    current: str
    is_override: bool = False
    updated_at: Optional[str] = None


class PromptListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[PromptItem]
    count: int
    override_count: int


class PromptUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: str = Field(min_length=1, max_length=200_000)


class PromptUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    is_override: bool
    updated_at: Optional[str] = None
    chars: int = 0


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get(
    "/prompts",
    response_model=PromptListResponse,
    summary="列出所有已注册 prompt 及当前值 / 是否 override / 更新时间",
)
async def prompts_list() -> PromptListResponse:
    items = [PromptItem(**it) for it in list_prompts()]
    return PromptListResponse(
        items=items,
        count=len(items),
        override_count=sum(1 for it in items if it.is_override),
    )


@router.get(
    "/prompts/{name}",
    response_model=PromptItem,
    summary="取单个 prompt 当前详情",
)
async def prompts_get(name: str) -> PromptItem:
    if name not in REGISTERED_PROMPTS:
        raise HTTPException(status_code=404, detail=f"prompt not registered: {name}")
    for it in list_prompts():
        if it["name"] == name:
            return PromptItem(**it)
    raise HTTPException(status_code=404, detail=f"prompt vanished: {name}")


@router.put(
    "/prompts/{name}",
    response_model=PromptUpdateResponse,
    summary="更新指定 prompt 的模板；立即落盘 + 热更新",
)
async def prompts_put(
    name: str,
    payload: PromptUpdateRequest = Body(...),
) -> PromptUpdateResponse:
    if name not in REGISTERED_PROMPTS:
        raise HTTPException(status_code=404, detail=f"prompt not registered: {name}")
    try:
        rec = set_prompt(name, payload.template)
    except (KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return PromptUpdateResponse(
        name=name,
        is_override=True,
        updated_at=rec.get("updated_at"),
        chars=len(payload.template),
    )


@router.delete(
    "/prompts/{name}",
    summary="删除 override → 恢复默认 prompt",
)
async def prompts_delete(name: str) -> Dict[str, Any]:
    if name not in REGISTERED_PROMPTS:
        raise HTTPException(status_code=404, detail=f"prompt not registered: {name}")
    changed = reset_prompt(name)
    return {"name": name, "reset": bool(changed), "is_override": False}


__all__ = ["router"]
