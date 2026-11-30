"""单一权限守卫。V1 单人本机：回环地址 + 显式 actor；V2 在此激活角色矩阵。"""
from __future__ import annotations

from fastapi import Request

from ..domain.errors import Forbidden
from ..config import get_settings

ACTOR_HEADER = "X-Actor"
DEFAULT_ACTOR = "local-reviewer"

# V2 预留角色矩阵；V1 仅保留 local 单一角色（所有动作放行），但接口已收口。
# M4 新增：export（正式 Word 交付）、ai（触发模型提案作业）、endpoint（解锁正式端点，仅管理员）。
ROLE_MATRIX: dict[str, set[str]] = {
    "local": {"read", "draft", "decide", "comment", "confirm", "commit", "approve", "export",
              "ai", "endpoint", "production", "admin"},
    "reviewer": {"read", "comment"},
    "editor": {"read", "draft", "comment"},
    "lead": {"read", "draft", "decide", "comment", "confirm", "commit", "ai"},
    "approver": {"read", "approve", "export"},
    "admin": {"read", "draft", "decide", "comment", "confirm", "commit", "approve", "export",
              "ai", "endpoint", "production", "admin"},
}


def resolve_actor(request: Request) -> str:
    actor = (request.headers.get(ACTOR_HEADER) or "").strip()
    return actor or DEFAULT_ACTOR


def check_permission(actor: str, action: str, *, role: str = "local") -> None:
    allowed = ROLE_MATRIX.get(role, set())
    if action not in allowed:
        raise Forbidden(f"当前身份无权执行 {action}", details={"actor": actor, "role": role})


def require_write(actor: str, action: str) -> None:
    """写操作统一入口：先查引擎写开关，再查角色权限。"""
    settings = get_settings()
    if not settings.allow_write:
        from ..domain.errors import EngineReadOnly

        raise EngineReadOnly("配置已关闭写操作（allow_write=false）")
    check_permission(actor, action)
