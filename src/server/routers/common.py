"""路由公共依赖：actor、写开关与统一响应辅助。"""
from __future__ import annotations

from fastapi import Request

from ..domain.errors import EngineReadOnly, Forbidden
from ..gateway.runner import get_gateway
from ..security.guard import resolve_actor, require_write


def actor_of(request: Request) -> str:
    return resolve_actor(request)


def ensure_write(request: Request, action: str) -> str:
    """写操作统一门：配置开关 + 引擎状态 + 角色权限。"""
    actor = actor_of(request)
    require_write(actor, action)
    status = get_gateway().doctor()
    if not status.available:
        raise EngineReadOnly(status.reason or "引擎不可用")
    if status.readonly:
        raise EngineReadOnly(status.reason or "引擎处于只读状态")
    return actor
