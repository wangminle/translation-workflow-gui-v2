"""发布门禁与正式交付路由（WBS 4.4 / 4.5）。

只读检查走 GET/POST gate；批准与导出必须过 ensure_write（approve / export），
服务端在 FAIL、WARN 未逐条签收或批准失效时统一返回 422。
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..domain.errors import NotFound
from ..domain.models import (
    ApproveRequest, ApproveResult, GateReport, ReleaseExportRequest, ReleaseExportResult,
    ReleaseStatus, ReleaseTargets,
)
from ..services.release import get_release_service
from .common import actor_of, ensure_write

router = APIRouter(tags=["release"])


class GateRunRequest(BaseModel):
    target: str


def _kind(service, wid: str, key: str) -> str:
    for target in service.targets(wid).targets:
        if target.key == key:
            return target.kind
    raise NotFound(f"发布目标不存在：{key}", code="RELEASE_TARGET_NOT_FOUND")


@router.get("/workspaces/{wid}/release/targets", response_model=ReleaseTargets)
def release_targets(wid: str) -> ReleaseTargets:
    return get_release_service().targets(wid)


@router.get("/workspaces/{wid}/release/status", response_model=ReleaseStatus)
def release_status(wid: str, target: str | None = None) -> ReleaseStatus:
    service = get_release_service()
    kind = _kind(service, wid, target) if target else "volume"
    return service.status(wid, target, kind)


@router.get("/workspaces/{wid}/release/gate", response_model=GateReport | None)
def release_gate_report(wid: str, target: str) -> GateReport | None:
    """上一次门禁报告（缓存）；没有则返回 null，由前端触发 POST 重新检查。"""
    service = get_release_service()
    return service.cached_report(wid, target, _kind(service, wid, target))


@router.post("/workspaces/{wid}/release/gate", response_model=GateReport)
def release_gate_run(wid: str, req: GateRunRequest, request: Request) -> GateReport:
    """运行三项门禁检查并刷新批准投影。只读，不写批次目录。

    「重新检查」必须真的重跑：问题修好了、或批准文件集合之外冒出新的格式错误，都只有
    重跑才看得出来。上次报告由 GET 提供，POST 一律不读缓存。
    """
    service = get_release_service()
    return service.run_gate(wid, req.target, _kind(service, wid, req.target), actor=actor_of(request),
                            use_cache=False)


@router.post("/workspaces/{wid}/release/approve", response_model=ApproveResult)
def release_approve(wid: str, target: str, req: ApproveRequest, request: Request) -> ApproveResult:
    actor = ensure_write(request, "approve")
    service = get_release_service()
    return service.approve(wid, target, _kind(service, wid, target), req, actor)


@router.post("/workspaces/{wid}/release/export", response_model=ReleaseExportResult)
def release_export(wid: str, target: str, req: ReleaseExportRequest,
                   request: Request) -> ReleaseExportResult:
    actor = ensure_write(request, "export")
    service = get_release_service()
    return service.export(wid, target, _kind(service, wid, target), req, actor)
